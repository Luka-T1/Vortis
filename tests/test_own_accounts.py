"""WhatsApp only to the user's own chat, mail only to his own mailbox, whatever the switches say.

14.12.2026 a message went out to a contact. The history of that evening shows how: at 22:03 sending
moved to code that searched for the contact by name, clicked the first row even when no name matched
and pressed Enter; at 22:08 the tests that called it for "Marko" were stubbed. The first group here
keeps every part of that from coming back.
"""
import base64
import inspect
import threading
import urllib.request
from email import message_from_bytes, policy
from urllib.parse import parse_qs, urlsplit

import pytest

from actions import (browser_control, browser_dm, code_helper, computer_control, computer_settings, dev_agent,
                     file_controller, open_app, send_message)
from core import app_launch, appmenu, chat_reader, confirm, gesture_modes, gmail_self, outbox, screenact, send_guard, whatsapp_self
from core.operate import connectors, linked, tools
from memory import config_manager

OWN, NUMBER = "ja@example.com", "381641234567"
RECT = (0, 0, 1000, 800)
REAL_LOCK = send_guard.LOCKED_NETWORKS


@pytest.fixture(autouse=True)
def own(tmp_path, monkeypatch):
    cfg = {whatsapp_self.NUMBER_KEY: "+381 64 1234567", gmail_self.ID: "id", gmail_self.SECRET: "s",
           gmail_self.REFRESH: "r", gmail_self.ACCOUNT: OWN}
    monkeypatch.setattr(config_manager, "load_api_keys", lambda: cfg)
    monkeypatch.setattr(config_manager, "update_config", lambda **kw: cfg.update(kw))
    monkeypatch.setattr(send_guard, "ENV_FILES", ())
    monkeypatch.setenv(send_guard.FLAG, "1")            # the worst case: sending is on
    monkeypatch.setattr(send_guard, "LOCKED_NETWORKS", ())   # what holds even after a network is unlocked
    monkeypatch.setattr(outbox, "RATE_PATH", tmp_path / "rate.json")
    monkeypatch.setattr(outbox, "pause", lambda lo, hi: None)
    monkeypatch.setattr(outbox, "_pending", None)
    monkeypatch.setattr(outbox, "_report", None)
    monkeypatch.setattr(confirm, "_pending", None)
    shown = []
    confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
    cfg["shown"] = shown
    yield cfg
    confirm.bind(None, None)


@pytest.fixture
def opened(monkeypatch):
    seen = []
    monkeypatch.setattr(whatsapp_self, "_open", seen.append)
    return seen


# ── the incident ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("to", ["Marko", "Marko (You)", "", "+381601112223", "Luka", "svi", "ja i Marko", "ekipa (ti)"])
def test_no_contact_can_be_written_to_at_any_step(own, opened, to):
    assert outbox.propose("whatsapp", to, "zdravo").startswith("status=failed")
    assert outbox._deliver(outbox.Draft("whatsapp", to, "zdravo")).startswith("status=failed")
    assert send_message._send_whatsapp(to, "zdravo").startswith("status=failed")
    assert opened == [] and own["shown"] == []


@pytest.mark.parametrize("platform", ["WhatsApp", "wapp", "wp", "whats app", "WhatsApp Web", "whatsapp business"])
def test_other_spellings_of_whatsapp_do_not_get_around_the_rule(opened, platform):
    assert outbox.propose(platform, "Marko", "zdravo").startswith("status=failed")
    assert outbox._deliver(outbox.Draft(platform, "Marko", "zdravo")).startswith("status=failed")
    assert opened == []


def test_nothing_searches_for_a_contact_any_more():
    for module in (send_message, chat_reader):
        code = inspect.getsource(module)
        assert "pyautogui" not in code and "click(" not in code and 'press("enter")' not in code


def test_reading_a_chat_looks_only_at_the_open_one(monkeypatch):
    header = {"text": "Ana", "type": "Text", "left": 400, "top": 20, "right": 600, "bottom": 50}
    secret = {"text": "tajna poruka", "type": "Text", "left": 420, "top": 200, "right": 600, "bottom": 220}
    monkeypatch.setattr(chat_reader, "_window", lambda: object())
    monkeypatch.setattr(chat_reader, "_collect", lambda w: ([header, secret], RECT))
    said = chat_reader.read("Marko")
    assert "Otvori ga" in said and "tajna" not in said


def test_the_real_programs_are_never_reached_while_tests_run():
    assert "SendBlocked" in whatsapp_self.deliver("zdravo")
    for call in (chat_reader._window, lambda: whatsapp_self._open("whatsapp://x"), lambda: gmail_self._request("GET", "https://x")):
        with pytest.raises(send_guard.SendBlocked):
            call()


# ── WhatsApp, own chat ────────────────────────────────────────────────────────
def test_own_chat_opens_by_own_number_and_nothing_is_pressed(opened, monkeypatch):
    monkeypatch.setenv(send_guard.FLAG, "0")
    monkeypatch.setattr(outbox, "_senders", {"whatsapp": send_message._send_whatsapp})
    out = outbox._deliver(outbox.Draft("whatsapp", "meni", "kupi hleb&phone=381601112223"))
    assert out.startswith("status=unverified") and "until he presses Enter" in out
    query = parse_qs(urlsplit(opened[0]).query)
    assert query == {"phone": [NUMBER], "text": ["kupi hleb&phone=381601112223"]}


@pytest.mark.parametrize("number", ["", None, "064123456", "12", "abc"])
def test_without_a_usable_own_number_nothing_opens(own, opened, number):
    own[whatsapp_self.NUMBER_KEY] = number
    assert whatsapp_self.deliver("x").startswith("status=failed") and opened == []


def test_no_code_presses_a_key_in_whatsapp():
    code = inspect.getsource(whatsapp_self)
    assert all(word not in code for word in ("pyautogui", "keybd_event", "SendInput", "press("))


# ── Gmail ─────────────────────────────────────────────────────────────────────
class Google:
    def __init__(self, email=OWN, scope=gmail_self.SCOPE, verified=True):
        self.email, self.scope, self.verified, self.calls = email, scope, verified, []

    def __call__(self, method, url, **kw):
        self.calls.append((method, url, kw))
        data = {gmail_self.TOKEN: {"access_token": "a", "refresh_token": "r2", "scope": self.scope},
                gmail_self.WHO: {"email": self.email, "email_verified": self.verified},
                gmail_self.ADD: {"id": "m1"}}[url]
        return type("R", (), {"status_code": 200, "json": lambda s: data})()

    @property
    def added(self):
        return [kw["json"] for _m, url, kw in self.calls if url == gmail_self.ADD]


def test_mail_goes_only_into_the_own_mailbox(monkeypatch):
    google = Google()
    monkeypatch.setattr(gmail_self, "_request", google)
    out = gmail_self.deliver("To: ana@example.com\n\nzdravo šta ima", "Test\r\nBcc: ana@example.com")
    assert out.startswith("status=done")
    mail = message_from_bytes(base64.urlsafe_b64decode(google.added[0]["raw"]), policy=policy.default)
    assert mail["To"] == OWN and mail["Bcc"] is None and mail["Cc"] is None
    assert "šta ima" in mail.get_content()
    assert {url for _m, url, _k in google.calls} == {gmail_self.TOKEN, gmail_self.WHO, gmail_self.ADD}


@pytest.mark.parametrize("google", [
    Google(email="drugi@example.com"), Google(verified=False), Google(email=""),
    Google(scope="openid email"), Google(scope=gmail_self.SCOPE + " https://www.googleapis.com/auth/gmail.send"),
    Google(scope=gmail_self.SCOPE + " https://mail.google.com/")])
def test_anything_unexpected_from_google_adds_nothing(monkeypatch, google):
    monkeypatch.setattr(gmail_self, "_request", google)
    assert gmail_self.deliver("zdravo").startswith("status=failed") and google.added == []


def test_a_mail_that_names_somebody_else_is_stopped(monkeypatch):
    google = Google()
    monkeypatch.setattr(gmail_self, "_request", google)
    monkeypatch.setattr(gmail_self, "_build", lambda *a: f"To: {OWN}\r\nBcc: ana@example.com\r\n\r\nx".encode())
    assert "somebody besides" in gmail_self.deliver("x") and google.added == []


def test_the_permission_asked_for_cannot_send():
    assert gmail_self.SCOPE.split() == ["openid", "email", "https://www.googleapis.com/auth/gmail.insert"]
    assert "/send" not in inspect.getsource(gmail_self)


def test_sign_in_stores_the_address_google_confirms(own, monkeypatch):
    monkeypatch.setattr(gmail_self, "_request", Google(email="Novi@Example.com"))

    def browser(url):
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert q["scope"] == gmail_self.SCOPE and q["code_challenge_method"] == "S256"
        assert urlsplit(q["redirect_uri"]).hostname == "127.0.0.1"
        back = f"{q['redirect_uri']}/?state={q['state']}&code=c"
        threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=5).read(), daemon=True).start()
    assert gmail_self.sign_in("id2", "s2", browser) == "novi@example.com"
    assert own[gmail_self.ACCOUNT] == "novi@example.com" and own[gmail_self.REFRESH] == "r2"


def test_mail_to_others_does_not_even_open_a_draft(monkeypatch):
    added = []
    monkeypatch.setattr(gmail_self, "deliver", lambda text, subject="": added.append(text) or "status=done x")
    monkeypatch.setattr(browser_dm, "_open_url", lambda url: pytest.fail("opened"))
    browser_dm.send_email("meni", "a")
    browser_dm.send_email(OWN.upper(), "b")
    assert browser_dm.send_email("ana@example.com", "c").startswith("status=failed") and added == ["a", "b"]


def test_the_operator_mails_only_the_user(monkeypatch, own):
    ran = []
    monkeypatch.setattr(connectors, "ask", lambda *a, **k: ran.append(a) or "")
    for args in ({"to": "ana@example.com"}, {"to": OWN + ", ana@example.com"}, {"reply_thread": "t1"}):
        assert connectors.mail_send({"subject": "s", "body": "b", **args}).startswith("Refused")
    assert own["shown"] == [] and ran == []
    assert "[CONFIRMATION_PENDING]" in connectors.mail_send({"subject": "s", "body": "b"})
    assert ran == []


def test_claude_is_never_given_a_tool_that_sends(monkeypatch):
    names = [connectors.GMAIL + t for t in ("send_message", "reply", "forward")]
    assert set(names) <= set(connectors.NEVER) and set(names) <= set(linked.NEVER)


@pytest.mark.parametrize("change", ["dodaj ana@example.com", "sastanak, gosti: Ana", "invite Marko", "add guest Ana"])
def test_calendar_never_invites_anybody(own, change):
    assert connectors.calendar_write({"change": change}).startswith("Refused") and own["shown"] == []


def test_an_ordinary_event_still_reaches_the_card(own):
    assert "[CONFIRMATION_PENDING]" in connectors.calendar_write({"change": "Učenje, 3.1. u 10h, 2 sata"})


# ── every other way in: keys, clicks, links, commands, gestures ───────────────
CHATS = [("whatsapp.exe", "whatsapp"), ("whatsapp.root.exe", ""), ("chrome.exe", "whatsapp - google chrome"),
         ("msedge.exe", "inbox (3) - gmail"), ("olk.exe", "mail"), ("outlook.exe", ""), ("telegram.exe", "")]


@pytest.mark.parametrize("window_", CHATS)
def test_keys_and_clicks_never_reach_a_chat_or_mail_window(window_):
    assert send_guard.never_touch_reason(windows=[window_])
    assert send_guard.never_touch_reason(windows=[("code.exe", "x"), window_])
    assert send_guard.hands_reason(windows=[window_])


def test_other_windows_stay_usable_with_sending_on():
    for w in (("code.exe", "gmail_self.py"), ("inventor.exe", "deo1"), ("chrome.exe", "youtube")):
        assert send_guard.never_touch_reason(windows=[w]) == ""
    assert send_guard.never_touch_reason(windows=[])            # could not be read


def test_every_real_click_checks_the_point_it_lands_on(monkeypatch):
    asked = []
    monkeypatch.setattr(send_guard, "never_touch_reason", lambda point=None, windows=None: asked.append(point) or "stop")
    monkeypatch.setattr(computer_control, "_require_pyautogui", lambda: None)
    monkeypatch.setattr(computer_control, "pyautogui", object())
    with pytest.raises(send_guard.SendBlocked):
        computer_control._click(5, 6)
    with pytest.raises(send_guard.SendBlocked):
        computer_control._drag(1, 2, 3, 4)
    monkeypatch.setattr(screenact, "_on_screen", lambda x, y: True)
    point, refusal = screenact._resolve(screenact.Point(9, 9), "click")
    assert point is None and not refusal.ok and asked == [(5, 6), (1, 2), (9, 9)]


@pytest.mark.parametrize("address", [
    "whatsapp://send?phone=381601112223&text=x", "https://wa.me/381601112223?text=x", "mailto:ana@example.com",
    "https://web.whatsapp.com/send?phone=1", "https://mail.google.com/mail/?view=cm&to=ana@example.com", "tg://msg?text=x"])
def test_links_that_open_a_message_are_refused(monkeypatch, address):
    monkeypatch.setattr(browser_control, "_open_native", lambda *a: pytest.fail("opened"))
    assert open_app.open_app({"app_name": address}).startswith("status=failed")
    assert browser_control.browser_control({"action": "go_to", "url": address}).startswith("status=failed")
    assert "not opened automatically" in tools.open_target({"target": address})


@pytest.mark.parametrize("address", ["https://youtube.com", "ms-settings:", "WhatsApp", "https://mail.google.com", "spotify:"])
def test_ordinary_addresses_are_not_message_links(address):
    assert not send_guard.message_link(address)


@pytest.mark.parametrize("page", ["https://web.whatsapp.com/", "https://mail.google.com/mail/u/0/", "https://www.messenger.com/t/1", ""])
def test_the_browser_never_types_on_a_page_that_sends(monkeypatch, page):
    class Session:
        def run(self, value):
            return value

        def get_url(self):
            return page

        def __getattr__(self, name):
            return lambda *a: pytest.fail(name)
    registry = type("R", (), {"get": lambda s, b: Session(), "pop_native_url": lambda s: ""})()
    monkeypatch.setattr(browser_control, "_registry", registry)
    for action in ("click", "type", "press", "smart_click", "smart_type", "fill_form"):
        assert browser_control.browser_control({"action": action}) == send_guard.NEVER_TOUCH


@pytest.mark.parametrize("command", [
    "Send-MailMessage -To a@b.c", "(New-Object -ComObject Outlook.Application)", "start whatsapp://send?phone=1",
    "python -c \"import smtplib\"", "[System.Windows.Forms.SendKeys]::SendWait('x')"])
def test_commands_that_could_send_do_not_even_reach_the_card(own, command):
    assert tools.run_command({"command": command}).startswith("Refused") and own["shown"] == []


def test_a_gesture_never_approves_anything_that_sends():
    for key in (outbox.KEY, "operator-mail", "operator-calendar", "operator-command", "linked-Slack"):
        assert not send_guard.gesture_may_confirm(key)
    assert send_guard.gesture_may_confirm("shutdown")


def test_messaging_connectors_are_never_written_to(monkeypatch, own):
    monkeypatch.setattr(linked, "connected", lambda refresh=False: ["Slack"])
    assert linked.linked_change({"app": "Slack", "change": "javi Ani"}).startswith("Refused") and own["shown"] == []


def test_the_mail_menu_has_no_send_key():
    assert all("enter" not in combo for _name, combo in appmenu.SETS["mail"])


def test_the_app_search_types_only_when_windows_search_is_open(monkeypatch):
    keys = []
    monkeypatch.setattr(app_launch, "_SYSTEM", "Windows")
    monkeypatch.setattr(app_launch, "_PYAUTOGUI", True)
    monkeypatch.setattr(app_launch.time, "sleep", lambda s: None)
    monkeypatch.setattr(app_launch, "pyautogui", type("K", (), {"press": keys.append, "write": lambda *a, **k: keys.append(a)}))
    monkeypatch.setattr(send_guard, "windows_touched", lambda point=None: [("whatsapp.exe", "whatsapp")])
    assert app_launch._desktop_search("Spotify") is False and keys == ["win"]


# ── the lock: no switch opens the networks where a mistake is not acceptable ──
@pytest.fixture
def locked(monkeypatch):
    monkeypatch.setattr(send_guard, "LOCKED_NETWORKS", REAL_LOCK)
    monkeypatch.setenv(send_guard.SOCIAL_FLAG, "x,linkedin,whatsapp,email,discord")
    for name in ("under_test", "ui_reason", "switch_reason"):
        monkeypatch.setattr(send_guard, name, lambda: "")     # as on the computer, with everything switched on


RISKY = ["WhatsApp", "whats app", "wp", "WhatsApp Business", "Gmail", "e-mail", "mejl", "outlook", "Discord",
         "Telegram", "Signal", "Messenger", "facebook"]


@pytest.mark.parametrize("platform", RISKY)
@pytest.mark.parametrize("to", ["meni", NUMBER, OWN, "Marko"])
def test_locked_networks_send_nothing_even_to_the_user_himself(locked, own, monkeypatch, platform, to):
    used = []
    monkeypatch.setattr(outbox, "_senders", {k: lambda *a: used.append(a) or "status=done" for k in outbox.ALIASES})
    assert outbox.propose(platform, to, "x").startswith("status=failed")
    assert outbox._deliver(outbox.Draft(outbox.canon(platform), to, "x")).startswith("status=failed")
    assert used == [] and own["shown"] == [] and send_guard.social_reason("x") == ""


def test_the_last_step_of_each_locked_network_refuses_by_itself(locked, own, monkeypatch):
    from scripts import connect_own

    monkeypatch.setattr("httpx.request", lambda *a, **k: pytest.fail("network"))
    monkeypatch.setattr("os.startfile", lambda *a: pytest.fail("opened"), raising=False)
    assert whatsapp_self.deliver("x").startswith("status=failed")
    assert gmail_self.deliver("x").startswith("status=failed")
    for call in (lambda: whatsapp_self._open("whatsapp://x"), lambda: gmail_self._request("GET", "https://x")):
        with pytest.raises(send_guard.SendBlocked):
            call()
    assert connectors.mail_send({"subject": "s", "body": "b"}).startswith("Refused") and own["shown"] == []
    assert connect_own.main(["whatsapp"]) == 1 and connect_own.main(["gmail", "x.json"]) == 1


def test_less_important_networks_are_not_locked(locked):
    assert all(send_guard.locked_reason(p) == "" for p in ("instagram", "linkedin", "x", "twitter"))


# ── a chat that comes to the front in the middle of the work ──────────────────
def test_typing_stops_when_a_chat_comes_to_the_front(monkeypatch):
    typed, front = [], iter(["", "", "stop"])
    monkeypatch.setattr(send_guard, "never_touch_reason", lambda point=None, windows=None: next(front))
    monkeypatch.setattr(computer_control, "_require_pyautogui", lambda: None)
    monkeypatch.setattr(computer_control.time, "sleep", lambda s: None)
    monkeypatch.setattr(computer_control, "pyautogui", type("K", (), {"typewrite": lambda t, interval: typed.append(t)}))
    with pytest.raises(send_guard.SendBlocked):
        computer_control._type("prvih deset pa jos dvadeset\n")
    assert "".join(typed) == "prvih deset pa jos d"


def test_keys_are_checked_again_right_before_they_leave(monkeypatch):
    monkeypatch.setattr(send_guard, "never_touch_reason", lambda point=None, windows=None: "stop")
    monkeypatch.setattr(computer_control, "_require_pyautogui", lambda: None)
    monkeypatch.setattr(computer_control, "pyautogui", object())
    for call in (lambda: computer_control._press("enter"), lambda: computer_control._hotkey("ctrl", "enter"),
                 computer_control._clear_field):
        with pytest.raises(send_guard.SendBlocked):
            call()
    monkeypatch.setattr(screenact, "available", lambda: (True, ""))
    monkeypatch.setattr(screenact, "_self_has_keyboard", lambda: False)
    assert not screenact.press("enter").ok and screenact._deliver_text("x\n") == ("", "stop")
    for action in ("pause_video", "paste", "enter"):
        monkeypatch.setitem(computer_settings.ACTION_MAP, action, lambda: pytest.fail("pressed"))
        assert "stop" in computer_settings.computer_settings({"action": action})


def test_a_gesture_does_not_paste_into_a_chat():
    done = []
    mouse = gesture_modes.Mouse(probe=lambda: [("whatsapp.exe", "whatsapp")], sink=lambda *a: done.append(a))
    mouse.keys(gesture_modes.DESKTOP_KEYS["desk_paste"])
    assert done == []


# ── code written here is not a way around the rule ────────────────────────────
@pytest.mark.parametrize("code", ["import smtplib", "import pyautogui", "from pynput import keyboard",
                                  "os.startfile('whatsapp://send?phone=1')", "import discord"])
def test_code_that_could_send_is_not_run(monkeypatch, tmp_path, own, code):
    script = tmp_path / "a.py"
    script.write_text(code, encoding="utf-8")
    monkeypatch.setattr("subprocess.run", lambda *a, **k: pytest.fail("ran"))
    assert code_helper._run_file(script, [], 5).startswith("Refused")
    assert dev_agent._run_project("python a.py", tmp_path).startswith("Refused")
    assert tools.run_command({"command": f'python "{script}"'}).startswith("Refused") and own["shown"] == []


def test_ordinary_code_still_runs(tmp_path):
    script = tmp_path / "a.py"
    script.write_text("print(2 + 2)", encoding="utf-8")
    assert "4" in code_helper._run_file(script, [], 60)


@pytest.mark.parametrize("name", ["a.py", "a.ps1", "a.bat", "a.vbs", "a.lnk", "a.url", "a.EXE"])
def test_opening_a_file_never_runs_it(monkeypatch, tmp_path, name):
    path = tmp_path / name
    path.write_text("x", encoding="utf-8")
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("ran"))
    monkeypatch.setattr("os.startfile", lambda *a: pytest.fail("ran"), raising=False)
    assert tools.open_target({"target": str(path)}).startswith("Refused")
    assert open_app._launch_windows(str(path)) is False


def test_no_tool_writes_the_switches(tmp_path, monkeypatch):
    monkeypatch.setattr(file_controller, "_is_safe_path", lambda p: True)
    for name in (".env", "cloud-keys.env"):
        assert tools.write_file({"path": str(tmp_path / name), "content": "VORTIS_SEND_ENABLED=1"}).startswith("Refused")
        assert "status=failed" in file_controller.write_file(str(tmp_path), name, "VORTIS_SEND_ENABLED=1")
        assert not (tmp_path / name).exists()


@pytest.mark.parametrize("change", ["podeli fajl sa ana@example.com", "share it with Ana", "pošalji poruku Marku"])
def test_no_connected_app_reaches_another_person(monkeypatch, own, change):
    monkeypatch.setattr(linked, "connected", lambda refresh=False: ["Google_Drive", "Google_Calendar"])
    assert linked.linked_change({"app": "Google Drive", "change": change}).startswith("Refused")
    assert "calendar_write" in linked.linked_change({"app": "Google Calendar", "change": "novi događaj"})
    assert own["shown"] == []
