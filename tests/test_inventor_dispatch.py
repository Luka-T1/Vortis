"""Type descriptions come from the local type library, and misspelt parameters are refused."""
import pytest

from core.inventor.ops import ModelError
from core.inventor.params import strict

pythoncom = pytest.importorskip("pythoncom")


def test_real_com_object_is_described_once_and_usable():
    from win32com.client import dynamic

    from core.inventor import dispatch

    pythoncom.CoInitialize()
    try:
        raw = dynamic.Dispatch("Scripting.Dictionary")
        a = dispatch.wrap(raw)
        a.Add("k", 5)
        known = len(dispatch._TYPES)
        b = dispatch.wrap(dynamic.Dispatch("Scripting.Dictionary"))
        assert a.Count == 1 and a.Exists("k") and b.Count == 0
        assert len(dispatch._TYPES) == known
        b.Add("other", 6)
        assert b.Add.__func__ is a.Add.__func__         # compiled once per type, bound to its own object
        assert a.Exists("k") and not a.Exists("other") and b.Exists("other") and not b.Exists("k")
        with pytest.raises(AttributeError):
            a.NoSuchMember
    finally:
        pythoncom.CoUninitialize()


def test_enum_value_is_read_from_the_type_library():
    from win32com.client import dynamic

    from core.inventor import dispatch

    pythoncom.CoInitialize()
    try:
        d = dynamic.Dispatch("Scripting.Dictionary")
        assert dispatch.enum_value(d, "CompareMethod", "TextCompare") == 1
        with pytest.raises(LookupError):
            dispatch.enum_value(d, "CompareMethod", "NoSuchMember")
    finally:
        pythoncom.CoUninitialize()


def test_unused_parameter_is_refused_with_its_name():
    with pytest.raises(ModelError, match="radius_end"):
        strict({"type": "fillet", "radius": 2, "radius_end": 4}, "type", lambda q: q["radius"])


def test_used_and_optional_parameters_pass():
    assert strict({"type": "x", "a": 1, "b": 2}, "type", lambda q: q["a"] + q.get("b", 0)) == 3
