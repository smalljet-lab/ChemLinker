"""NMR index: code rule, read-once scanning, claims, rows, service, host and CLI.

Fake Bruker trees are built in tmp_path; nothing here touches a network drive
and no real scan process is ever started.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import struct
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest
from rdkit import Chem
from rdkit.Chem import rdDepictor

from compound_registry import cli, nmr_index, protocol
from compound_registry.config import load_config
from compound_registry.errors import RegistryError
from compound_registry.host import HomeChoice, serve
from compound_registry.nmr_index import NmrIndexDb, RealFs, find_codes, parse_acqus
from compound_registry.service import RegistryService

NOW = 1_800_000_000.0     # the fake clock
DAY = 86400.0


# --------------------------------------------------------------------------- helpers

def molfile(smiles: str) -> str:
    mol = Chem.MolFromSmiles(smiles)
    rdDepictor.Compute2DCoords(mol)
    return Chem.MolToMolBlock(mol)


def acqus_text(date=1729608257, usera=("", "", "", "", ""), exp="_Proton_16") -> str:
    lines = ["##TITLE= Parameter file", "##JCAMP-DX= 5.0", f"##$DATE= {date}",
             "##$P= (0..3)", "1 2 3 4", "##$NUC1= <1H>", "##$PULPROG= <zg30>",
             f"##$EXP= <{exp}>", "##$SOLVENT= <CDCl3>"]
    lines += [f"##$USERA{i}= <{v}>" for i, v in enumerate(usera, 1)]
    return "\n".join(lines) + "\n##END=\n"


def make_dataset(root: Path, name: str, experiments: dict | None = None, *, age_h: float = 100,
                 now: float = NOW) -> Path:
    """``experiments``: {expno: {"titles": {procno: text|bytes}, "usera": (...), "2d": bool,
    "date": int}}."""
    ds = root / name
    ds.mkdir(parents=True)
    for expno, spec in (experiments or {}).items():
        exp = ds / str(expno)
        exp.mkdir()
        (exp / "acqus").write_text(acqus_text(usera=spec.get("usera", ("",) * 5),
                                              date=spec.get("date", 1729608257 + expno)),
                                   encoding="utf-8")
        if spec.get("2d"):
            (exp / "acqu2s").write_text("##END=\n")
        (exp / "fid").write_bytes(b"\0" * 8)
        for procno, text in spec.get("titles", {}).items():
            pd = exp / "pdata" / str(procno)
            pd.mkdir(parents=True)
            (pd / "title").write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
            (pd / "1r").write_bytes(b"\0")
    stamp = now - age_h * 3600
    os.utime(ds, (stamp, stamp))
    return ds


def titled(root: Path, name: str, title: str, **kw) -> Path:
    return make_dataset(root, name, {1: {"titles": {1: title}}}, **kw)


class Killed(BaseException):
    """A process killed in the middle: nothing is cleaned up."""


class CountingFs(RealFs):
    """Counts file reads and folder listings; can fail on demand."""

    def __init__(self):
        self.reads: list[str] = []
        self.lists: list[str] = []
        self.fail_on: set[str] = set()
        self.kill_after_reads: int | None = None

    def read_bytes(self, path, limit):
        if self.kill_after_reads is not None and len(self.reads) >= self.kill_after_reads:
            raise Killed()
        self.reads.append(path)
        if any(f in path for f in self.fail_on):
            raise PermissionError(13, "network error")
        return super().read_bytes(path, limit)

    def listdir(self, path):
        self.lists.append(path)
        return super().listdir(path)


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def fs():
    return CountingFs()


@pytest.fixture
def root(tmp_path) -> Path:
    path = tmp_path / "nmr"
    path.mkdir()
    return path


@pytest.fixture
def db(tmp_path, fs, clock):
    d = NmrIndexDb(tmp_path / "idx.sqlite", fs=fs, clock=clock)
    yield d
    d.close()


def configure(db, *folders, acronym="ABC"):
    db.set_settings({"acronym": acronym, "folders": [str(f) for f in folders]})


def rows_of(db):
    s = db.settings()
    return db.build_rows(s["folders"], s["acronym"])[0]


# --------------------------------------------------------------------------- code rule

@pytest.mark.parametrize("text, expected", [
    ("Nummer ABC-017-FC2-A1-8", ["ABC-017"]),
    ("ABC-002-FC-B1-7", ["ABC-002"]),
    ("Nummer ABC010-FC-2-8", []),
    ("ABC 017", []),
    ("ABC-001-cosy", ["ABC-001"]),
    ("abc-17", ["ABC-017"]),
    ("ABC-0017", ["ABC-017"]),
    ("XABC-1", []),
    ("1ABC-1", []),
    ("ABC-0171", ["ABC-171"]),
    ("ABC-17 and also ABC-18, ABC-17 again", ["ABC-017", "ABC-018"]),
    ("QRS885-2", []),
    ("LMN-649-4-7-rec", []),
    ("", []),
    ("Kuerzel XYZ\nNummer 1676\nExperiment 1H, 13C XYZ-1676, characteristics.", []),
])
def test_find_codes(text, expected):
    assert find_codes(text, "ABC") == expected


def test_find_codes_other_acronyms():
    assert find_codes("XYZ-1676 here", "xyz") == ["XYZ-1676"]
    assert find_codes("DEF-136", "DEF") == ["DEF-136"]


def test_parse_acqus_reads_only_the_needed_keys():
    p = parse_acqus(acqus_text(usera=("a b", "", "", "", "z")))
    assert p["NUC1"] == "1H" and p["PULPROG"] == "zg30" and p["EXP"] == "_Proton_16"
    assert p["SOLVENT"] == "CDCl3" and p["DATE"] == "1729608257"
    assert p["USERA1"] == "a b" and p["USERA2"] is None and p["USERA5"] == "z"
    assert "P" not in p and "TITLE" not in p


def test_decode_falls_back_to_latin1():
    assert nmr_index.decode_text("Kürzel".encode("latin-1")) == "Kürzel"
    assert nmr_index.decode_text("Kürzel".encode("utf-8")) == "Kürzel"


# --------------------------------------------------------------------------- scanning

def test_scan_finds_codes_and_reads_once(db, root, fs):
    titled(root, "chem.048", "Nummer ABC-017-FC2-A1-8")
    titled(root, "chem.020", "Nummer ABC010-FC-2-8")
    make_dataset(root, "empty_title", {1: {"titles": {1: b""}}})
    configure(db, root)
    first = db.run_scan()
    assert first.claimed and first.datasets_recorded == 3 and first.error is None
    assert [(r["code"], r["dataset"]) for r in rows_of(db)] == [("ABC-017", "chem.048")]
    reads = len(fs.reads)
    assert reads > 0
    second = db.run_scan()
    assert second.datasets_read == 0 and len(fs.reads) == reads


def test_new_dataset_is_picked_up_and_only_it_is_read(db, root, fs):
    titled(root, "a.1", "ABC-001")
    configure(db, root)
    db.run_scan()
    reads = len(fs.reads)
    titled(root, "a.2", "ABC-002")
    result = db.run_scan()
    assert result.datasets_read == 1 and len(fs.reads) > reads
    assert {r["code"] for r in rows_of(db)} == {"ABC-001", "ABC-002"}
    assert not any("a.1" in p for p in fs.reads[reads:])


def test_young_empty_folder_is_retried_and_old_one_recorded(db, root, clock):
    make_dataset(root, "young", {}, age_h=1)
    make_dataset(root, "old", {}, age_h=protocol.NMR_EMPTY_GRACE_H + 5)
    configure(db, root)
    first = db.run_scan()
    assert first.datasets_recorded == 1 and first.retried == 1
    again = db.run_scan()
    assert again.datasets_read == 1 and again.retried == 1       # only the young one
    clock.t += 2 * DAY
    third = db.run_scan()
    assert third.datasets_recorded == 1 and third.retried == 0
    assert db.run_scan().datasets_read == 0


def _set_age(path: Path, clock, age_h: float) -> None:
    stamp = clock.t - age_h * 3600
    os.utime(path, (stamp, stamp))


def test_young_dataset_is_read_again_until_a_read_after_the_grace(db, root, clock):
    # 1H measured, 13C still to come in the same dataset folder
    ds = make_dataset(root, "chem.051", {1: {"titles": {1: "Nummer ABC-020-crude"}}}, age_h=1)
    configure(db, root)
    assert db.run_scan().datasets_recorded == 1
    (row,) = rows_of(db)
    assert [e["expno"] for e in row["experiments"]] == [1]
    clock.t += 3600                     # one hour later the 13C is there
    exp2 = ds / "2" / "pdata" / "1"
    exp2.mkdir(parents=True)
    (ds / "2" / "acqus").write_text(acqus_text(), encoding="utf-8")
    (exp2 / "title").write_text("Nummer ABC-020-crude", encoding="utf-8")
    _set_age(ds, clock, 0.5)
    again = db.run_scan()
    assert again.datasets_read == 1 and again.datasets_reread == 1
    (row,) = rows_of(db)
    assert [e["expno"] for e in row["experiments"]] == [1, 2]
    # still within a day of the folder's last change: read at every scan
    clock.t += 3600
    assert db.run_scan().datasets_reread == 1
    # a day later: read once more (that read is final), then never again
    clock.t += 2 * DAY
    assert db.run_scan().datasets_reread == 1
    assert db.run_scan().datasets_read == 0
    assert db.run_scan().datasets_read == 0
    assert len(rows_of(db)) == 1


def test_old_dataset_is_read_again_only_when_its_folder_changes(db, root, clock):
    ds = titled(root, "p.1", "ABC-001", age_h=100)
    configure(db, root)
    db.run_scan()
    assert db.run_scan().datasets_read == 0
    (ds / "2").mkdir()                  # an experiment added days later
    (ds / "2" / "acqus").write_text(acqus_text(), encoding="utf-8")
    _set_age(ds, clock, 0)
    result = db.run_scan()
    assert result.datasets_reread == 1
    assert [e["expno"] for e in rows_of(db)[0]["experiments"]] == [1, 2]


def test_failed_re_read_keeps_the_old_records(db, root, clock, fs):
    ds = titled(root, "p.1", "ABC-001", age_h=1)
    configure(db, root)
    db.run_scan()
    fs.fail_on = {"p.1"}
    result = db.run_scan()
    assert result.read_errors == 1 and result.datasets_reread == 0
    assert [r["dataset"] for r in rows_of(db)] == ["p.1"]


def test_schema_1_index_is_upgraded_and_its_datasets_stay_final(tmp_path, root, clock, fs):
    path = tmp_path / "old.sqlite"
    titled(root, "p.1", "ABC-001", age_h=1)
    with NmrIndexDb(path, fs=fs, clock=clock) as d:
        configure(d, root)
        d.run_scan()
        # make it look like a schema-1 file: no read time recorded
        d.conn.execute("UPDATE datasets SET read_at = NULL")
        d.conn.execute("UPDATE schema_version SET version = 1")
    with NmrIndexDb(path, fs=fs, clock=clock) as d:
        assert d.conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 2
        assert d.run_scan().datasets_read == 0
        assert len(rows_of(d)) == 1


def test_read_error_is_not_recorded_and_retried(db, root, fs):
    titled(root, "good.1", "ABC-001")
    titled(root, "bad.1", "ABC-002")
    fs.fail_on = {"bad.1"}
    configure(db, root)
    result = db.run_scan()
    assert result.read_errors == 1 and result.datasets_recorded == 1
    assert [r["code"] for r in rows_of(db)] == ["ABC-001"]
    state = db.scan_json([str(root)])
    assert "could not be read" in state["folders"][0]["error"]
    fs.fail_on = set()
    fixed = db.run_scan()
    assert fixed.datasets_read == 1 and fixed.read_errors == 0
    assert {r["code"] for r in rows_of(db)} == {"ABC-001", "ABC-002"}
    assert db.scan_json([str(root)])["folders"][0]["error"] is None


def test_unreachable_folder_is_reported_and_others_are_scanned(db, root, tmp_path):
    titled(root, "a.1", "ABC-001")
    missing = tmp_path / "gone"
    configure(db, missing, root)
    result = db.run_scan()
    assert result.folders_unreachable == 1 and result.error is None
    folders = db.scan_json([str(missing), str(root)])["folders"]
    assert folders[0]["reachable"] is False and folders[0]["datasets"] == 0
    assert "cannot be read" in folders[0]["error"]
    assert folders[1]["reachable"] is True and folders[1]["datasets"] == 1
    assert folders[1]["checked_at"] is not None
    # listed again next time (nothing was recorded for it); it comes back
    missing.mkdir()
    titled(missing, "b.1", "ABC-009")
    db.run_scan()
    assert {r["code"] for r in rows_of(db)} == {"ABC-001", "ABC-009"}
    assert db.scan_json([str(missing)])["folders"][0]["error"] is None


def test_files_in_the_folder_are_not_datasets(db, root):
    (root / "notes.txt").write_text("ABC-001")
    configure(db, root)
    assert db.run_scan().datasets_read == 0


def test_newest_dataset_is_read_first(db, root, fs):
    titled(root, "old.1", "ABC-001", age_h=500)
    titled(root, "new.1", "ABC-002", age_h=10)
    titled(root, "mid.1", "ABC-003", age_h=100)
    configure(db, root)
    db.run_scan(workers=1)
    acqus = [Path(p).parts[-3] for p in fs.reads if p.endswith("acqus")]
    assert acqus == ["new.1", "mid.1", "old.1"]


def test_commits_in_chunks_and_resume_after_kill(tmp_path, root, fs, clock):
    for i in range(10):
        titled(root, f"d.{i:02d}", f"ABC-{i + 1:03d}", age_h=30 + i)   # old: final once read
    path = tmp_path / "idx.sqlite"
    db = NmrIndexDb(path, fs=fs, clock=clock)
    configure(db, root)
    fs.kill_after_reads = 6 * 2         # 2 reads per dataset: 6 datasets, then killed
    with pytest.raises(Killed):
        db.run_scan(workers=1, commit_every=4)
    db.close()
    check = NmrIndexDb(path, clock=clock)
    assert len(rows_of(check)) == 4     # one chunk of 4 was committed, the next lost
    assert check.is_running()           # killed: the claim still looks alive ...
    assert check.run_scan().claimed is False
    check.close()
    clock.t += protocol.NMR_SCAN_STALE_S + 1   # ... until its heartbeat is stale
    fs2 = CountingFs()
    resumed = NmrIndexDb(path, fs=fs2, clock=clock)
    result = resumed.run_scan()
    assert result.claimed and result.datasets_read == 6
    assert len(rows_of(resumed)) == 10
    state = resumed.scan_json([str(root)])
    assert state["state"] == "idle" and state["finished_at"] is not None
    resumed.close()


def test_stale_claim_is_reported_as_stopped_unexpectedly(db, clock):
    assert db.claim()
    clock.t += protocol.NMR_SCAN_STALE_S + 1
    state = db.scan_json([])
    assert state["state"] == "idle" and "stopped unexpectedly" in state["error"]


def test_fresh_claim_refused_and_stale_taken_over(db, clock):
    token = db.claim()
    assert token and db.claim() is None
    clock.t += protocol.NMR_SCAN_STALE_S - 1
    assert db.claim() is None
    clock.t += 2
    assert db.claim()
    db._release(token, None, finished=True)  # the old owner no longer owns it
    assert db._scan_row()["state"] == "running"


def test_two_connections_cannot_both_claim(tmp_path, clock):
    a = NmrIndexDb(tmp_path / "i.sqlite", clock=clock)
    b = NmrIndexDb(tmp_path / "i.sqlite", clock=clock)
    assert a.claim() and b.claim() is None
    a.close()
    b.close()


def test_lost_claim_stops_the_scan(db, root):
    titled(root, "a.1", "ABC-001")
    configure(db, root)

    class StealingFs(CountingFs):
        def scan_dir(inner, path):
            other = sqlite3.connect(str(db.path), isolation_level=None)
            other.execute("UPDATE scan SET token = 'other'")
            other.close()
            return super().scan_dir(path)

    db.fs = StealingFs()
    result = db.run_scan()
    assert result.error == "Another scan took over."
    assert rows_of(db) == []


def test_run_scan_never_writes_in_the_nmr_folder(db, root):
    titled(root, "a.1", "ABC-001")
    before = sorted(str(p) for p in root.rglob("*"))
    configure(db, root)
    db.run_scan()
    assert sorted(str(p) for p in root.rglob("*")) == before


# --------------------------------------------------------------------------- rows

def test_acronym_change_needs_no_rescan(db, root, fs):
    titled(root, "a.1", "ABC-001")
    titled(root, "b.1", "XYZ-1676 something")
    configure(db, root)
    db.run_scan()
    reads = len(fs.reads)
    assert [r["code"] for r in rows_of(db)] == ["ABC-001"]
    db.set_settings({"acronym": "XYZ"})
    assert [r["code"] for r in rows_of(db)] == ["XYZ-1676"]
    assert db.run_scan().datasets_read == 0 and len(fs.reads) == reads
    db.set_settings({"acronym": None})
    assert rows_of(db) == []


def test_folder_removed_is_hidden_but_records_kept(db, root, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    titled(root, "a.1", "ABC-001")
    titled(other, "b.1", "ABC-002")
    configure(db, root, other)
    db.run_scan()
    assert len(rows_of(db)) == 2
    db.set_settings({"folders": [str(root)]})
    assert [r["code"] for r in rows_of(db)] == ["ABC-001"]
    db.set_settings({"folders": [str(root), str(other).upper()]})   # same folder, other case
    assert len(rows_of(db)) == 2


def test_folders_are_deduplicated_case_insensitively(db):
    db.set_settings({"folders": ["N:\\Data\\nmr", "n:/data/NMR\\", "C:\\x"]})
    assert db.settings()["folders"] == ["N:\\Data\\nmr", "C:\\x"]


def test_row_content_usera_and_multiple_codes(db, root):
    make_dataset(root, "p.1", {
        1: {"titles": {1: "Nummer ABC-017-FC2-A1-8", 2: "ABC-018 reprocessed"},
            "date": 1729608257},
        2: {"titles": {}, "usera": ("", "see ABC-019", "", "", ""), "2d": True,
            "date": 1729600000}})
    configure(db, root)
    db.run_scan()
    rows = rows_of(db)
    assert [r["code"] for r in rows] == ["ABC-017", "ABC-018", "ABC-019"]
    r = rows[0]
    assert r["folder"] == str(root) and r["dataset"] == "p.1"
    assert r["path"] == os.path.join(str(root), "p.1")
    assert r["title"] == "Nummer ABC-017-FC2-A1-8" and rows[1]["title"] == "ABC-018 reprocessed"
    assert rows[2]["title"] == "see ABC-019"
    assert r["acquired"] == datetime.fromtimestamp(1729600000).isoformat(timespec="seconds")
    e1, e2 = r["experiments"]
    assert (e1["expno"], e1["dimensions"], e1["nucleus"], e1["pulse_program"],
            e1["experiment"], e1["solvent"]) == (1, 1, "1H", "zg30", "_Proton_16", "CDCl3")
    assert e1["title"] == "Nummer ABC-017-FC2-A1-8" and e2["dimensions"] == 2
    assert e2["title"] is None and e1["acquired"] is not None


def test_titles_are_decoded_latin1_and_multiline(db, root):
    text = "Kuerzel XYZ\r\nNummer 1676\r\nABC-005 K\xfc".encode("latin-1")
    make_dataset(root, "g.1", {1: {"titles": {1: text}}})
    configure(db, root)
    db.run_scan()
    (row,) = rows_of(db)
    assert row["code"] == "ABC-005" and "\r" not in row["title"] and "Kü" in row["title"]
    # the row shows the line that holds the code, not the whole IconNMR form
    assert row["title"] == "ABC-005 Kü"


def test_ordering_by_code_number_then_acquired_then_dataset(db, root):
    for name, code, date in [("z.1", "ABC-010", 100), ("a.1", "ABC-002", 500),
                             ("b.1", "ABC-002", 200), ("c.1", "ABC-002", 200)]:
        make_dataset(root, name, {1: {"titles": {1: code}, "date": date}})
    make_dataset(root, "n.1", {1: {"titles": {1: "ABC-002"}, "date": 0}})   # no date: last
    configure(db, root)
    db.run_scan()
    assert [(r["code"], r["dataset"]) for r in rows_of(db)] == [
        ("ABC-002", "b.1"), ("ABC-002", "c.1"), ("ABC-002", "a.1"), ("ABC-002", "n.1"),
        ("ABC-010", "z.1")]


def test_row_cap_warning_and_title_cap(db, root, monkeypatch):
    for i in range(5):
        titled(root, f"d.{i}", f"ABC-{i + 1:03d}")
    titled(root, "long.1", "ABC-100 " + "x" * (protocol.MAX_NMR_TITLE + 100))
    configure(db, root)
    db.run_scan()
    monkeypatch.setattr(nmr_index, "MAX_NMR_ROWS", 3)
    rows, warnings = db.build_rows([str(root)], "ABC")
    assert len(rows) == 3 and "first 3 of 6" in warnings[0]
    monkeypatch.setattr(nmr_index, "MAX_NMR_ROWS", 100)
    rows, warnings = db.build_rows([str(root)], "ABC")
    assert warnings == [] and max(len(r["title"]) for r in rows) == protocol.MAX_NMR_TITLE


# --------------------------------------------------------------------------- starting the process

def test_start_scan_process_flags_and_pipes(tmp_path):
    calls = []
    nmr_index.start_scan_process(tmp_path, popen=lambda cmd, **kw: calls.append((cmd, kw)),
                                 executable="py.exe")
    cmd, kw = calls[0]
    assert cmd == ["py.exe", "-m", "compound_registry.nmr_index", "scan", "--home", str(tmp_path)]
    assert kw["stdin"] == kw["stdout"] == kw["stderr"] == subprocess.DEVNULL
    if os.name == "nt":
        assert kw["creationflags"] & nmr_index._CREATE_BREAKAWAY_FROM_JOB
        assert kw["creationflags"] & nmr_index._CREATE_NO_WINDOW
    assert Path(kw["env"]["PYTHONPATH"].split(os.pathsep)[0]).is_dir()


@pytest.mark.skipif(os.name != "nt", reason="job objects are Windows only")
def test_start_scan_process_without_breakaway_when_refused(tmp_path):
    calls = []

    def popen(cmd, **kw):
        calls.append(kw["creationflags"])
        if kw["creationflags"] & nmr_index._CREATE_BREAKAWAY_FROM_JOB:
            raise PermissionError(5, "denied")

    nmr_index.start_scan_process(tmp_path, popen=popen, executable="py.exe")
    assert len(calls) == 2 and not calls[1] & nmr_index._CREATE_BREAKAWAY_FROM_JOB
    assert calls[1] & nmr_index._CREATE_NO_WINDOW


def test_main_scans_and_logs(tmp_path, root):
    titled(root, "a.1", "ABC-001")
    home = tmp_path / "home"
    home.mkdir()
    with NmrIndexDb.for_home(home) as d:
        configure(d, root)
    try:
        assert nmr_index.main(["scan", "--home", str(home)]) == 0
        log = (home / "logs" / nmr_index.SCAN_LOG_FILENAME).read_text(encoding="utf-8")
        assert "1 recorded" in log and "ABC-001" not in log and "a.1" not in log
        with NmrIndexDb.for_home(home) as d:
            assert len(rows_of(d)) == 1
            assert d.claim()
        assert nmr_index.main(["scan", "--home", str(home)]) == 2     # fresh claim held
    finally:
        for h in list(nmr_index._log.handlers):
            nmr_index._log.removeHandler(h)
            h.close()


# --------------------------------------------------------------------------- service

@pytest.fixture
def svc_home(tmp_path):
    home = tmp_path / "reg"
    RegistryService.open(home).close()
    return home


class Starter:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, home):
        self.calls.append(Path(home))
        if self.fail:
            raise OSError("no python")


def make_service(home, starter) -> RegistryService:
    return RegistryService(load_config(home), nmr_scan_starter=starter)


def register(svc, smiles, ref, code):
    return svc.register(molfile=molfile(smiles), experiment_ref=ref, product_index=1,
                        experiment_code=code)


def test_service_scan_gate_and_started_now(svc_home, root):
    starter = Starter()
    with make_service(svc_home, starter) as svc:
        doc = svc.nmr_index(scan=True)
        assert starter.calls == [] and doc["scan"]["started_now"] is False
        assert doc["settings"] == {"acronym": None, "suggested_acronym": None, "folders": []}
        svc.set_nmr_settings({"acronym": "ABC"})
        svc.nmr_index(scan=True)
        assert starter.calls == []                     # still no folder
        doc = svc.set_nmr_settings({"folders": [str(root)]})
        assert doc["settings"]["acronym"] == "ABC" and doc["settings"]["folders"] == [str(root)]
        assert starter.calls == []                     # setting never scans
        doc = svc.nmr_index(scan=False)
        assert starter.calls == [] and doc["scan"]["state"] == "idle"
        doc = svc.nmr_index(scan=True)
        assert starter.calls == [svc_home] and doc["scan"]["started_now"] is True
        assert doc["scan"]["state"] == "running"
        doc = svc.nmr_index(scan=True)                 # a scan was just requested
        assert len(starter.calls) == 1 and doc["scan"]["started_now"] is False
        assert doc["scan"]["state"] == "running"


def test_service_scan_that_cannot_start_is_a_warning(svc_home, root):
    with make_service(svc_home, Starter(fail=True)) as svc:
        svc.set_nmr_settings({"acronym": "ABC", "folders": [str(root)]})
        doc = svc.nmr_index(scan=True)
        assert doc["scan"]["started_now"] is False and doc["scan"]["state"] == "idle"
        assert any("could not be started" in w for w in doc["warnings"])


def test_service_settings_keep_unsent_keys_and_validate(svc_home, root):
    with make_service(svc_home, Starter()) as svc:
        svc.set_nmr_settings({"acronym": "ABC", "folders": [str(root)]})
        doc = svc.set_nmr_settings({"acronym": None})
        assert doc["settings"]["acronym"] is None and doc["settings"]["folders"] == [str(root)]
        with pytest.raises(RegistryError):
            svc.set_nmr_settings({})


def test_service_rows_link_active_batches_case_insensitively(svc_home, root):
    with make_service(svc_home, Starter()) as svc:
        a = register(svc, "CCO", "r1", "abc-017")
        b = register(svc, "CCN", "r2", "ABC-017")
        c = register(svc, "CCC", "r3", "ABC-017")
        register(svc, "CCCC", "r4", "ABC-002")
        ida, idb, idc = (x["batch"]["full_id"] if "batch" in x else x["full_id"]
                         for x in (a, b, c))
        svc.set_name(svc.repo.iter_batches().__next__().core_stereo_id, "ethanol")
        svc.retire(idc, "mistake")
        titled(root, "chem.048", "Nummer ABC-017-FC2-A1-8")
        svc.set_nmr_settings({"acronym": "ABC", "folders": [str(root)]})
        with svc._nmr_db() as d:
            d.run_scan()
        doc = svc.nmr_index()
        assert doc["settings"]["suggested_acronym"] == "ABC"
        (row,) = doc["rows"]
        assert [x["full_id"] for x in row["batches"]] == sorted([ida, idb])
        named = {x["full_id"]: x for x in row["batches"]}
        assert named[ida]["name"] == "ethanol" and named[idb]["name"] is None
        assert set(named[ida]) == {"full_id", "core_stereo_id", "name"}


def test_suggested_acronym_is_the_most_frequent_prefix(svc_home):
    with make_service(svc_home, Starter()) as svc:
        for i, (smi, code) in enumerate([("CCO", "uvw-1"), ("CCN", "RST-2"), ("CCC", "RST-3"),
                                         ("CCCC", "no code"), ("CCCCC", "rst-4-5")]):
            register(svc, smi, f"r{i}", code)
        assert svc.nmr_index()["settings"]["suggested_acronym"] == "RST"


# --------------------------------------------------------------------------- host

def _call(home, op, params, starter):
    body = json.dumps({"id": 1, "v": 1, "op": op, "params": params}).encode()
    out = io.BytesIO()
    code = serve(io.BytesIO(struct.pack("=I", len(body)) + body), out,
                 HomeChoice(home, "host-config"),
                 open_service=lambda h: RegistryService(load_config(h), nmr_scan_starter=starter))
    assert code == 0
    data = out.getvalue()
    (n,) = struct.unpack_from("=I", data)
    return json.loads(data[4:4 + n])


def test_host_round_trip_with_injected_starter(svc_home, root, caplog):
    starter = Starter()
    titled(root, "chem.048", "Nummer ABC-017-FC2-A1-8")
    with caplog.at_level("INFO"):
        doc = _call(svc_home, "set_nmr_settings",
                    {"acronym": "abc", "folders": [str(root)]}, starter)
        assert doc["ok"] and doc["result"]["settings"]["acronym"] == "ABC"
        doc = _call(svc_home, "nmr_index", {"scan": True}, starter)
    assert doc["ok"] and doc["result"]["scan"]["started_now"] is True
    assert starter.calls == [svc_home]
    assert set(doc["result"]) == {"settings", "scan", "rows", "warnings"}
    assert str(root) not in caplog.text and "ABC-017" not in caplog.text
    bad = _call(svc_home, "set_nmr_settings", {"folders": ["relative"]}, starter)
    assert not bad["ok"] and bad["error"]["code"] == "bad_request"


# --------------------------------------------------------------------------- CLI

@pytest.fixture
def cli_home(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPOUND_REGISTRY_HOME", str(tmp_path / "env-home"))
    monkeypatch.setattr(cli, "_is_interactive", lambda: False)
    home = tmp_path / "clihome"
    assert cli.main(["--home", str(home), "init"]) == 0
    return home


def run_cli(home, capsys, *args):
    code = cli.main(["--home", str(home), *args])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_cli_set_scan_list(cli_home, root, capsys):
    real_now = time.time()       # the CLI uses the real clock
    titled(root, "chem.048", "Nummer ABC-017-FC2-A1-8", now=real_now)
    titled(root, "chem.020", "Nummer ABC010-FC-2-8", now=real_now)
    code, _, err = run_cli(cli_home, capsys, "nmr", "scan")
    assert code == 1 and "invalid_argument" in err          # nothing set yet
    code, out, _ = run_cli(cli_home, capsys, "nmr", "set", "--acronym", "abc",
                           "--folder", str(root))
    assert code == 0 and "Acronym: ABC" in out and str(root) in out
    code, out, err = run_cli(cli_home, capsys, "nmr", "scan")
    assert code == 0 and "2 dataset(s) recorded" in out and "to read" in err
    code, out, _ = run_cli(cli_home, capsys, "nmr", "scan")
    assert code == 0 and "0 folder(s) opened" in out
    code, out, _ = run_cli(cli_home, capsys, "nmr", "list")
    assert code == 0 and "ABC-017" in out and "chem.048" in out and "chem.020" not in out
    code, out, _ = run_cli(cli_home, capsys, "--json", "nmr", "list", "--code", "abc-017")
    assert [r["dataset"] for r in json.loads(out)["rows"]] == ["chem.048"]
    code, out, _ = run_cli(cli_home, capsys, "--json", "nmr", "list", "--code", "ABC-999")
    assert json.loads(out)["rows"] == []


def test_cli_set_clear_and_errors(cli_home, root, capsys):
    run_cli(cli_home, capsys, "nmr", "set", "--acronym", "ABC", "--folder", str(root))
    code, out, _ = run_cli(cli_home, capsys, "nmr", "set", "--clear-acronym", "--clear-folders")
    assert code == 0 and "(not set)" in out and "(none)" in out
    code, _, err = run_cli(cli_home, capsys, "nmr", "set")
    assert code == 1 and "invalid_argument" in err
    code, _, err = run_cli(cli_home, capsys, "nmr", "set", "--folder", "relative")
    assert code == 1 and "absolute" in err


def test_cli_scan_reports_an_unreachable_folder(cli_home, root, tmp_path, capsys):
    titled(root, "a.1", "ABC-001")
    run_cli(cli_home, capsys, "nmr", "set", "--acronym", "ABC",
            "--folder", str(tmp_path / "gone"), "--folder", str(root))
    code, out, err = run_cli(cli_home, capsys, "nmr", "scan")
    assert code == 0 and "1 unreachable" in out and "Traceback" not in err
    code, out, _ = run_cli(cli_home, capsys, "nmr", "list")
    assert "NOT reachable" in out and "ABC-001" in out


def test_a_folder_that_never_answers_is_reported_unreachable(db, root, tmp_path, monkeypatch):
    import threading

    monkeypatch.setattr(nmr_index, "_HEARTBEAT_EVERY_S", 0.05)
    titled(root, "a.1", "ABC-001")
    hang = tmp_path / "hang"
    release = threading.Event()

    class HangFs(CountingFs):
        def scan_dir(self, path):
            if path == str(hang):
                release.wait(5)
            return super().scan_dir(path)

    db.fs = HangFs()
    configure(db, hang, root)
    result = db.run_scan(list_timeout=0.2)
    release.set()
    assert result.folders_unreachable == 1 and result.error is None
    folders = db.scan_json([str(hang), str(root)])["folders"]
    assert "no answer" in folders[0]["error"] and folders[1]["datasets"] == 1


@pytest.mark.parametrize("system, path, accepted", [
    ("nt", r"N:\data\nmr", True),
    ("nt", r"\\server\share\nmr", True),
    ("nt", "/Volumes/NMR", False),          # on Windows a path from "/" depends on the drive
    ("posix", "/Volumes/NMR", True),        # a Mac
    ("posix", r"N:\data\nmr", True),
    ("posix", "relative/nmr", False),
])
def test_which_nmr_folders_count_as_absolute(monkeypatch, system, path, accepted):
    from compound_registry import protocol

    monkeypatch.setattr(protocol.os, "name", system)
    assert protocol._absolute_folder(path) is accepted
