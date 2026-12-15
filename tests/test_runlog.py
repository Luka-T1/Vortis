import sys
import threading

from core import runlog


def read(run):
    run.stream.flush()
    return (run.dir / runlog.NAME).read_text(encoding="utf-8")


def test_start_line_has_pid_branch_commit(tmp_path):
    run = runlog.RunLog(tmp_path)
    run.line("START " + runlog.describe_run(runlog.Path(__file__).resolve().parent.parent))
    text = read(run)
    assert "pid=" in text and "branch=" in text and "commit=" in text
    run.stream.close()


def test_redaction_removes_keys_and_tokens():
    out = runlog.redact("key AIzaSyA1234567890abcdefghijklmnop and token=abcdef123456 and Bearer abcdefghijklmnopqrstuv")
    assert "AIza" not in out and "abcdef123456" not in out and "abcdefghijklmnop" not in out


def test_rotation_keeps_numbered_files(tmp_path):
    stream = runlog.RotatingStream(tmp_path / "x.log", max_bytes=200, keep=3)
    for i in range(40):
        stream.write(f"line {i:04d} " + "a" * 30 + "\n")
    stream.close()
    names = sorted(p.name for p in tmp_path.iterdir())
    assert "x.log" in names and "x.log.1" in names
    assert "x.log.4" not in names


def test_uncaught_exceptions_are_logged_from_main_and_thread(tmp_path):
    run = runlog.RunLog(tmp_path)
    saved = (sys.excepthook, threading.excepthook, sys.unraisablehook)
    run.install_hooks()
    try:
        try:
            raise ValueError("boom-main")
        except ValueError:
            sys.excepthook(*sys.exc_info())

        def work():
            raise RuntimeError("boom-thread")

        quiet = threading.excepthook
        t = threading.Thread(target=work, name="worker-x")
        t.start()
        t.join()
        assert quiet is threading.excepthook
    finally:
        sys.excepthook, threading.excepthook, sys.unraisablehook = saved
    text = read(run)
    assert "UNCAUGHT main thread ValueError: boom-main" in text
    assert "UNCAUGHT thread worker-x RuntimeError: boom-thread" in text
    run.stream.close()


def test_exit_line_written_once(tmp_path):
    run = runlog.RunLog(tmp_path)
    run.exit_line()
    run.exit_line()
    assert read(run).count("EXIT normal") == 1
    run.stream.close()


def test_previous_fault_is_merged_and_cleared(tmp_path):
    (tmp_path / runlog.FAULT).write_text("Windows fatal exception: access violation\n", encoding="utf-8")
    run = runlog.RunLog(tmp_path)
    run.merge_previous_fault()
    assert "access violation" in read(run)
    assert (tmp_path / runlog.FAULT).read_text(encoding="utf-8") == ""
    run.stream.close()
