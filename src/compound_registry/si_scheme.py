"""Supporting information: the ChemDraw scheme files of the SI folder.

Every SI entry with a reaction gets ``schemes/<CORE_STEREO>.cdxml``: ONE
reaction step drawn by :func:`compound_registry.cdxml.render_route`. The
scheme step the builder gives has no runs (``Step.runs`` is empty); the
drawing does not read runs, only the step's reactants, reagent lines and
product.

The user may edit these files in ChemDraw (it is the point of the exercise: the
Word document embeds them, the LaTeX PDFs are made from them), so a new export
must not overwrite an edited file. ``schemes/manifest.json`` records the
SHA-256 of every file this module wrote::

    {"version": 1, "files": {"<CORE_STEREO>.cdxml": "<sha256 hex>", ...}}

Rule for each wanted file (protocol.py, "Supporting information"):

* the file is missing (never written, or deleted by the user): written;
* the file exists and its SHA-256 equals its record: it is ours and unedited,
  so it is rewritten from the registry (left untouched when the text is the
  same, so its time stamp, which decides whether the PDF is stale, stays);
* the file exists and differs from its record, or has no record: KEPT;
* the file cannot be written (open in ChemDraw, folder read-only): kept as it
  is, with a warning.

The manifest is rewritten atomically (temporary file, then replace). Nothing
here raises for I/O problems: they go to ``SchemeSync.warnings``.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .route_model import Participant, Route
from .si_model import Entry

__all__ = ["MANIFEST_NAME", "SchemeSync", "scheme_cdxml", "sync_schemes", "sha256_of"]

MANIFEST_NAME = "manifest.json"
_MANIFEST_VERSION = 1


@dataclass
class SchemeSync:
    """What :func:`sync_schemes` did."""

    #: CORE_STEREO -> path of its .cdxml (every file that exists after the call).
    paths: dict[str, Path] = field(default_factory=dict)
    #: Files made from the registry: new, regenerated or already identical.
    written: list[str] = field(default_factory=list)
    #: Files the user edited (or that were not written by us), left as they are.
    kept: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def scheme_cdxml(entry: Entry) -> str | None:
    """The CDXML text of an entry's scheme, None when it has none."""
    from .cdxml import render_route

    step = entry.scheme
    if step is None:
        return None
    target: Participant = step.product
    return render_route(Route(target=target, steps=(step,)))


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_hash(path: Path) -> str | None:
    try:
        return sha256_of(path.read_bytes())
    except OSError:
        return None


def _read_manifest(path: Path, warnings: list[str]) -> dict[str, str]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        warnings.append(f"{MANIFEST_NAME} could not be read ({exc}); the scheme files that "
                        "exist are kept as they are.")
        return {}
    try:
        data = json.loads(raw)
        files = data["files"]
        if not isinstance(files, dict):
            raise ValueError("files is not an object")
    except (ValueError, KeyError, TypeError):
        warnings.append(f"{MANIFEST_NAME} is damaged; the scheme files that exist are kept "
                        "as they are.")
        return {}
    return {str(k): str(v) for k, v in files.items() if isinstance(v, str)}


def _write_atomic(path: Path, data: bytes) -> None:
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    except BaseException:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def sync_schemes(folder: Path, cdxmls: dict[str, str]) -> SchemeSync:
    """Write ``cdxmls`` (CORE_STEREO -> CDXML text) as
    ``<folder>/<CORE_STEREO>.cdxml`` following the manifest rule above.
    ``folder`` is the ``schemes`` folder (made if missing). Never raises."""
    sync = SchemeSync()
    folder = Path(folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        sync.warnings.append(f"The schemes folder {folder} could not be made: {exc}.")
        return sync
    manifest_path = folder / MANIFEST_NAME
    records = _read_manifest(manifest_path, sync.warnings)
    changed = False
    for cs, text in cdxmls.items():
        name = f"{cs}.cdxml"
        path = folder / name
        data = text.encode("utf-8")
        existing = _file_hash(path) if path.is_file() else None
        if existing is not None and existing != sha256_of(data) \
                and records.get(name) != existing:
            sync.kept.append(name)       # edited by the user, or not ours
            sync.paths[cs] = path
            continue
        if existing == sha256_of(data):
            sync.written.append(name)    # already what the registry says
            sync.paths[cs] = path
            if records.get(name) != existing:
                records[name] = existing
                changed = True
            continue
        try:
            _write_atomic(path, data)
        except OSError as exc:
            sync.warnings.append(f"{name} could not be written ({exc}).")
            if path.is_file():
                sync.kept.append(name)
                sync.paths[cs] = path
            continue
        records[name] = sha256_of(data)
        changed = True
        sync.written.append(name)
        sync.paths[cs] = path
    if changed:
        document = {"version": _MANIFEST_VERSION, "files": dict(sorted(records.items()))}
        try:
            _write_atomic(manifest_path,
                          (json.dumps(document, indent=2) + "\n").encode("utf-8"))
        except OSError as exc:
            sync.warnings.append(f"{MANIFEST_NAME} could not be written ({exc}); edited "
                                 "scheme files may be overwritten by the next export.")
    return sync
