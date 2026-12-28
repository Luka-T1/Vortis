import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from core.inventor import kernel, ops
from core.inventor.com import ComWorker
from core.inventor.f1_watch import F1Watch
from core.inventor.service import InventorService
from core.inventor.versions import Versions
from tests.test_inventor import Box, Coll


class Doc:
    """A part whose file holds its height; that is all a version has to bring back."""

    DocumentType = ops.PART_DOCUMENT

    def __init__(self, app, height, path="", ident="{AAAA-1111}"):
        self.app, self.height, self.FullFileName, self.InternalName = app, height, path, ident
        self.DisplayName = Path(path).name if path else "Part1"
        self.Dirty = False
        self.ReferencingDocuments = Coll()
        self.ActiveMaterial = NS(DisplayName="Steel")
        self.writes = True

    @property
    def ComponentDefinition(self):
        h = self.height
        params = NS(UserParameters=Coll(), ModelParameters=Coll([NS(Name="d0", Expression=f"{h} mm")]))
        feats = Coll([NS(Name="Extrusion1")] + ([NS(Name="Hole1")] if h > 30 else []))
        return NS(SurfaceBodies=NS(Count=1, Item=lambda i: NS(RangeBox=Box((0, 0, 0), (6, 4, h / 10)))),
                  Features=feats, Parameters=params, MassProperties=NS(Volume=2.4 * h, Mass=0.01 * h))

    def SaveAs(self, path, copy):
        assert copy and self.app.SilentOperation
        if self.writes:
            Path(path).write_text(str(self.height))

    def Close(self, skip):
        assert skip
        self.app.closed.append(self)
        self.app.docs.remove(self)


class App:
    Caption = "Inventor"
    SilentOperation = False

    def __init__(self):
        self.docs, self.closed = [], []
        app = self

        class Documents:
            def Open(self, path, visible):
                app.docs.append(Doc(app, int(Path(path).read_text()), path))

            def Add(self, kind, template, visible):
                app.docs.append(Doc(app, int(Path(template).read_text()), ident="{BBBB-2222}"))

        self.Documents = Documents()

    @property
    def ActiveDocument(self):
        return self.docs[-1] if self.docs else None


@pytest.fixture
def rig(tmp_path):
    app = App()
    svc = InventorService(ComWorker(connect=lambda launch: app))
    svc._versions = Versions(tmp_path / "Versions")
    svc._f1 = F1Watch(tmp_path / "f1.json")
    path = tmp_path / "Nosac.ipt"
    path.write_text("20")
    app.docs.append(Doc(app, 20, str(path)))
    return NS(app=app, svc=svc, path=path, root=tmp_path / "Versions")


def edit(rig, height, saved=True):
    doc = rig.app.ActiveDocument
    doc.height, doc.Dirty = height, not saved
    if saved and doc.FullFileName:
        Path(doc.FullFileName).write_text(str(height))


def rows(rig):
    return json.loads(next(rig.root.glob("*/index.json")).read_text(encoding="utf-8"))["versions"]


def test_save_and_list(rig):
    assert "no saved versions" in rig.svc.run("versions")
    assert "Saved version 1 (pre rupa) of Nosac" in rig.svc.run("version_save", {"name": "pre rupa"})
    edit(rig, 25)
    rig.svc.run("version_save")
    text = rig.svc.run("versions")
    assert "versions: 2" in text and text.index("version 2") < text.index("version 1 (pre rupa)")
    assert "60 × 40 × 20 mm" in text
    assert rig.app.SilentOperation is False


def test_compare_with_the_open_part_and_with_another_version(rig):
    rig.svc.run("version_save")
    edit(rig, 40)
    text = rig.svc.run("version_compare", {"version": "1"})
    for part in ("60 × 40 × 20 mm -> 60 × 40 × 40 mm", "+100.0%", "added: Hole1", "d0 20 mm -> 40 mm"):
        assert part in text
    rig.svc.run("version_save")
    assert "From version 2 to version 1:" in rig.svc.run("version_compare", {"version": 2, "with_version": 1})
    assert "no difference" in rig.svc.run("version_compare", {"version": "last"})


def test_restore_replaces_the_file_and_can_be_reversed(rig):
    rig.svc.run("version_save")
    edit(rig, 40)
    rig.svc.doc_steps = 5
    kernel._KERNELS["old"] = object()
    text = rig.svc.run("version_restore", {"version": "1"})
    assert "back at version 1" in text and "state before that is version 2" in text and "WARNING" not in text
    assert rig.path.read_text() == "20" and rig.app.ActiveDocument.height == 20
    assert len(rig.app.docs) == 1 and rig.svc.doc_steps == 0 and not kernel._KERNELS
    assert not list(rig.path.parent.glob("*.vortis"))
    rig.svc.run("version_restore", {"version": "2"})
    assert rig.path.read_text() == "40"


def test_last_is_the_last_one_the_user_saved(rig):
    rig.svc.run("version_save")
    edit(rig, 40)
    rig.svc.run("version_restore")
    edit(rig, 50)
    rig.svc.run("version_restore", {"version": "last"})
    assert rig.app.ActiveDocument.height == 20


def test_unsaved_changes_and_the_file_on_disk_are_both_kept(rig):
    rig.svc.run("version_save")
    edit(rig, 30)
    edit(rig, 45, saved=False)
    rig.svc.run("version_restore", {"version": 1})
    folder = next(rig.root.iterdir())
    assert [(folder / r["file"]).read_text() for r in rows(rig)] == ["20", "45", "30"]
    assert "never measured" in rig.svc.run("version_compare", {"version": 3})
    assert "not measured" in rig.svc.run("versions")


def test_unsaved_part_goes_back_and_keeps_its_history_and_f1_mark(rig):
    rig.app.docs[:] = [Doc(rig.app, 20)]
    rig.svc.f1().parts["{AAAA-1111}"] = {"kind": "brake_caliper"}
    rig.svc.run("version_save")
    edit(rig, 40)
    assert "back at version 1" in rig.svc.run("version_restore", {"version": 1})
    assert [d.height for d in rig.app.docs] == [20]
    assert "versions: 2" in rig.svc.run("versions")
    assert "{BBBB-2222}" in rig.svc.f1().parts


def test_refused_restores_change_nothing(rig):
    assert "no saved versions" in rig.svc.run("version_restore")
    rig.svc.run("version_save")
    assert "there is no version '7'" in rig.svc.run("version_restore", {"version": 7})
    edit(rig, 40)
    rig.app.ActiveDocument.ReferencingDocuments.append(object())
    assert "assembly" in rig.svc.run("version_restore", {"version": 1})
    assert rig.path.read_text() == "40" and not rig.app.closed and len(rows(rig)) == 1


def test_a_backup_that_was_not_written_stops_the_restore(rig):
    rig.svc.run("version_save")
    edit(rig, 40)
    rig.app.ActiveDocument.writes = False
    assert "did not write" in rig.svc.run("version_restore", {"version": 1})
    assert rig.path.read_text() == "40" and not rig.app.closed


def test_a_locked_file_opens_the_part_again(rig, monkeypatch):
    rig.svc.run("version_save")
    edit(rig, 40)

    replace = os.replace

    def locked(a, b):
        if str(b) == str(rig.path):
            raise PermissionError("in use")
        replace(a, b)

    monkeypatch.setattr("core.inventor.versions.os.replace", locked)
    assert "could not be replaced" in rig.svc.run("version_restore", {"version": 1})
    assert rig.app.ActiveDocument.height == 40 and not list(rig.path.parent.glob("*.vortis"))


def test_a_copy_has_its_own_history_and_a_moved_file_keeps_it(rig):
    rig.svc.run("version_save")
    copy = rig.path.with_name("Kopija.ipt")
    shutil.copyfile(rig.path, copy)
    rig.app.docs[:] = [Doc(rig.app, 20, str(copy))]
    assert "no saved versions" in rig.svc.run("versions")
    rig.path.unlink()
    assert "versions: 1" in rig.svc.run("versions")


def test_a_damaged_index_never_costs_a_version_file(rig):
    rig.svc.run("version_save")
    old = next(rig.root.iterdir())
    (old / "index.json").write_text("{")
    edit(rig, 40)
    assert "Saved version 1" in rig.svc.run("version_save")
    assert (old / "v001.ipt").read_text() == "20"


def test_the_list_and_the_comparison_are_shown_on_the_hud():
    from core import result_view

    text = "Nosac, versions: 1\n- version 1"
    assert result_view.text_for("inventor", {"action": "versions"}, text) == ("Inventor", text)
    assert result_view.text_for("inventor", {"action": "version_compare"}, "Not done: no open part.") is None
    assert result_view.text_for("inventor", {"action": "hole"}, "Done: hole.") is None


def test_plugin_offers_versions():
    from plugins.inventor import PLUGIN

    props = PLUGIN["parameters"]["properties"]
    assert {"version_save", "versions", "version_compare", "version_restore"} <= set(props["action"]["enum"])
    assert {"version", "with_version"} <= set(props)
