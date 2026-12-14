"""Supporting information: the desktop programs that finish the SI files.

* ChemDraw turns a scheme (.cdxml) into an EPS file (``si_chemdraw_render.ps1``;
  ChemDraw cannot save PDF through automation), then MiKTeX / TeX Live's
  ``epstopdf`` makes the vector PDF that ``si.tex`` includes. The .eps is
  deleted again. Only schemes whose .pdf is missing or older than the .cdxml
  are handed over (the caller decides; see ``si_export``).
* Word opens the .docx whose scheme paragraphs hold only a placeholder and puts
  a ChemDraw object made from the .cdxml in each (``si_word_embed.ps1``): a
  double-click in Word then opens the drawing in ChemDraw.

Both are driven like ``chemdraw.py`` drives the naming: Windows PowerShell runs
the script (text handed over with ``-EncodedCommand``), the input is one line
of base64 JSON on stdin, the answer is a ``result:`` line of base64 JSON. Each
program is started hidden as a NEW process and quit again; windows and
documents the user has open belong to other processes and are never touched.
If a script has to be stopped (time-out) the cleanup scripts stop only the
hidden process it started (never one that was running before, and only one
Windows started for automation).

Nothing here raises for a problem with the programs: every function returns
what it did and what it could not do, in plain words.

Switched off (as if not installed) by the environment variables
``COMPOUND_REGISTRY_NO_CHEMDRAW`` (ChemDraw, also for Word's drawings) and
``COMPOUND_REGISTRY_NO_WORD``; the tests set both.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import chemdraw
from .protocol import EXPORT_SI_TIMEOUT_S

__all__ = ["NO_WORD_ENV", "RenderResult", "EmbedResult", "chemdraw_available",
           "word_available", "epstopdf_available", "needs_render", "render_pdfs",
           "embed_schemes", "CHEMDRAW_TIMEOUT_S", "EPSTOPDF_BUDGET_S", "WORD_TIMEOUT_S"]

NO_WORD_ENV = "COMPOUND_REGISTRY_NO_WORD"
WORD_PROG_ID = "Word.Application"

#: Time limits (seconds) of the three steps. Their sum, plus the few seconds
#: needed to stop a hung program, stays below protocol.EXPORT_SI_TIMEOUT_S.
CHEMDRAW_TIMEOUT_S = 200.0
EPSTOPDF_BUDGET_S = 100.0
WORD_TIMEOUT_S = 240.0
_EPSTOPDF_EACH_S = 60.0
assert CHEMDRAW_TIMEOUT_S + EPSTOPDF_BUDGET_S + WORD_TIMEOUT_S + 30 < EXPORT_SI_TIMEOUT_S

_RENDER_SCRIPT = Path(__file__).with_name("si_chemdraw_render.ps1")
_EMBED_SCRIPT = Path(__file__).with_name("si_word_embed.ps1")
_WORD_CLEANUP = Path(__file__).with_name("si_word_cleanup.ps1")

#: ``(arguments, stdin text, time-out)`` -> ``(stdout text, timed out)``.
Runner = Callable[[list[str], str, float], tuple[str, bool]]
#: ``(eps path, pdf path, time-out)`` -> ``(ok, message)``.
PdfMaker = Callable[[Path, Path, float], tuple[bool, str]]


@dataclass
class RenderResult:
    """What :func:`render_pdfs` did."""

    #: Whether ChemDraw (and epstopdf) could be used at all.
    available: bool = False
    #: The .pdf files made.
    rendered: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class EmbedResult:
    """What :func:`embed_schemes` did."""

    #: Whether Word (and ChemDraw) could be used at all.
    available: bool = False
    #: Drawings embedded.
    embedded: int = 0
    #: True when Word saved ``out_path``.
    saved: bool = False
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- availability

def chemdraw_available() -> bool:
    """ChemDraw's automation interface is installed (and not switched off)."""
    return chemdraw.find_prog_id() is not None and chemdraw._powershell() is not None \
        and _RENDER_SCRIPT.is_file()


def _word_prog_id() -> str | None:
    if sys.platform != "win32" or os.environ.get(NO_WORD_ENV):
        return None
    try:
        import winreg
    except ImportError:  # pragma: no cover - not Windows
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, WORD_PROG_ID + "\\CLSID"):
            return WORD_PROG_ID
    except OSError:
        return None


def word_available() -> bool:
    """Word's automation interface is installed (and not switched off)."""
    return _word_prog_id() is not None and chemdraw._powershell() is not None \
        and _EMBED_SCRIPT.is_file()


def epstopdf_available() -> bool:
    """``epstopdf`` (MiKTeX, TeX Live) is on the PATH."""
    return shutil.which("epstopdf") is not None


def needs_render(cdxml: Path, pdf: Path) -> bool:
    """True when ``pdf`` is missing or older than ``cdxml``."""
    try:
        return not pdf.is_file() or pdf.stat().st_mtime < cdxml.stat().st_mtime
    except OSError:
        return True


# --------------------------------------------------------------------------- running scripts

def _stop_word(before: list[int]) -> None:
    shell = chemdraw._powershell()
    if shell is None or not _WORD_CLEANUP.is_file():
        return
    try:
        subprocess.run(
            chemdraw.script_args(shell, _WORD_CLEANUP,
                                 Before=",".join(str(pid) for pid in before) or "none"),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def _payload(job: dict) -> str:
    return base64.b64encode(json.dumps(job).encode("utf-8")).decode("ascii") + "\n"


def _run_script(script: Path, prog_id: str, job: dict, timeout: float, runner: Runner | None,
                cleanup: Callable[[list[int]], None], label: str) -> tuple[dict | None, str | None]:
    """Run ``script`` with ``job``; ``(result object, problem in words)``."""
    shell = chemdraw._powershell()
    if shell is None:
        return None, f"{label} cannot be used: Windows PowerShell was not found."
    try:
        args = chemdraw.script_args(shell, script, ProgId=prog_id)
        output, timed_out = (runner or chemdraw._run)(args, _payload(job), timeout)
    except (OSError, ValueError) as exc:
        return None, f"{label} could not be started: {exc}."
    before, result = chemdraw.parse_output(output)
    if timed_out:
        if before is not None:
            cleanup(before)
        return None, f"{label} did not finish within {timeout:.0f} seconds."
    if result is None:
        return None, (f"{label} gave no answer: Windows PowerShell, which talks to {label}, "
                      "did not run (it may be blocked on this PC).")
    if result.get("ok") is not True:
        detail = str(result.get("message") or "no details").strip()
        return None, f"{label} failed ({result.get('stage') or 'unknown step'}): {detail}"
    return result, None


# --------------------------------------------------------------------------- ChemDraw -> PDF

def _epstopdf(eps: Path, pdf: Path, timeout: float) -> tuple[bool, str]:
    exe = shutil.which("epstopdf")
    if exe is None:
        return False, "epstopdf was not found."
    try:
        done = subprocess.run(
            [exe, str(eps), f"--outfile={pdf}"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=timeout, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return False, f"epstopdf did not finish within {timeout:.0f} seconds."
    except OSError as exc:
        return False, f"epstopdf could not be started: {exc}."
    if done.returncode != 0 or not pdf.is_file():
        tail = (done.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
        return False, f"epstopdf failed (exit code {done.returncode}) {' '.join(tail)}".strip()
    return True, ""


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def render_pdfs(pairs: Sequence[tuple[Path, Path]], *, runner: Runner | None = None,
                pdf_maker: PdfMaker | None = None, prog_id: str | None = None,
                timeout: float = CHEMDRAW_TIMEOUT_S) -> RenderResult:
    """Make ``pdf`` from ``cdxml`` for each ``(cdxml, pdf)`` pair with ONE
    hidden ChemDraw (``.cdxml`` -> ``.eps`` next to it) and ``epstopdf``; the
    .eps is deleted. Every pair is rendered: the caller picks the stale ones
    (:func:`needs_render`). Never raises."""
    result = RenderResult()
    if not pairs:
        result.available = chemdraw_available() and epstopdf_available()
        return result
    prog_id = prog_id or chemdraw.find_prog_id()
    if prog_id is None or chemdraw._powershell() is None or not _RENDER_SCRIPT.is_file():
        result.warnings.append("ChemDraw was not found on this PC: the scheme PDFs were not made.")
        return result
    make_pdf = pdf_maker or _epstopdf
    if pdf_maker is None and not epstopdf_available():
        result.warnings.append("epstopdf (MiKTeX or TeX Live) was not found on this PC: the "
                               "scheme PDFs were not made.")
        return result
    result.available = True
    epss = {str(cdxml): cdxml.with_suffix(".eps") for cdxml, _pdf in pairs}
    job = {"items": [{"cdxml": str(cdxml), "eps": str(epss[str(cdxml)])}
                     for cdxml, _pdf in pairs]}
    answer, problem = _run_script(
        _RENDER_SCRIPT, prog_id, job, timeout, runner, chemdraw._stop_leftovers, "ChemDraw")
    if answer is None:
        result.warnings.append(f"{problem} The scheme PDFs were not made.")
        for eps in epss.values():
            _remove(eps)
        return result
    outcome = {str(r.get("cdxml")): r for r in answer.get("results", []) if isinstance(r, dict)}
    spent = 0.0
    for cdxml, pdf in pairs:
        eps = epss[str(cdxml)]
        entry = outcome.get(str(cdxml))
        if entry is None or entry.get("ok") is not True or not eps.is_file():
            message = (entry or {}).get("message") or "no answer"
            result.warnings.append(f"ChemDraw could not draw {cdxml.name}: {message}")
            _remove(eps)
            continue
        if spent >= EPSTOPDF_BUDGET_S:
            result.warnings.append(f"The PDF of {cdxml.name} was not made: out of time.")
            _remove(eps)
            continue
        started = time.monotonic()
        ok, message = make_pdf(eps, pdf, min(_EPSTOPDF_EACH_S, EPSTOPDF_BUDGET_S - spent))
        spent += time.monotonic() - started
        _remove(eps)
        if ok:
            result.rendered.append(pdf)
        else:
            result.warnings.append(f"The PDF of {cdxml.name} was not made: {message}")
    return result


# --------------------------------------------------------------------------- Word

def embed_schemes(docx_path: Path, placeholders: Sequence[tuple[str, Path]], out_path: Path, *,
                  runner: Runner | None = None, prog_id: str | None = None,
                  cleanup: Callable[[list[int]], None] | None = None,
                  timeout: float = WORD_TIMEOUT_S,
                  fallback: Callable[[str], str] | None = None) -> EmbedResult:
    """Open ``docx_path`` in a hidden Word, replace each paragraph whose text
    is a placeholder by the ChemDraw object of its .cdxml (scaled down to the
    text width when wider) and save the result as ``out_path``.
    ``placeholders`` are ``(placeholder text, cdxml path)``; ``fallback``
    gives the text of a paragraph whose drawing could not be embedded.
    Never raises."""
    result = EmbedResult()
    if not placeholders:
        result.available = word_available() and chemdraw_available()
        return result
    prog_id = prog_id or _word_prog_id()
    if prog_id is None or chemdraw._powershell() is None or not _EMBED_SCRIPT.is_file():
        result.warnings.append("Word was not found on this PC: the schemes are not embedded.")
        return result
    if chemdraw.find_prog_id() is None:
        result.warnings.append("ChemDraw was not found on this PC: the schemes are not embedded.")
        return result
    result.available = True
    job = {"docx": str(docx_path), "out": str(out_path), "maxWidthPoints": 0,
           "items": [{"text": text, "cdxml": str(path),
                      "fallback": fallback(text) if fallback else path.name}
                     for text, path in placeholders]}
    answer, problem = _run_script(
        _EMBED_SCRIPT, prog_id, job, timeout, runner, cleanup or _stop_word, "Word")
    if answer is None:
        result.warnings.append(str(problem))
        return result
    embedded = answer.get("embedded")
    result.embedded = embedded if isinstance(embedded, int) and not isinstance(embedded, bool) else 0
    result.saved = True
    for item in answer.get("failed") or []:
        if isinstance(item, dict):
            result.warnings.append(f"Word could not embed {item.get('text')}: "
                                   f"{item.get('message') or 'no details'}")
    for text in answer.get("missing") or []:
        result.warnings.append(f"The paragraph {text} was not found in the document.")
    if answer.get("quit") is False:
        result.warnings.append("Word was already running and was left open; only the document "
                               "was closed.")
    return result
