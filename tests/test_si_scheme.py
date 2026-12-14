"""Tests for compound_registry.si_scheme (scheme files and the keep-edited rule)."""

from __future__ import annotations

import hashlib
import json
import os
import xml.etree.ElementTree as ET

from si_samples import CS1, CS2, sample_document

from compound_registry import si_scheme


def doc_entries():
    first, second = sample_document().entries
    return first, second


def test_scheme_cdxml_of_an_entry_with_a_step():
    _first, second = doc_entries()
    text = si_scheme.scheme_cdxml(second)
    assert text is not None
    root = ET.fromstring(text.split("\n", 2)[2])
    assert root.tag == "CDXML"
    assert len(list(root.iter("arrow"))) == 1 or root.find(".//arrow") is not None
    assert "NaBH" in text and CS2 in text


def test_no_scheme_gives_none():
    first, _second = doc_entries()
    assert si_scheme.scheme_cdxml(first) is None


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def manifest(folder):
    return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def test_first_sync_writes_files_and_manifest(tmp_path):
    folder = tmp_path / "schemes"
    sync = si_scheme.sync_schemes(folder, {CS2: "<a/>", CS1: "<b/>"})
    assert sorted(sync.written) == [f"{CS1}.cdxml", f"{CS2}.cdxml"]
    assert sync.kept == [] and sync.warnings == []
    assert sync.paths[CS2] == folder / f"{CS2}.cdxml"
    assert (folder / f"{CS2}.cdxml").read_text(encoding="utf-8") == "<a/>"
    assert manifest(folder) == {"version": 1, "files": {
        f"{CS1}.cdxml": sha("<b/>"), f"{CS2}.cdxml": sha("<a/>")}}
    assert [p.name for p in folder.iterdir() if p.name.endswith(".tmp")] == []


def test_unedited_file_is_regenerated_and_unchanged_file_is_not_touched(tmp_path):
    folder = tmp_path / "schemes"
    si_scheme.sync_schemes(folder, {CS2: "<a/>"})
    path = folder / f"{CS2}.cdxml"
    os.utime(path, (1_000_000, 1_000_000))
    again = si_scheme.sync_schemes(folder, {CS2: "<a/>"})
    assert again.written == [f"{CS2}.cdxml"] and again.kept == []
    assert path.stat().st_mtime == 1_000_000            # same text: not rewritten
    third = si_scheme.sync_schemes(folder, {CS2: "<a2/>"})
    assert third.written == [f"{CS2}.cdxml"]
    assert path.read_text(encoding="utf-8") == "<a2/>"
    assert manifest(folder)["files"][f"{CS2}.cdxml"] == sha("<a2/>")


def test_edited_file_is_kept(tmp_path):
    folder = tmp_path / "schemes"
    si_scheme.sync_schemes(folder, {CS2: "<a/>"})
    path = folder / f"{CS2}.cdxml"
    path.write_text("<edited by the user/>", encoding="utf-8")
    sync = si_scheme.sync_schemes(folder, {CS2: "<new/>"})
    assert sync.kept == [f"{CS2}.cdxml"] and sync.written == []
    assert sync.paths[CS2] == path
    assert path.read_text(encoding="utf-8") == "<edited by the user/>"
    assert manifest(folder)["files"][f"{CS2}.cdxml"] == sha("<a/>")      # record unchanged
    # and again: still kept
    assert si_scheme.sync_schemes(folder, {CS2: "<new/>"}).kept == [f"{CS2}.cdxml"]


def test_deleted_file_is_written_again(tmp_path):
    folder = tmp_path / "schemes"
    si_scheme.sync_schemes(folder, {CS2: "<a/>"})
    (folder / f"{CS2}.cdxml").unlink()
    sync = si_scheme.sync_schemes(folder, {CS2: "<a/>"})
    assert sync.written == [f"{CS2}.cdxml"] and (folder / f"{CS2}.cdxml").is_file()


def test_edited_file_deleted_then_new_text_is_written(tmp_path):
    folder = tmp_path / "schemes"
    si_scheme.sync_schemes(folder, {CS2: "<a/>"})
    path = folder / f"{CS2}.cdxml"
    path.write_text("<edited/>", encoding="utf-8")
    path.unlink()
    sync = si_scheme.sync_schemes(folder, {CS2: "<new/>"})
    assert path.read_text(encoding="utf-8") == "<new/>" and sync.kept == []


def test_file_without_a_record_is_kept_unless_identical(tmp_path):
    folder = tmp_path / "schemes"
    folder.mkdir()
    (folder / f"{CS1}.cdxml").write_text("<mine/>", encoding="utf-8")
    (folder / f"{CS2}.cdxml").write_text("<a/>", encoding="utf-8")
    sync = si_scheme.sync_schemes(folder, {CS1: "<x/>", CS2: "<a/>"})
    assert sync.kept == [f"{CS1}.cdxml"] and sync.written == [f"{CS2}.cdxml"]
    assert (folder / f"{CS1}.cdxml").read_text(encoding="utf-8") == "<mine/>"
    assert manifest(folder)["files"] == {f"{CS2}.cdxml": sha("<a/>")}


def test_records_of_other_files_are_kept(tmp_path):
    folder = tmp_path / "schemes"
    si_scheme.sync_schemes(folder, {CS1: "<b/>", CS2: "<a/>"})
    si_scheme.sync_schemes(folder, {CS2: "<a2/>"})       # CS1 left the SI for now
    files = manifest(folder)["files"]
    assert files[f"{CS1}.cdxml"] == sha("<b/>") and files[f"{CS2}.cdxml"] == sha("<a2/>")
    assert (folder / f"{CS1}.cdxml").is_file()           # never deleted


def test_damaged_manifest_keeps_existing_files_and_warns(tmp_path):
    folder = tmp_path / "schemes"
    folder.mkdir()
    (folder / "manifest.json").write_text("{not json", encoding="utf-8")
    (folder / f"{CS2}.cdxml").write_text("<old/>", encoding="utf-8")
    sync = si_scheme.sync_schemes(folder, {CS2: "<a/>", CS1: "<b/>"})
    assert sync.kept == [f"{CS2}.cdxml"] and sync.written == [f"{CS1}.cdxml"]
    assert any("manifest.json is damaged" in w for w in sync.warnings)
    assert manifest(folder)["files"] == {f"{CS1}.cdxml": sha("<b/>")}


def test_write_problems_are_warnings(tmp_path, monkeypatch):
    folder = tmp_path / "schemes"

    def refuse(src, dst):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(si_scheme.os, "replace", refuse)
    sync = si_scheme.sync_schemes(folder, {CS2: "<a/>"})
    assert sync.written == [] and sync.paths == {}
    assert any("could not be written" in w for w in sync.warnings)
    assert [p.name for p in folder.iterdir()] == []      # no temporary file left behind


def test_unmakeable_folder_is_a_warning(tmp_path):
    blocker = tmp_path / "schemes"
    blocker.write_text("a file in the way", encoding="utf-8")
    sync = si_scheme.sync_schemes(blocker, {CS2: "<a/>"})
    assert sync.written == [] and sync.warnings and "could not be made" in sync.warnings[0]
