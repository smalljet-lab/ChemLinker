"""Index of Bruker NMR datasets: which dataset belongs to which ELN experiment.

The contract (layout read, code rule, read-once rule, scan, settings, the
``NmrIndex`` document) is in ``protocol.py``, section "Raw NMR data (Bruker)".
This module implements it:

* :func:`parse_acqus`, :func:`decode_text`, :func:`find_codes` - reading one
  dataset and the code rule;
* :class:`NmrIndexDb` - the SQLite index file ``<home>/nmr_index.sqlite`` (WAL):
  settings, recorded datasets with every raw text and parameter (so changing
  the acronym needs no new reading), the scan state and per-folder progress;
* :meth:`NmrIndexDb.run_scan` - the scanner: lists each folder (cheap), reads
  only the dataset folders it has not recorded (a small thread pool, the work
  is network latency), commits every few datasets, one scan at a time through
  an atomic claim with stale takeover;
* :func:`start_scan_process` - starts the scan as a detached process of its own
  from the native host, outside the browser's job object;
* ``python -m compound_registry.nmr_index scan --home <home>`` - the entry
  point of that process (log: ``<home>/logs/nmr_scan.log``).

Nothing is ever written in the NMR folders, and neither ``fid``/``ser`` nor
any processed data is read. Filesystem access (:class:`Fs`) and the clock are
injectable, so tests use fake trees and a fake time.
"""

from __future__ import annotations

import argparse
import json
import logging
import ntpath
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from . import protocol
from .protocol import (
    MAX_NMR_ROWS, MAX_NMR_TITLE, NMR_CODE_DIGITS, NMR_COMMIT_EVERY, NMR_EMPTY_GRACE_H,
    NMR_INDEX_FILENAME, NMR_SCAN_STALE_S,
)

__all__ = ["Fs", "RealFs", "NmrIndexDb", "ScanResult", "parse_acqus", "decode_text", "find_codes",
           "folder_key", "start_scan_process", "main", "SCHEMA_VERSION", "SCAN_LOG_FILENAME"]

SCHEMA_VERSION = 2
SCAN_LOG_FILENAME = "nmr_scan.log"
#: Datasets are read by this many threads at once (the time is network latency).
DEFAULT_WORKERS = 8
#: A folder that does not answer a listing within this time is not reachable (seconds).
LIST_TIMEOUT_S = 300.0
#: A scan that was requested by the host but has not claimed the index yet
#: counts as running for this long (seconds).
REQUEST_GRACE_S = 30.0
#: The heartbeat is written at most this often while datasets are read (seconds).
_HEARTBEAT_EVERY_S = 5.0
#: At most this much of a title or acqus file is read (characters / bytes).
_MAX_TITLE_BYTES = 20_000
_MAX_ACQUS_BYTES = 2_000_000
#: The acqus parameters kept.
_ACQUS_KEYS = ("USERA1", "USERA2", "USERA3", "USERA4", "USERA5", "NUC1", "PULPROG", "EXP",
               "SOLVENT", "DATE")

# Windows process creation flags (spelled out: the subprocess module has them only on Windows).
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000
_CREATE_NO_WINDOW = 0x08000000

_log = logging.getLogger("compound_registry.nmr_index")


# --------------------------------------------------------------------------- reading texts

def decode_text(data: bytes) -> str:
    """UTF-8, falling back to latin-1 (never fails)."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _clean_title(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def parse_acqus(text: str) -> dict[str, str | None]:
    """The needed parameters of a JCAMP-DX ``acqus`` text: ``{KEY: value}`` for
    the keys of :data:`_ACQUS_KEYS` that are present; text values lose their
    ``<...>`` and an empty value is None. Arrays and other parameters are
    skipped."""
    found: dict[str, str | None] = {}
    for line in text.splitlines():
        if not line.startswith("##$"):
            continue
        key, sep, value = line[3:].partition("=")
        key = key.strip().upper()
        if not sep or key not in _ACQUS_KEYS or key in found:
            continue
        value = value.strip()
        if value.startswith("<") and value.endswith(">"):
            value = value[1:-1].strip()
        found[key] = value or None
    return found


def _code_pattern(acronym: str) -> re.Pattern[str]:
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(acronym) + r"-([0-9]+)", re.IGNORECASE)


def find_codes(text: str, acronym: str) -> list[str]:
    """The ELN codes in ``text`` (protocol.py, "Code rule"): the acronym, a
    hyphen and digits, not after a letter or digit, case ignored; written
    upper case with the number padded to :data:`NMR_CODE_DIGITS` digits
    ("abc-17" -> "ABC-017"); each distinct code once, in the order found."""
    if not acronym or not text:
        return []
    codes: list[str] = []
    for match in _code_pattern(acronym).finditer(text):
        code = f"{acronym.upper()}-{int(match.group(1)):0{NMR_CODE_DIGITS}d}"
        if code not in codes:
            codes.append(code)
    return codes


def _code_number(code: str) -> int:
    return int(code.rsplit("-", 1)[1])


def folder_key(path: str) -> str:
    """The case-insensitive, normalised form of a folder path (the key of its records)."""
    return ntpath.normpath(path.replace("/", "\\")).lower()


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    try:
        return datetime.fromtimestamp(epoch).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def _digits(name: str) -> bool:
    return name.isascii() and name.isdigit()


# --------------------------------------------------------------------------- filesystem

@dataclass(frozen=True)
class DirEntry:
    name: str
    is_dir: bool
    mtime: float | None


class Fs:
    """The read-only filesystem calls the scanner makes (replaced in tests)."""

    def scan_dir(self, path: str) -> list[DirEntry]:
        """The entries of a folder with directory flag and modified time
        (``OSError`` when it cannot be listed)."""
        raise NotImplementedError

    def listdir(self, path: str) -> list[str]:
        raise NotImplementedError

    def read_bytes(self, path: str, limit: int) -> bytes:
        """At most ``limit`` bytes of a file (``FileNotFoundError`` when absent)."""
        raise NotImplementedError


class RealFs(Fs):
    def scan_dir(self, path: str) -> list[DirEntry]:
        out: list[DirEntry] = []
        with os.scandir(path) as it:
            for entry in it:
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    is_dir = False
                try:
                    mtime: float | None = entry.stat().st_mtime if is_dir else None
                except OSError:
                    mtime = None
                out.append(DirEntry(entry.name, is_dir, mtime))
        return out

    def listdir(self, path: str) -> list[str]:
        return os.listdir(path)

    def read_bytes(self, path: str, limit: int) -> bytes:
        with open(path, "rb") as handle:
            return handle.read(limit)


# --------------------------------------------------------------------------- reading a dataset

@dataclass
class ExperimentData:
    expno: int
    dimensions: int
    params: dict[str, str | None]
    titles: list[tuple[int, str]]       # (procno, text), non-empty only


def read_dataset(fs: Fs, path: str) -> list[ExperimentData]:
    """Read one dataset folder: its experiments that have ``acqus``. ``OSError``
    (other than a missing file) when something could not be read - the dataset
    is then not recorded."""
    experiments: list[ExperimentData] = []
    names = sorted((n for n in fs.listdir(path) if _digits(n)), key=int)
    for name in names:
        exp_dir = os.path.join(path, name)
        try:
            files = fs.listdir(exp_dir)
        except (FileNotFoundError, NotADirectoryError):
            continue
        if "acqus" not in files:
            continue
        try:
            params = parse_acqus(decode_text(fs.read_bytes(os.path.join(exp_dir, "acqus"),
                                                           _MAX_ACQUS_BYTES)))
        except FileNotFoundError:
            continue
        titles: list[tuple[int, str]] = []
        if "pdata" in files:
            pdata = os.path.join(exp_dir, "pdata")
            try:
                procs = sorted((n for n in fs.listdir(pdata) if _digits(n)), key=int)
            except (FileNotFoundError, NotADirectoryError):
                procs = []
            for proc in procs:
                try:
                    raw = fs.read_bytes(os.path.join(pdata, proc, "title"), _MAX_TITLE_BYTES)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                text = _clean_title(decode_text(raw))
                if text:
                    titles.append((int(proc), text))
        experiments.append(ExperimentData(int(name), 2 if "acqu2s" in files else 1, params,
                                          titles))
    return experiments


# --------------------------------------------------------------------------- the index file

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY,
    folder_key TEXT NOT NULL,
    name TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    read_at REAL,                -- epoch of the read, NULL (schema 1) = final
    UNIQUE (folder_key, name)
);
CREATE TABLE IF NOT EXISTS experiments (
    dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    expno INTEGER NOT NULL,
    dimensions INTEGER NOT NULL,
    nucleus TEXT, pulprog TEXT, exp TEXT, solvent TEXT,
    date_epoch INTEGER,
    usera TEXT NOT NULL,
    PRIMARY KEY (dataset_id, expno)
);
CREATE TABLE IF NOT EXISTS titles (
    dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    expno INTEGER NOT NULL,
    procno INTEGER NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (dataset_id, expno, procno)
);
CREATE TABLE IF NOT EXISTS scan (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL DEFAULT 'idle',
    token TEXT, pid INTEGER,
    heartbeat REAL, started_at REAL, finished_at REAL,
    requested_at REAL, error TEXT
);
CREATE TABLE IF NOT EXISTS scan_folders (
    folder_key TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    reachable INTEGER,
    pending INTEGER,
    checked_at REAL,
    error TEXT
);
"""


class ClaimLost(Exception):
    """Another scan took over this scan's claim."""


@dataclass
class ScanResult:
    claimed: bool = True
    datasets_read: int = 0          # dataset folders opened (including retried ones)
    datasets_recorded: int = 0
    datasets_reread: int = 0        # recorded young datasets read again (counted in recorded too)
    read_errors: int = 0
    retried: int = 0                # young empty folders left for the next scan
    folders_unreachable: int = 0
    error: str | None = None
    seconds: float = 0.0
    folders: list[dict[str, Any]] = field(default_factory=list)


class NmrIndexDb:
    """The index file. ``fs`` and ``clock`` (epoch seconds) are injectable."""

    def __init__(self, path: Path | str, *, fs: Fs | None = None,
                 clock: Callable[[], float] = time.time):
        self.path = Path(path)
        self.fs = fs if fs is not None else RealFs()
        self.clock = clock
        self.conn = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    @classmethod
    def for_home(cls, home: Path | str, **kwargs: Any) -> "NmrIndexDb":
        return cls(Path(home) / NMR_INDEX_FILENAME, **kwargs)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "NmrIndexDb":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _migrate(self) -> None:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _SCHEMA.split(";"):
                if statement.strip():
                    self.conn.execute(statement)
            row = self.conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
            if row["v"] is None:
                self.conn.execute("INSERT INTO schema_version VALUES (?)", (SCHEMA_VERSION,))
            elif row["v"] < 2:
                # schema 1 had no read time: its datasets count as final (never re-read)
                columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(datasets)")}
                if "read_at" not in columns:
                    self.conn.execute("ALTER TABLE datasets ADD COLUMN read_at REAL")
                self.conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))
            self.conn.execute("INSERT OR IGNORE INTO scan (id) VALUES (1)")
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ settings
    def settings(self) -> dict[str, Any]:
        meta = {r["key"]: r["value"] for r in self.conn.execute("SELECT key, value FROM meta")}
        folders = json.loads(meta["folders"]) if meta.get("folders") else []
        return {"acronym": meta.get("acronym") or None, "folders": folders}

    def set_settings(self, changes: dict[str, Any]) -> None:
        """Apply ``{"acronym"?, "folders"?}`` (already validated by the protocol)."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if "acronym" in changes:
                self._put("acronym", changes["acronym"])
            if "folders" in changes:
                seen: set[str] = set()
                kept: list[str] = []
                for path in changes["folders"]:
                    key = folder_key(path)
                    if key not in seen:
                        seen.add(key)
                        kept.append(path)
                self._put("folders", json.dumps(kept))
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def _put(self, key: str, value: str | None) -> None:
        if value is None:
            self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        else:
            self.conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) "
                              "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    # ------------------------------------------------------------------ scan state
    def _scan_row(self) -> sqlite3.Row:
        return self.conn.execute("SELECT * FROM scan WHERE id = 1").fetchone()

    def _live(self, row: sqlite3.Row, now: float) -> bool:
        return (row["state"] == "running" and row["heartbeat"] is not None
                and row["heartbeat"] >= now - NMR_SCAN_STALE_S)

    def is_running(self) -> bool:
        """A scan holds a live claim, or the host asked for one a moment ago."""
        row = self._scan_row()
        now = self.clock()
        requested = row["requested_at"] is not None and now - row["requested_at"] < REQUEST_GRACE_S
        return self._live(row, now) or requested

    def mark_requested(self) -> None:
        self.conn.execute("UPDATE scan SET requested_at = ? WHERE id = 1", (self.clock(),))

    def clear_requested(self) -> None:
        self.conn.execute("UPDATE scan SET requested_at = NULL WHERE id = 1")

    def claim(self) -> str | None:
        """Atomically take the scan; the token, or None when a live scan holds it."""
        token = uuid.uuid4().hex
        now = self.clock()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._scan_row()
            if self._live(row, now):
                self.conn.execute("ROLLBACK")
                return None
            self.conn.execute(
                "UPDATE scan SET state='running', token=?, pid=?, heartbeat=?, started_at=?, "
                "requested_at=NULL, error=NULL WHERE id = 1", (token, os.getpid(), now, now))
            self.conn.execute("COMMIT")
            return token
        except BaseException:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def _heartbeat(self, token: str) -> None:
        cur = self.conn.execute("UPDATE scan SET heartbeat = ? WHERE id = 1 AND token = ? "
                                "AND state = 'running'", (self.clock(), token))
        if cur.rowcount == 0:
            raise ClaimLost()

    def _release(self, token: str, error: str | None, finished: bool) -> None:
        now = self.clock()
        if finished:
            self.conn.execute("UPDATE scan SET state='idle', finished_at=?, error=?, heartbeat=? "
                              "WHERE id = 1 AND token = ?", (now, error, now, token))
        else:
            self.conn.execute("UPDATE scan SET state='idle', error=?, heartbeat=? "
                              "WHERE id = 1 AND token = ?", (error, now, token))
        self.conn.execute("UPDATE scan_folders SET pending = NULL")

    def scan_json(self, folders: list[str]) -> dict[str, Any]:
        """The ``NmrScan`` document (``started_now`` False; the caller sets it)."""
        row = self._scan_row()
        now = self.clock()
        live = self._live(row, now)
        requested = row["requested_at"] is not None and now - row["requested_at"] < REQUEST_GRACE_S
        running = live or requested
        error = row["error"]
        if row["state"] == "running" and not live and error is None:
            error = "The last scan stopped unexpectedly; the next scan continues."
        counts = {r["folder_key"]: r["n"] for r in self.conn.execute(
            "SELECT folder_key, COUNT(*) AS n FROM datasets GROUP BY folder_key")}
        stored = {r["folder_key"]: r for r in self.conn.execute("SELECT * FROM scan_folders")}
        out = []
        for path in folders:
            key = folder_key(path)
            s = stored.get(key)
            out.append({
                "path": path,
                "reachable": None if s is None or s["reachable"] is None else bool(s["reachable"]),
                "datasets": counts.get(key, 0),
                "pending": s["pending"] if (s is not None and running) else None,
                "checked_at": _iso(s["checked_at"]) if s is not None else None,
                "error": s["error"] if s is not None else None,
            })
        return {"state": "running" if running else "idle", "started_now": False,
                "started_at": _iso(row["started_at"]), "finished_at": _iso(row["finished_at"]),
                "folders": out, "error": error}

    # ------------------------------------------------------------------ scanning
    def run_scan(self, *, workers: int = DEFAULT_WORKERS, commit_every: int = NMR_COMMIT_EVERY,
                 list_timeout: float = LIST_TIMEOUT_S,
                 progress: Callable[[str], None] | None = None) -> ScanResult:
        """Scan the folders of the settings (see the module docstring). Returns
        a :class:`ScanResult`; ``claimed`` is False when another scan is
        running. Never raises for filesystem problems."""
        started = time.perf_counter()
        say = progress or (lambda _m: None)
        result = ScanResult()
        folders = self.settings()["folders"]
        token = self.claim()
        if token is None:
            result.claimed = False
            return result
        try:
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                for path in folders:
                    self._scan_folder(token, path, pool, commit_every, result, say, list_timeout)
            self._release(token, None, finished=True)
        except ClaimLost:
            result.error = "Another scan took over."
        except Exception as exc:  # noqa: BLE001 - recorded; a killed process records nothing
            result.error = f"{type(exc).__name__}: {exc}"
            _log.exception("scan stopped")
            try:
                self._release(token, result.error, finished=False)
            except sqlite3.Error:
                pass
        result.seconds = time.perf_counter() - started
        return result

    def _list_folder(self, token: str, path: str, timeout: float) -> list[DirEntry]:
        """List a folder in a daemon thread so that a network path that never
        answers cannot hang the scan: the heartbeat is kept while waiting and
        after ``timeout`` seconds the folder counts as not reachable."""
        box: dict[str, Any] = {}

        def work() -> None:
            try:
                box["entries"] = self.fs.scan_dir(path)
            except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
                box["error"] = exc

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        waited = 0.0
        while thread.is_alive() and waited < timeout:
            thread.join(min(_HEARTBEAT_EVERY_S, timeout - waited))
            waited += _HEARTBEAT_EVERY_S
            if thread.is_alive():
                self._heartbeat(token)
        if thread.is_alive():
            raise TimeoutError(0, f"no answer after {timeout:.0f} s")
        if "error" in box:
            raise box["error"]
        return box["entries"]

    def _set_folder(self, key: str, path: str, **values: Any) -> None:
        self.conn.execute("INSERT OR IGNORE INTO scan_folders (folder_key, path) VALUES (?, ?)",
                          (key, path))
        names = ", ".join(f"{k} = ?" for k in values)
        self.conn.execute(f"UPDATE scan_folders SET path = ?, {names} WHERE folder_key = ?",
                          (path, *values.values(), key))

    def _scan_folder(self, token: str, path: str, pool: ThreadPoolExecutor, commit_every: int,
                     result: ScanResult, say: Callable[[str], None],
                     list_timeout: float = LIST_TIMEOUT_S) -> None:
        key = folder_key(path)
        t0 = time.perf_counter()
        try:
            entries = self._list_folder(token, path, list_timeout)
        except OSError as exc:
            reason = exc.strerror or type(exc).__name__
            self._set_folder(key, path, reachable=0, pending=None,
                             error=f"The folder cannot be read: {reason}.")
            self._heartbeat(token)
            result.folders_unreachable += 1
            result.folders.append({"path": path, "reachable": False})
            say(f"{path}: not reachable ({reason})")
            return
        recorded = {r["name"]: r["read_at"] for r in self.conn.execute(
            "SELECT name, read_at FROM datasets WHERE folder_key = ?", (key,))}
        grace = NMR_EMPTY_GRACE_H * 3600
        # not recorded, or read while still young (before its folder's last change + grace):
        # a measurement may still have added experiments since
        new = [e for e in entries if e.is_dir and (
            e.name not in recorded
            or (recorded[e.name] is not None and e.mtime is not None
                and recorded[e.name] < e.mtime + grace))]
        # newest first; folders whose time is unknown (None) come first
        new.sort(key=lambda e: (e.mtime is not None, -(e.mtime or 0.0), e.name))
        self._set_folder(key, path, reachable=1, pending=len(new), error=None)
        self._heartbeat(token)
        say(f"{path}: {len(recorded)} recorded, {len(new)} to read")
        errors = 0
        done = 0
        last_beat = self.clock()
        for start in range(0, len(new), max(1, commit_every)):
            chunk = new[start:start + max(1, commit_every)]
            futures = {pool.submit(read_dataset, self.fs, os.path.join(path, e.name)): e
                       for e in chunk}
            reads: list[tuple[DirEntry, list[ExperimentData]]] = []
            for fut in as_completed(futures):
                entry = futures[fut]
                result.datasets_read += 1
                try:
                    reads.append((entry, fut.result()))
                except OSError as exc:
                    errors += 1
                    result.read_errors += 1
                    _log.warning("dataset not read (%s): %s", type(exc).__name__,
                                 exc.strerror or "")
                if self.clock() - last_beat >= _HEARTBEAT_EVERY_S:
                    self._heartbeat(token)
                    last_beat = self.clock()
            now = self.clock()
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                for entry, experiments in reads:
                    again = entry.name in recorded
                    if not experiments and (again or entry.mtime is None
                                            or now - entry.mtime < grace):
                        result.retried += 1     # a re-read that found nothing keeps the old records
                        continue
                    if again:
                        self.conn.execute("DELETE FROM datasets WHERE folder_key = ? AND name = ?",
                                          (key, entry.name))
                        result.datasets_reread += 1
                    self._record(key, entry.name, experiments, now)
                    result.datasets_recorded += 1
                done += len(chunk)
                self._set_folder(key, path, pending=len(new) - done)
                self._heartbeat(token)
                self.conn.execute("COMMIT")
            except BaseException:
                try:
                    self.conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            last_beat = self.clock()
            say(f"{path}: {done}/{len(new)} read")
        self._set_folder(key, path, pending=None, checked_at=self.clock() if not errors else None,
                         error=(f"{errors} dataset folder(s) could not be read; "
                                "they are tried again at the next scan.") if errors else None)
        result.folders.append({"path": path, "reachable": True, "new": len(new),
                               "errors": errors, "seconds": time.perf_counter() - t0})

    def _record(self, key: str, name: str, experiments: list[ExperimentData], now: float) -> None:
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO datasets (folder_key, name, recorded_at, read_at) "
            "VALUES (?, ?, ?, ?)", (key, name, _iso(now) or "", now))
        if cur.rowcount == 0:       # recorded meanwhile by another process
            return
        ds = cur.lastrowid
        for e in experiments:
            p = e.params
            date = p.get("DATE")
            try:
                epoch = int(float(date)) if date else None
            except ValueError:
                epoch = None
            if epoch is not None and epoch <= 0:
                epoch = None
            usera = json.dumps([p.get(f"USERA{i}") or "" for i in range(1, 6)])
            self.conn.execute(
                "INSERT INTO experiments (dataset_id, expno, dimensions, nucleus, pulprog, exp, "
                "solvent, date_epoch, usera) VALUES (?,?,?,?,?,?,?,?,?)",
                (ds, e.expno, e.dimensions, p.get("NUC1"), p.get("PULPROG"), p.get("EXP"),
                 p.get("SOLVENT"), epoch, usera))
            for procno, text in e.titles:
                self.conn.execute("INSERT INTO titles (dataset_id, expno, procno, text) "
                                  "VALUES (?,?,?,?)", (ds, e.expno, procno, text))

    # ------------------------------------------------------------------ rows
    def build_rows(self, folders: list[str], acronym: str | None) -> tuple[list[dict[str, Any]],
                                                                          list[str]]:
        """``(rows, warnings)``: one row per (dataset, code) for the datasets of
        ``folders`` (batches are added by the service). Empty without acronym."""
        warnings: list[str] = []
        if not acronym or not folders:
            return [], warnings
        wanted = {folder_key(f): f for f in folders}
        marks = ",".join("?" for _ in wanted)
        datasets = {r["id"]: r for r in self.conn.execute(
            f"SELECT id, folder_key, name FROM datasets WHERE folder_key IN ({marks})",
            list(wanted))}
        if not datasets:
            return [], warnings
        exps: dict[int, list[sqlite3.Row]] = {}
        for r in self.conn.execute("SELECT * FROM experiments ORDER BY dataset_id, expno"):
            if r["dataset_id"] in datasets:
                exps.setdefault(r["dataset_id"], []).append(r)
        titles: dict[tuple[int, int], list[str]] = {}
        for r in self.conn.execute("SELECT * FROM titles ORDER BY dataset_id, expno, procno"):
            if r["dataset_id"] in datasets:
                titles.setdefault((r["dataset_id"], r["expno"]), []).append(r["text"])
        rows: list[dict[str, Any]] = []
        for ds_id, ds in datasets.items():
            experiments = exps.get(ds_id, [])
            found: dict[str, str] = {}
            for e in experiments:
                texts = titles.get((ds_id, e["expno"]), []) + [t for t in json.loads(e["usera"])
                                                               if t]
                # the line that holds the code (an IconNMR title is a form of many lines)
                for text in texts:
                    for line in text.splitlines():
                        for code in find_codes(line, acronym):
                            found.setdefault(code, line.strip())
            if not found:
                continue
            dates = [e["date_epoch"] for e in experiments if e["date_epoch"] is not None]
            acquired = _iso(min(dates)) if dates else None
            folder = wanted[ds["folder_key"]]
            exp_json = []
            for e in experiments:
                own = titles.get((ds_id, e["expno"]), [])
                exp_json.append({
                    "expno": e["expno"], "nucleus": e["nucleus"], "dimensions": e["dimensions"],
                    "pulse_program": e["pulprog"], "experiment": e["exp"],
                    "solvent": e["solvent"], "acquired": _iso(e["date_epoch"]),
                    "title": own[0][:MAX_NMR_TITLE] if own else None})
            for code, text in found.items():
                rows.append({"code": code, "folder": folder, "dataset": ds["name"],
                             "path": os.path.join(folder, ds["name"]), "acquired": acquired,
                             "title": text[:MAX_NMR_TITLE], "experiments": exp_json,
                             "batches": []})
        rows.sort(key=lambda r: (_code_number(r["code"]), r["acquired"] is None,
                                 r["acquired"] or "", r["dataset"], r["code"]))
        if len(rows) > MAX_NMR_ROWS:
            warnings.append(f"Only the first {MAX_NMR_ROWS} of {len(rows)} NMR datasets are shown "
                            "(sorted by experiment number); narrow the folders or the acronym.")
            rows = rows[:MAX_NMR_ROWS]
        return rows, warnings


# --------------------------------------------------------------------------- starting a scan

def start_scan_process(home: Path | str, popen: Callable[..., Any] = subprocess.Popen,
                       executable: str | None = None) -> None:
    """Start ``python -m compound_registry.nmr_index scan --home <home>`` as a
    process of its own: no window, no stdin/stdout/stderr (the host's stdout
    carries the native messages), outside the browser's job object (like
    ``service.open_outside_job``; when the job refuses breakaway the scan is
    started inside it - it then ends with the host and the next scan
    continues). Raises ``OSError`` when it cannot be started at all."""
    python = executable if executable is not None else sys.executable
    command = [python, "-m", "compound_registry.nmr_index", "scan", "--home", str(home)]
    package_parent = str(Path(__file__).resolve().parent.parent)
    env = dict(os.environ)
    env["PYTHONPATH"] = package_parent + (os.pathsep + env["PYTHONPATH"]
                                          if env.get("PYTHONPATH") else "")
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
             "stderr": subprocess.DEVNULL, "close_fds": True, "env": env}
    if os.name != "nt":
        popen(command, start_new_session=True, **quiet)
        return
    flags = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
    try:
        popen(command, creationflags=flags | _CREATE_BREAKAWAY_FROM_JOB, **quiet)
    except OSError:
        popen(command, creationflags=flags, **quiet)


# --------------------------------------------------------------------------- entry point

def _setup_logging(home: Path) -> None:
    log_dir = home / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / SCAN_LOG_FILENAME, maxBytes=500_000, backupCount=2,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    _log.addHandler(handler)
    _log.setLevel(logging.INFO)


def log_result(result: ScanResult) -> None:
    if not result.claimed:
        _log.info("scan not started: another scan is running")
        return
    _log.info("scan finished in %.1f s: %d opened, %d recorded (%d read again), %d read errors, "
              "%d young empty, %d unreachable folder(s)%s", result.seconds, result.datasets_read,
              result.datasets_recorded, result.datasets_reread, result.read_errors, result.retried,
              result.folders_unreachable, f", error: {result.error}" if result.error else "")
    for i, f in enumerate(result.folders, 1):
        _log.info("  folder %d: reachable=%s new=%s errors=%s %.1f s", i, f.get("reachable"),
                  f.get("new"), f.get("errors"), f.get("seconds", 0.0))


def main(argv: list[str] | None = None) -> int:
    """``scan --home <home>``: exit 0 done (or nothing to scan), 1 error, 2 another scan runs."""
    parser = argparse.ArgumentParser(prog="python -m compound_registry.nmr_index")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("scan", help="read the NMR datasets not recorded yet")
    s.add_argument("--home", required=True, help="the registry home folder")
    args = parser.parse_args(argv)
    home = Path(args.home)
    _setup_logging(home)
    try:
        with NmrIndexDb.for_home(home) as db:
            result = db.run_scan()
    except Exception:  # noqa: BLE001
        _log.exception("scan could not run")
        return 1
    log_result(result)
    if not result.claimed:
        return 2
    return 1 if result.error else 0


if __name__ == "__main__":
    raise SystemExit(main())
