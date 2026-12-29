import os
import random
import re
import sys
import webbrowser
from urllib.parse import quote

from core import outbox, outcome

IG_URL = "https://ig.me/m/{user}"
IG_AREA = "main"
IG_BOX = 'div[role="textbox"][contenteditable="true"]'
LI_PROFILE = re.compile(r"linkedin\.com/in/[^/?#\s]+", re.IGNORECASE)
LI_NAME = ["main h1", "h1"]
LI_BUTTON = ('main button[aria-label^="Message"], '
             'main a[aria-label^="Message"], main a[href*="/messaging/compose"]')
LI_AREA = [".msg-overlay-conversation-bubble", ".msg-convo-wrapper", "[role=dialog]"]
LI_BOX = ('div.msg-form__contenteditable[contenteditable="true"], '
          'div[role="textbox"][contenteditable="true"]')
LI_SEND = "button.msg-form__send-button"
LI_MESSAGING = "https://www.linkedin.com/messaging/"
LI_COMPOSE = "https://www.linkedin.com/feed/?shareActive=true&text={text}"
IG_HOME = "https://www.instagram.com/"
EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
USERNAME = re.compile(r"^[A-Za-z0-9._]{1,30}$")
TAIL = 30


class Page:
    def __init__(self, session):
        self._s = session

    def _page(self):
        return self._s.run(self._s._get_page())

    def goto(self, url: str) -> str:
        return self._s.run(self._s.go_to(url))

    def url(self) -> str:
        return str(self._s.run(self._s.get_url()))

    def read(self, selectors) -> str:
        found = [selectors] if isinstance(selectors, str) else list(selectors)

        async def _go():
            page = await self._s._get_page()
            for sel in found:
                try:
                    text = await page.locator(sel).first.inner_text(timeout=3000)
                except Exception:
                    continue
                if text.strip():
                    return text[:2000]
            return ""
        return self._s.run(_go())

    def click(self, selector: str) -> bool:
        async def _go():
            page = await self._s._get_page()
            try:
                await page.locator(selector).first.click(timeout=8000)
                return True
            except Exception:
                return False
        return bool(self._s.run(_go()))

    def type(self, selector: str, text: str) -> bool:
        async def _go():
            page = await self._s._get_page()
            try:
                box = page.locator(selector).first
                await box.click(timeout=8000)
                lines = text.split("\n")
                for i, line in enumerate(lines):
                    await page.keyboard.type(line, delay=random.randint(45, 120))
                    if i < len(lines) - 1:
                        await page.keyboard.press("Shift+Enter")
                return True
            except Exception:
                return False
        return bool(self._s.run(_go(), timeout=180))

    def press(self, key: str) -> bool:
        async def _go():
            page = await self._s._get_page()
            try:
                await page.keyboard.press(key)
                return True
            except Exception:
                return False
        return bool(self._s.run(_go()))


def open_page():
    try:
        from actions import browser_control as bc
        return Page(bc._registry.get(None))
    except Exception as exc:
        print(f"[SendMessage] browser session unavailable: {exc}")
        return None


def _no_page(platform: str, to: str) -> str:
    return outcome.failed(
        "send_message", f"your own browser could not be driven, so nothing "
        f"was typed into {platform}", platform=platform, to=to)


def _unverified_chat(platform: str, to: str, seen: str) -> str:
    return outcome.failed(
        "send_message", f"could not confirm that the open {platform} conversation "
        f"is with {to}, so nothing was typed", platform=platform, to=to)


def _tail(text: str) -> str:
    return outbox.fold(text)[:TAIL]


def send_instagram(to: str, text: str, subject: str = "", page=None) -> str:
    if page is None:
        from core import send_guard

        if send_guard.ui_reason():
            return outcome.failed("send_message", send_guard.ui_reason(), platform="instagram", to=to)
    user = to.strip().lstrip("@")
    if not USERNAME.match(user):
        return outcome.failed(
            "send_message", "Instagram needs an exact username for the recipient, "
            "not a display name, so nothing was typed", platform="Instagram", to=to)
    page = page or open_page()
    if page is None:
        return _no_page("Instagram", to)
    page.goto(IG_URL.format(user=user))
    outbox.step_pause()
    url = page.url().lower()
    area = outbox.fold(page.read(IG_AREA))
    if "instagram.com" not in url or "/direct/" not in url or outbox.fold(user) not in area:
        return _unverified_chat("Instagram", to, url)
    outbox.type_pause()
    if not page.type(IG_BOX, text):
        return outcome.failed("send_message", "the message box was not found, "
                              "nothing was sent", platform="Instagram", to=to)
    outbox.step_pause()
    page.press("Enter")
    outbox.step_pause()
    if _tail(text) in outbox.fold(page.read(IG_AREA)):
        return outcome.done("send_message", platform="Instagram", to=to, verified=True)
    return outcome.unverified(
        "send_message", "the message was typed and sent in the verified "
        "conversation but did not show up on the page afterwards",
        platform="Instagram", to=to)


def send_linkedin(to: str, text: str, subject: str = "", page=None) -> str:
    if page is None:
        from core import send_guard

        if send_guard.ui_reason():
            return outcome.failed("send_message", send_guard.ui_reason(), platform="linkedin", to=to)
    match = LI_PROFILE.search(to)
    if not match:
        try:
            webbrowser.open(LI_MESSAGING)
        except Exception:
            pass
        return outcome.failed(
            "send_message", "LinkedIn needs the recipient's profile link to be "
            "sure of the person, so I only opened the messaging page and typed "
            "nothing", platform="LinkedIn", to=to)
    page = page or open_page()
    if page is None:
        return _no_page("LinkedIn", to)
    page.goto("https://www." + match.group(0))
    outbox.step_pause()
    name = page.read(LI_NAME).strip()
    if "linkedin.com/in/" not in page.url().lower() or not name:
        return _unverified_chat("LinkedIn", to, page.url())
    if not page.click(LI_BUTTON):
        return outcome.failed("send_message", "the Message button was not found "
                              "on the profile", platform="LinkedIn", to=to)
    outbox.step_pause()
    area = outbox.fold(page.read(LI_AREA))
    if not all(word in area for word in outbox.fold(name).split()[:2]):
        return _unverified_chat("LinkedIn", to, name)
    outbox.type_pause()
    if not page.type(LI_BOX, text):
        return outcome.failed("send_message", "the message box was not found, "
                              "nothing was sent", platform="LinkedIn", to=to)
    outbox.step_pause()
    if not page.click(LI_SEND):
        return outcome.failed("send_message", "the Send button was not found, the "
                              "text is typed but not sent", platform="LinkedIn", to=to)
    outbox.step_pause()
    if _tail(text) in outbox.fold(page.read(LI_AREA)):
        return outcome.done("send_message", platform="LinkedIn", to=to, verified=True)
    return outcome.unverified(
        "send_message", "the message was sent in the verified conversation but "
        "did not show up on the page afterwards", platform="LinkedIn", to=to)


def _open_url(url: str) -> bool:
    try:
        if sys.platform == "win32" and url.startswith("mailto:"):
            os.startfile(url)
            return True
        return bool(webbrowser.open(url))
    except Exception:
        return False


def send_email(to: str, text: str, subject: str = "") -> str:
    from core import gmail_self, send_guard

    if send_guard.to_self("email", to):
        return gmail_self.deliver(text, subject)
    address = to.strip()
    if not EMAIL.match(address):
        return outcome.failed("send_message", "that is not a single valid e-mail "
                              "address", platform="e-mail", to=to)
    url = f"mailto:{quote(address)}?subject={quote(subject)}&body={quote(text)}"
    if not _open_url(url):
        return outcome.failed("send_message", "no mail client could be opened",
                              platform="e-mail", to=to)
    return outcome.unverified(
        "send_message", "the draft is open in the default mail client; nothing "
        "was sent from here, the user has to press Send there",
        platform="e-mail", to=to)


def prepare_post(platform: str, text: str) -> str:
    kind = outbox.canon(platform)
    text = str(text or "").strip()
    if not text:
        return outcome.failed("prepare_post", "no post text was given")
    if kind == "linkedin":
        url = LI_COMPOSE.format(text=quote(text))
    elif kind == "instagram":
        try:
            import pyperclip
            pyperclip.copy(text)
        except Exception:
            return outcome.failed("prepare_post", "the text could not be placed on "
                                  "the clipboard", platform="Instagram")
        url = IG_HOME
    else:
        return outcome.failed("prepare_post", "only LinkedIn and Instagram posts "
                              "can be prepared", platform=platform)
    if not _open_url(url):
        return outcome.failed("prepare_post", "the browser could not be opened",
                              platform=kind)
    return outcome.unverified(
        "prepare_post", "the compose page is open with the text ready"
        + (" on the clipboard" if kind == "instagram" else "")
        + "; nothing was posted, the user has to press Post himself",
        platform=kind, posted=False)
