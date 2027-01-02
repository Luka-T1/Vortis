import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from actions import code_helper, dev_agent, file_controller, reminder


def test_two_reminders_for_the_same_minute_both_survive(tmp_path, monkeypatch):
    tasks = {}
    monkeypatch.setattr(reminder, "_scripts_dir", lambda: tmp_path)
    monkeypatch.setattr(reminder, "_get_os", lambda: "windows")
    monkeypatch.setattr(reminder, "_mirror_to_cloud", lambda *a: "")
    monkeypatch.setattr(reminder, "_add_spoken_routine", lambda *a: "")
    monkeypatch.setattr(reminder, "_schedule_windows", lambda dt, name, script, msg: tasks.update({name: script}) or name)
    at = datetime.now() + timedelta(days=1)
    for message in ("call the lab", "take the pills"):
        answer = reminder.reminder({"date": f"{at:%Y-%m-%d}", "time": "09:00", "message": message})
        assert answer.startswith("Reminder set")
    assert len(tasks) == 2
    bodies = [Path(s).read_text(encoding="utf-8") for s in tasks.values()]
    assert any("call the lab" in b for b in bodies) and any("take the pills" in b for b in bodies)


def test_reminder_task_xml_survives_an_ampersand_in_the_path(tmp_path, monkeypatch):
    seen = []

    def run(cmd, **kw):
        seen.append(ET.fromstring(Path(cmd[5]).read_bytes()))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(reminder, "_scripts_dir", lambda: tmp_path)
    monkeypatch.setattr(reminder.subprocess, "run", run)
    script = tmp_path / "R&D" / "r.py"
    assert reminder._schedule_windows(datetime(2030, 1, 1, 9), "t", script, "x") == "t"
    args = seen[0].find(".//{*}Arguments").text
    assert args == f'"{script}"'


def test_screen_debug_leaves_the_file_alone(tmp_path, monkeypatch):
    source = tmp_path / "app.py"
    source.write_text("a = 1\n" * 2000, encoding="utf-8")
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"png")
    monkeypatch.setattr(code_helper, "_take_screenshot", lambda: shot)
    monkeypatch.setattr(code_helper.gemini, "call", lambda *a, **k: SimpleNamespace(text="Fix:\n```python\na = 2\n```"))
    answer = code_helper._screen_debug_action("why", str(source), None)
    assert source.read_text(encoding="utf-8") == "a = 1\n" * 2000
    assert "was not changed" in answer


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(file_controller, "_SAFE_ROOTS", [tmp_path])
    return tmp_path


@pytest.mark.parametrize("act", [file_controller.move_file, file_controller.copy_file])
def test_move_and_copy_never_replace_a_file(home, act):
    (home / "r.txt").write_text("new", encoding="utf-8")
    (home / "old").mkdir()
    (home / "old" / "r.txt").write_text("old", encoding="utf-8")
    assert "already exists" in act(str(home / "r.txt"), destination=str(home / "old"))
    assert (home / "r.txt").read_text() == "new" and (home / "old" / "r.txt").read_text() == "old"


def test_move_and_copy_still_work(home):
    (home / "a.txt").write_text("a", encoding="utf-8")
    (home / "d").mkdir()
    assert file_controller.copy_file(str(home / "a.txt"), destination=str(home / "d")).startswith("Copied")
    assert file_controller.move_file(str(home / "a.txt"), destination=str(home / "b.txt")).startswith("Moved")
    assert (home / "b.txt").exists() and (home / "d" / "a.txt").exists()


def test_create_refuses_an_existing_file(home):
    (home / "a.txt").write_text("mine", encoding="utf-8")
    assert "already exists" in file_controller.create_file(str(home / "a.txt"), content="x")
    assert (home / "a.txt").read_text() == "mine"


def test_no_file_action_touches_the_switches(home):
    keys, other = home / "cloud-keys.env", home / "x.txt"
    other.write_text("VORTIS_SEND_ENABLED=1", encoding="utf-8")
    for answer in (file_controller.create_file(str(keys), content="VORTIS_SEND_ENABLED=1"),
                   file_controller.copy_file(str(other), destination=str(keys)),
                   file_controller.move_file(str(other), destination=str(keys)),
                   file_controller.rename_file(str(other), new_name=keys.name)):
        assert answer.startswith("status=failed")
    assert not keys.exists() and other.exists()


def test_undo_of_a_write_restores_the_exact_bytes(home, monkeypatch):
    undo = []
    monkeypatch.setattr(file_controller, "push_undo", lambda label, fn: undo.append(fn))
    target = home / "cp1250.txt"
    target.write_bytes("šđčćž\r\n".encode("cp1250"))
    file_controller.write_file(str(target), content="x")
    undo[0]()
    assert target.read_bytes() == "šđčćž\r\n".encode("cp1250")


def _model(monkeypatch, answer):
    asked = []
    monkeypatch.setattr(code_helper.gemini, "call",
                        lambda contents, **k: asked.append(contents) or SimpleNamespace(text=answer))
    return asked


def test_optimize_sends_the_whole_file_and_refuses_a_cut_answer(tmp_path, monkeypatch):
    source = tmp_path / "big.py"
    text = "x = 1\n" * 1500 + "tail = 1\n"
    source.write_text(text, encoding="utf-8")
    asked = _model(monkeypatch, "x = 1")
    answer = code_helper._optimize_action(str(source), "", "python", "", None)
    assert "tail = 1" in asked[0] and "incomplete" in answer
    assert source.read_text(encoding="utf-8") == text


def test_optimize_honours_output_path(tmp_path, monkeypatch):
    source, out = tmp_path / "a.py", tmp_path / "b.py"
    source.write_text("a = 1\n", encoding="utf-8")
    _model(monkeypatch, "a = 2")
    code_helper._optimize_action(str(source), "", "python", str(out), None)
    assert source.read_text() == "a = 1\n" and out.read_text() == "a = 2"


def test_build_does_not_claim_success_for_code_that_never_ran(tmp_path, monkeypatch):
    _model(monkeypatch, "<p>hi</p>")
    answer = code_helper._build("a page", "html", str(tmp_path / "a.html"), "", 5)
    assert "not confirmed" in answer


def test_string_args_reach_the_program(tmp_path):
    script = tmp_path / "a.py"
    script.write_text("import sys\nprint(sys.argv[1:])\n", encoding="utf-8")
    assert "['--name', 'a b']" in code_helper._run_file(script, '--name "a b"', 60)


def test_a_new_project_never_lands_in_a_used_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(dev_agent, "PROJECTS_DIR", tmp_path)
    (tmp_path / "game").mkdir()
    assert dev_agent._fresh_dir("game") == tmp_path / "game"
    (tmp_path / "game" / "main.py").write_text("mine")
    assert dev_agent._fresh_dir("game") == tmp_path / "game_2"


@pytest.mark.parametrize("code, ran", [("print('0 failed, no error')", True), ("raise SystemExit(3)", False)])
def test_project_result_follows_the_exit_code(tmp_path, code, ran):
    (tmp_path / "main.py").write_text(code)
    assert dev_agent._try_project("python main.py", tmp_path)[0] is ran


def test_project_with_a_missing_command_is_not_called_working(tmp_path):
    assert dev_agent._try_project("no-such-program-x main", tmp_path)[0] is None
