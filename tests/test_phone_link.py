from core import phone_link


def test_config_roundtrip_and_ids(tmp_path):
    p = tmp_path / "t.env"
    phone_link.write_config({"TELEGRAM_BOT_TOKEN": "1:abc", "TELEGRAM_CHAT_IDS": "12, -34;x"}, p)
    cfg = phone_link.read_config(p)
    assert cfg["TELEGRAM_BOT_TOKEN"] == "1:abc"
    assert phone_link.chat_ids(cfg) == {12, -34}


def test_chunks_split_on_lines():
    text = ("line\n" * 2000).strip()
    parts = phone_link.chunks(text, 1000)
    assert all(len(p) <= 1000 for p in parts) and "".join(parts).count("line") == 2000
    assert phone_link.chunks("") == ["(empty)"]


def test_only_paired_chats_are_answered(tmp_path):
    p = tmp_path / "t.env"
    phone_link.write_config({"TELEGRAM_BOT_TOKEN": "1:abc"}, p)
    seen = []
    link = phone_link.PhoneLink(lambda t: seen.append(t) or "done", lambda _: None, p)
    assert link.on_message(5, "hello") is None
    code = link.new_pair_code()
    assert link.on_message(5, "000000") is None
    assert link.on_message(5, f"/pair {code}").startswith("Paired.")
    assert phone_link.chat_ids(phone_link.read_config(p)) == {5}
    assert link.on_message(5, "find my thesis") == "done" and seen == ["find my thesis"]
    assert link.on_message(6, "hi") is None
    assert link.pair_code == ""


def test_pair_code_expires_and_locks_after_wrong_guesses(tmp_path, monkeypatch):
    p = tmp_path / "t.env"
    phone_link.write_config({"TELEGRAM_BOT_TOKEN": "1:abc"}, p)
    link = phone_link.PhoneLink(lambda t: "done", lambda _: None, p)
    code = link.new_pair_code()
    wrong = "100000" if code != "100000" else "100001"
    for _ in range(phone_link.PAIR_TRIES):
        assert link.on_message(7, wrong) is None
    assert link.pair_code == ""
    assert link.on_message(7, code) is None
    code = link.new_pair_code()
    monkeypatch.setattr(phone_link.time, "monotonic", lambda: link.pair_until + 1)
    assert link.on_message(7, code) is None
    assert phone_link.chat_ids(phone_link.read_config(p)) == set()
