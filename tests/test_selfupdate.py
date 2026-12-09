from core import selfupdate


def test_describe_up_to_date_and_lists():
    assert selfupdate.describe({"behind": 0}) == "Everything is up to date."
    info = {"behind": 7, "branch": "main", "subjects": [f"s{i}" for i in range(7)]}
    assert selfupdate.describe(info) == "7 update(s) on main: s0; s1; s2; s3; s4 and 2 more."


def test_needs_packages():
    assert selfupdate.needs_packages(["core/x.py", "requirements.txt"])
    assert not selfupdate.needs_packages(["core/x.py", "docs/requirements.md"])


def test_check_reads_real_repo():
    info = selfupdate.check()
    assert info["branch"] and info["behind"] >= 0 and info["ahead"] >= 0
