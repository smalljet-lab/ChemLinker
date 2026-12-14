"""Supporting information: write the SI folder from a :class:`Document`.

``export(document, folder, fmt)`` does what protocol.py ("Supporting
information") describes and returns the ``SiExport`` dict:

1. ``folder`` and ``folder/schemes`` are made; one .cdxml per entry with a
   scheme is written, except the ones the user edited (``si_scheme``);
2. LaTeX: the PDFs of the schemes that are missing or older than their .cdxml
   are made by ChemDraw + epstopdf (``si_office``), then ``labels.tex`` and
   ``si.tex`` are written;
3. Word: the .docx is written with placeholder paragraphs, then the local Word
   replaces each by an embedded ChemDraw object of the .cdxml and saves it as
   ``si.docx``. If ``si.docx`` is locked (open in Word) the result is saved as
   ``si_<local time>.docx``. If Word or ChemDraw cannot be used, each scheme
   is a line "Scheme: schemes/<CORE_STEREO>.cdxml" and a warning says so.

Problems with the folder, a file, ChemDraw or Word never raise: they are
warnings. ``office`` is the module that drives the programs (``si_office``);
tests give a fake with the same five functions.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import protocol, si_docx, si_latex, si_scheme
from .si_model import Document, scheme_placeholder

__all__ = ["export", "DOCX_NAME", "TEX_NAME", "LABELS_NAME"]

DOCX_NAME = "si.docx"
TEX_NAME = "si.tex"
LABELS_NAME = "labels.tex"
SCHEMES_FOLDER = "schemes"

#: ``(path as text) -> (opened, why not)``; the service's file opener.
Opener = Callable[[str], tuple[bool, str | None]]


def _write_text(path: Path, text: str, warnings: list[str]) -> bool:
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except (OSError, ValueError) as exc:
        warnings.append(f"{path.name} could not be written ({getattr(exc, 'strerror', None) or exc}).")
        return False
    return True


def _is_locked(path: Path) -> bool:
    """True when ``path`` exists but cannot be opened for writing (Word has
    it open)."""
    if not path.exists():
        return False
    try:
        with open(path, "r+b"):
            return False
    except OSError:
        return True


def _write_bytes(path: Path, data: bytes) -> bool:
    try:
        path.write_bytes(data)
    except OSError:
        return False
    return True


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _document_warnings(document: Document) -> list[str]:
    warnings = list(document.warnings)
    for entry in document.entries:
        warnings.extend(f"{entry.label}: {text}" for text in entry.warnings)
    return warnings


def _docx_target(folder: Path, warnings: list[str], clock: Callable[[], datetime] | None) -> Path:
    target = folder / DOCX_NAME
    if not _is_locked(target):
        return target
    moment = (clock or datetime.now)()
    alternative = folder / f"si_{moment.strftime('%Y-%m-%d_%H%M%S')}.docx"
    warnings.append(f"{DOCX_NAME} is open in Word and cannot be replaced; the document was "
                    f"written as {alternative.name}.")
    return alternative


def _export_latex(document: Document, folder: Path, office: Any, sync: si_scheme.SchemeSync,
                  files: list[dict[str, str]], warnings: list[str], flags: dict[str, bool]) -> int:
    """Returns the number of PDFs made."""
    pairs = []
    for entry in document.entries:
        cdxml = sync.paths.get(entry.core_stereo_id)
        if entry.scheme is None or cdxml is None:
            continue
        pdf = cdxml.with_suffix(".pdf")
        if office.needs_render(cdxml, pdf):
            pairs.append((cdxml, pdf))
    rendered: list = []
    try:
        result = office.render_pdfs(pairs)
    except Exception as exc:  # noqa: BLE001 - a broken program never fails the export
        warnings.append(f"The scheme PDFs could not be made: {exc}")
    else:
        rendered = list(result.rendered)
        warnings.extend(result.warnings)
        flags["chemdraw"] = flags["chemdraw"] and bool(result.available)
    pdf_names: dict[str, str] = {}
    for entry in document.entries:
        cdxml = sync.paths.get(entry.core_stereo_id)
        if cdxml is None:
            continue
        pdf = cdxml.with_suffix(".pdf")
        if pdf.is_file():
            pdf_names[entry.core_stereo_id] = f"{SCHEMES_FOLDER}/{pdf.name}"
            files.append({"kind": "pdf", "path": str(pdf)})
    tex, labels = si_latex.latex_files(document, pdf_names)
    if _write_text(folder / LABELS_NAME, labels, warnings):
        files.append({"kind": "labels", "path": str(folder / LABELS_NAME)})
    if _write_text(folder / TEX_NAME, tex, warnings):
        files.append({"kind": "tex", "path": str(folder / TEX_NAME)})
    return len(rendered)


def _export_docx(document: Document, folder: Path, office: Any, sync: si_scheme.SchemeSync,
                 files: list[dict[str, str]], warnings: list[str], flags: dict[str, bool],
                 clock: Callable[[], datetime] | None) -> None:
    placeholders = [(scheme_placeholder(entry.core_stereo_id), sync.paths[entry.core_stereo_id])
                    for entry in document.entries
                    if entry.scheme is not None and entry.core_stereo_id in sync.paths]
    target = _docx_target(folder, warnings, clock)
    done = False
    if placeholders:
        if flags["word"] and flags["chemdraw"]:
            temporary = folder / f".si_embed_{os.getpid()}.docx"
            try:
                if _write_bytes(temporary, si_docx.docx_bytes(document, embed=True)):
                    result = office.embed_schemes(temporary, placeholders, target,
                                                  fallback=si_docx.scheme_fallback_text)
                    warnings.extend(result.warnings)
                    done = bool(result.saved) and target.is_file()
                    if not result.available:
                        flags["word"] = False
                else:
                    warnings.append("The Word file could not be prepared; the schemes are "
                                    "written as lines naming their .cdxml files.")
            except Exception as exc:  # noqa: BLE001 - never fail the export
                warnings.append(f"Word could not embed the schemes: {exc}")
            finally:
                _remove(temporary)
            if not done:
                warnings.append("The schemes are written as lines naming their .cdxml files.")
        else:
            warnings.append("Word or ChemDraw cannot be used on this PC: the schemes are "
                            "written as lines naming their .cdxml files (schemes folder).")
    else:
        done = False
    if not done:
        embed = False
        if not _write_bytes(target, si_docx.docx_bytes(document, embed=embed)):
            target = _docx_target_after_failure(folder, warnings, clock)
            if not _write_bytes(target, si_docx.docx_bytes(document, embed=embed)):
                warnings.append(f"{DOCX_NAME} could not be written.")
                return
    files.append({"kind": "docx", "path": str(target)})


def _docx_target_after_failure(folder: Path, warnings: list[str],
                               clock: Callable[[], datetime] | None) -> Path:
    moment = (clock or datetime.now)()
    alternative = folder / f"si_{moment.strftime('%Y-%m-%d_%H%M%S')}.docx"
    warnings.append(f"{DOCX_NAME} could not be replaced; the document was written as "
                    f"{alternative.name}.")
    return alternative


def export(document: Document, folder: Path, fmt: str, *, office: Any = None,
           open_folder: bool = False, opener: Opener | None = None,
           clock: Callable[[], datetime] | None = None) -> dict[str, Any]:
    """Write ``document`` into ``folder`` as ``fmt`` (one of
    ``protocol.SI_FORMATS``). Returns the ``SiExport`` dict; never raises for
    problems with files, ChemDraw or Word. ``ValueError`` for a wrong
    ``fmt``."""
    if fmt not in protocol.SI_FORMATS:
        raise ValueError(f"Unknown SI format {fmt!r}; use one of {', '.join(protocol.SI_FORMATS)}.")
    if office is None:
        from . import si_office as office
    folder = Path(folder)
    warnings = _document_warnings(document)
    files: list[dict[str, str]] = []
    counts = {"written": 0, "kept": 0, "rendered": 0}
    entries = len(document.entries)
    incomplete = sum(1 for entry in document.entries if entry.missing)
    flags = {"chemdraw": False, "word": False}
    try:
        flags["chemdraw"] = bool(office.chemdraw_available())
        flags["word"] = bool(office.word_available())
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"ChemDraw and Word could not be looked for: {exc}")
    schemes_folder = folder / SCHEMES_FOLDER

    def result(opened: bool = False) -> dict[str, Any]:
        return {"folder": str(folder), "files": files, "entries": entries,
                "incomplete": incomplete, "schemes": counts,
                "office": {"chemdraw": flags["chemdraw"], "word": flags["word"]},
                "opened": opened, "warnings": warnings}

    try:
        schemes_folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        warnings.append(f"The folder {schemes_folder} could not be made "
                        f"({getattr(exc, 'strerror', None) or exc}); nothing was written.")
        return result()

    cdxmls: dict[str, str] = {}
    for entry in document.entries:
        try:
            text = si_scheme.scheme_cdxml(entry)
        except Exception as exc:  # noqa: BLE001 - one bad drawing never stops the export
            warnings.append(f"The scheme of {entry.label} could not be drawn: {exc}")
            continue
        if text is not None:
            cdxmls[entry.core_stereo_id] = text
    sync = si_scheme.sync_schemes(schemes_folder, cdxmls)
    warnings.extend(sync.warnings)
    counts["written"] = len(sync.written)
    counts["kept"] = len(sync.kept)
    for entry in document.entries:
        path = sync.paths.get(entry.core_stereo_id)
        if path is not None:
            files.append({"kind": "scheme", "path": str(path)})

    if fmt in ("latex", "both"):
        counts["rendered"] = _export_latex(document, folder, office, sync, files, warnings, flags)
    if fmt in ("docx", "both"):
        _export_docx(document, folder, office, sync, files, warnings, flags, clock)

    order = {kind: i for i, kind in enumerate(protocol.SI_FILE_KINDS)}
    files.sort(key=lambda f: order.get(f["kind"], 99))

    opened = False
    if open_folder:
        if opener is None:
            warnings.append("The folder was not opened: nothing to open it with.")
        else:
            try:
                opened, why = opener(str(folder))
            except Exception as exc:  # noqa: BLE001 - not opening is never an error
                opened, why = False, str(exc)
            if why:
                warnings.append(why)
    return result(bool(opened))
