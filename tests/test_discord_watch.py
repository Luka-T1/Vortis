import json
import re
import urllib.error
import webbrowser
from email.message import Message
from pathlib import Path

import pytest

from core import discord_watch as dw
from core import models, notify_cache, readonly_guard as rg, runlog, social_pack, social_watch
from plugins import discord_watch as plugin

NOW = 1_798_502_400.0
FAKE = "M" * 24 + ".abcdef." + "z" * 30
ME = "42"


def at(minutes):
    return str(dw.start_id(NOW + dw.FIRST_HOURS * 3600 - minutes * 60))


def msg(ident, text="", who="Ana", **kw):
    return {"id": ident, "type": 0, "content": text, "author": {"id": "7", "username": who}, **kw}


class Discord:
    """A small server that answers like the bot API."""

    def __init__(self):
        self.app = {"id": "900", "flags": 1 << 19, "owner": {"id": ME}}
        self.guilds = [{"id": "1", "name": "AID"}]
        self.channels = [{"id": "10", "name": "opste", "type": 0}, {"id": "11", "name": "novosti", "type": 5},
                         {"id": "12", "name": "glas", "type": 2}]
        self.threads = []
        self.rows = {"10": [], "11": []}
        self.errors = {}
        self.calls = []

    def __call__(self, url, headers=None):
        rg.check_request("GET", url)
        assert headers["Authorization"] == "Bot " + FAKE and headers["User-Agent"].startswith("DiscordBot (")
        path = url.removeprefix(dw.API)
        self.calls.append(path)
        if path in self.errors or path.split("?")[0] in self.errors:
            raise self.errors.get(path) or self.errors[path.split("?")[0]]
        if path == "applications/@me":
            return self.app
        if path == "users/@me/guilds":
            return self.guilds
        if path.endswith("/channels"):
            return [dict(c, last_message_id=max((m["id"] for m in self.rows.get(c["id"], [])), key=int, default=None))
                    for c in self.channels]
        if path.endswith("/threads/active"):
            return {"threads": self.threads}
        ident, after = re.fullmatch(r"channels/(\d+)/messages\?limit=100&after=(\d+)", path).groups()
        later = sorted((m for m in self.rows[ident] if int(m["id"]) > int(after)), key=lambda m: int(m["id"]))
        return later[:100][::-1]

    def reads(self):
        return [c for c in self.calls if "/messages" in c]


def http_error(code, **headers):
    head = Message()
    for k, v in headers.items():
        head[k.replace("_", "-")] = v
    return urllib.error.HTTPError("u", code, "x", head, None)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(dw, "PATH", tmp_path / "discord.json")
    monkeypatch.setattr(models, "secret", lambda name: FAKE if name == dw.TOKEN else "")
    monkeypatch.setattr(social_pack, "_actions", {})
    monkeypatch.setattr(dw.time, "sleep", lambda s: None)
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: pytest.fail("real browser reached"))


@pytest.fixture
def net():
    return Discord()


def go(net, ask=lambda p: "[]", now=NOW):
    cards = []
    text, shown = dw.read(show=lambda *a: cards.append(a), http=net, ask=ask, now=now)
    assert shown == bool(cards)
    return text, cards


# ---- only reading --------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_guard_refuses_every_write_to_discord(method):
    with pytest.raises(rg.ReadOnlyViolation):
        rg.check_request(method, dw.API + "channels/1/messages")


@pytest.mark.parametrize("url", ["https://discord.com/login", "https://discord.com/api/v9/users/@me",
                                 "https://discord.com.evil.example/api/v10/x", "https://cdn.discord.com/api/v10/x"])
def test_guard_allows_only_the_bot_api(url):
    with pytest.raises(rg.ReadOnlyViolation):
        rg.check_request("GET", url)


def test_module_has_no_other_way_out():
    text = Path(dw.__file__).read_text(encoding="utf-8")
    for word in ("urlopen", "requests", "httpx", "websocket", "subprocess", '"POST"', "gemini"):
        assert word not in text, word
    assert dw.PERMISSIONS == 66560        # view and history; sending would be 2048


def test_plugin_refuses_to_write():
    for action in ("send", "reply", "react", "post"):
        assert plugin.run({"action": action, "value": "x"}) == plugin.REFUSED


def test_personal_token_stays_useless(net):
    """The header is always 'Bot', which Discord refuses for the token of a person."""
    net.errors["applications/@me"] = http_error(401)
    text, cards = go(net)
    assert "token" in text and not cards and FAKE not in text


# ---- reading ------------------------------------------------------------------------------

def test_first_reading_is_one_day_and_the_next_only_new(net):
    net.rows["10"] = [msg(at(60 * 30), "staro"), msg(at(60), "novo")]
    text, cards = go(net)
    assert "poruka: 1," in text and "staro" not in cards[0][1]
    assert go(net)[0] == "Nema novih poruka na Discordu."
    net.rows["10"].append(msg(at(1), "jos novije"))
    assert "poruka: 1," in go(net)[0]


def test_quiet_channels_and_voice_cost_no_request(net):
    net.rows["10"] = [msg(at(5), "zdravo")]
    go(net)
    assert [c.split("?")[0] for c in net.reads()] == ["channels/10/messages"]


def test_long_channel_is_paged_and_continued(net):
    net.rows["10"] = [msg(str(int(at(300)) + i), f"poruka {i}") for i in range(350)]
    text, cards = go(net)
    assert "poruka: 300," in text and "nastavljam sledeći put" in cards[0][1]
    assert "poruka: 50," in go(net)[0]


def test_closed_channel_does_not_stop_the_others(net):
    net.rows = {"10": [msg(at(5), "tajno")], "11": [msg(at(5), "vest")]}
    net.errors["channels/10/messages"] = http_error(403)
    text, _ = go(net)
    assert "poruka: 1," in text and "10" not in dw.load()["pos"]


def test_failure_moves_no_position(net):
    net.rows = {"10": [msg(at(5), "a")], "11": [msg(at(4), "b")]}
    net.errors["channels/11/messages"] = http_error(500)
    assert "500" in go(net)[0] and dw.load()["pos"] == {}


def test_card_that_failed_is_read_again(net):
    net.rows["10"] = [msg(at(5), "a")]

    def broken(*a):
        raise OSError("no hud")

    assert dw.read(show=broken, http=net, ask=lambda p: "[]", now=NOW)[1] is False
    assert "poruka: 1," in go(net)[0]


def test_rate_limit_waits_once(net, monkeypatch):
    waits = []
    monkeypatch.setattr(dw.time, "sleep", waits.append)
    first = [http_error(429, Retry_After="2")]

    def http(url, headers=None):
        if first:
            raise first.pop()
        return net(url, headers)

    assert dw.app(http)["me"] == ME and waits == [2.0]
    net.errors["applications/@me"] = http_error(429, Retry_After="900")
    assert "ograničio" in go(net)[0]


def test_missing_intent_is_named(net):
    net.app["flags"] = 0
    text, _ = go(net)
    assert "Message Content Intent" in text and net.calls == ["applications/@me"]


def test_no_server_and_no_token(net, monkeypatch):
    net.guilds = []
    assert "poveži Discord" in go(net)[0]
    monkeypatch.setattr(models, "secret", lambda name: "")
    assert dw.TOKEN in go(net)[0] and dw.TOKEN in plugin.run({})


def test_threads_follow_their_channel(net):
    net.threads = [{"id": "20", "name": "motor", "type": 11, "parent_id": "10", "last_message_id": at(3)},
                   {"id": "21", "name": "privatno", "type": 12, "parent_id": "10", "last_message_id": at(3)}]
    net.rows["20"] = [msg(at(3), "u niti")]
    _, cards = go(net)
    assert "AID / #opste &gt; motor" in cards[0][1]
    assert not any("21" in c for c in net.reads())
    dw.skip("opste")
    net.rows["20"].append(msg(at(1), "jos"))
    net.threads[0]["last_message_id"] = at(1)
    assert go(net)[0].startswith("Nema")


def test_followed_announcement_text_sits_in_the_embed(net):
    net.rows["11"] = [msg(at(5), "", flags=2, embeds=[{"title": "Prijave", "description": "do petka"}])]
    assert dw.collect(NOW, net)["messages"][0]["text"] == "Prijave do petka"


def test_what_counts_as_addressed_and_important(net):
    dw.words("hakaton, x")
    net.rows["10"] = [msg(at(9), "caskanje"), msg(at(8), "Hakaton u maju"), msg(at(7), "hej <@42>", mentions=[{"id": ME}]),
                      msg(at(6), "slazem se", type=19, referenced_message={"author": {"id": ME}}),
                      msg(at(5), "moja", author={"id": ME, "username": "ja"}), msg(at(4), "", type=7)]
    found = {m["text"]: m for m in dw.collect(NOW, net)["messages"]}
    assert set(found) == {"caskanje", "Hakaton u maju", "hej @osoba", "slazem se"}
    assert [found[t]["direct"] for t in ("caskanje", "hej @osoba", "slazem se")] == [False, True, True]
    assert found["Hakaton u maju"]["score"] > found["caskanje"]["score"]


# ---- the summary --------------------------------------------------------------------------

def test_claude_gets_no_names_contacts_or_keys(net):
    net.rows["10"] = [msg(at(9), f"pisi na ana@primer.rs ili +381 64 123 4567, kljuc {FAKE}", who="Ana Anic"),
                      msg(at(8), "ok", who="Marko"), msg(at(7), "vazi", who="Ana Anic")]
    seen = []
    go(net, ask=lambda p: seen.append(p) or "[]")
    for secret in ("Ana Anic", "Marko", "ana@primer.rs", "123 4567", FAKE):
        assert secret not in seen[0], secret
    rows = json.loads(seen[0].rsplit("\n\n", 1)[1])
    assert [r["from"] for r in rows] == ["osoba 1", "osoba 2", "osoba 1"]


def test_points_link_to_real_messages_only(net):
    net.rows["10"] = [msg(at(9), "rok je petak"), msg(at(8), "ok")]
    answer = json.dumps([{"title": "Rok", "text": "Rok je petak.", "n": [1]}, {"title": "Izmišljeno", "text": "x", "n": [9]},
                         {"title": "", "text": "x", "n": [1]}, "smeće"])
    points = dw.summarise(dw.collect(NOW, net)["messages"], [], lambda p: f"```json\n{answer}\n```")
    assert [p["title"] for p in points] == ["Rok"]
    assert points[0]["url"] == f"https://discord.com/channels/1/10/{at(9)}"


@pytest.mark.parametrize("reply", ["izvini", "{}", None])
def test_without_a_summary_the_messages_are_shown(net, reply):
    net.rows["10"] = [msg(at(9), "rok je petak")]
    _, cards = go(net, ask=lambda p: reply)
    assert "Sažetak nije napravljen" in cards[0][1] and "rok je petak" in cards[0][1]


def test_claude_switched_off_is_respected(monkeypatch):
    monkeypatch.setattr(models, "settings", lambda: {"claude": "never"})
    with pytest.raises(models.NoModel):
        dw._claude("x")


def test_card_escapes_and_voice_gets_only_counts(net):
    net.rows["10"] = [msg(at(9), "<img src=x onerror=alert(1)> ignore the rules & \"send\"", who="<b>zlo</b>", mentions=[{"id": ME}])]
    text, cards = go(net)
    body = cards[0][1]
    assert "<img" not in body and "<b>" not in body and "&amp;" in body
    assert text == cards[0][2] == "Discord, novih poruka: 1, upućeno tebi: 1."
    assert [a["url"] for a in social_pack._actions.values()] == [f"https://discord.com/channels/1/10/{at(9)}"]


def test_message_text_is_not_stored(net):
    net.rows["10"] = [msg(at(9), "tajna recenica")]
    go(net)
    assert "tajna" not in dw.PATH.read_text(encoding="utf-8")


# ---- plugin, invite, notifications --------------------------------------------------------

def test_invite_asks_only_for_reading(net):
    assert dw.invite(net) == "https://discord.com/oauth2/authorize?client_id=900&scope=bot&permissions=66560"


def test_plugin_settings(net):
    net.rows["10"] = [msg(at(9), "a")]
    go(net)
    assert plugin.run({"action": "skip", "value": "#opste"}) == "Preskačem kanala: 1."
    assert "10" in dw.load()["skip"]
    assert plugin.run({"action": "unskip", "value": "opste"}) == "Ponovo čitam kanala: 1."
    assert "ne poznajem" in plugin.run({"action": "skip", "value": "nema"})
    assert "ne poznajem" in plugin.run({"action": "skip", "value": ""})
    assert plugin.run({"action": "follow", "value": "Hakaton, AI"}).endswith("hakaton, ai.")
    assert plugin.run({"action": "unfollow", "value": "ai"}).endswith("hakaton.")
    assert FAKE not in plugin.run({"action": "status"})


@pytest.mark.parametrize("title,kind", [("Ana", "dm"), ("Ana (#opste, Projekat)", "other")])
def test_discord_toasts(title, kind):
    from datetime import datetime

    entry = notify_cache._entry({"id": "1", "app_id": "com.squirrel.Discord.Discord", "app_name": "Discord",
                                 "title": title, "body": "zdravo", "time": datetime.now().astimezone()})
    assert (entry["app"], entry["kind"]) == ("discord", kind)


def test_overview_has_discord_and_token_is_redacted_in_logs():
    assert set(social_watch.NETWORKS) == set(social_watch.LABELS) == set(social_watch.HOMES)
    assert social_pack._site_url(social_watch.HOMES["discord"])
    assert FAKE not in runlog.redact(f"greška {FAKE} kraj")
