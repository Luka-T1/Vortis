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
