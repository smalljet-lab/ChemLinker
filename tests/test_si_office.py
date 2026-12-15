"""Tests for compound_registry.si_office. ChemDraw, Word, PowerShell and epstopdf
are never started: the script runner and the PDF maker are replaced (the real
programs are tried by hand, see si_office's docstring and ``compound-registry
si export``)."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest

from compound_registry import chemdraw, protocol, si_office


def line(result: dict) -> str:
    return "result:" + base64.b64encode(json.dumps(result).encode("utf-8")).decode("ascii")


def job_of(stdin: str) -> dict:
    return json.loads(base64.b64decode(stdin.strip()).decode("utf-8"))


@pytest.fixture
def installed(monkeypatch):
    """ChemDraw, Word, PowerShell and epstopdf all 'installed'."""
    monkeypatch.delenv(chemdraw._DISABLE_ENV, raising=False)
    monkeypatch.delenv(si_office.NO_WORD_ENV, raising=False)
    monkeypatch.setattr(chemdraw, "find_prog_id", lambda: "ChemDraw_x64.Application")
    monkeypatch.setattr(chemdraw, "_powershell", lambda: "powershell.exe")
    monkeypatch.setattr(si_office, "_word_prog_id", lambda: "Word.Application")
    monkeypatch.setattr(si_office.shutil, "which", lambda name: "C:/tex/epstopdf.exe")


class Runner:
    """Stands in for the PowerShell run: records the job and answers."""

    def __init__(self, output=None, timed_out=False, make=None):
        self.output, self.timed_out, self.make = output, timed_out, make
        self.jobs: list[dict] = []
        self.args: list[list[str]] = []
        self.timeouts: list[float] = []

    def __call__(self, args, stdin, timeout):
        self.args.append(args)
        self.timeouts.append(timeout)
        job = job_of(stdin)
        self.jobs.append(job)
        if self.make is not None:
            self.make(job)
        return self.output(job) if callable(self.output) else self.output, self.timed_out


def make_cdxmls(folder: Path, names=("A", "B")) -> list[tuple[Path, Path]]:
    folder.mkdir(parents=True, exist_ok=True)
    pairs = []
    for name in names:
        cdxml = folder / f"{name}.cdxml"
        cdxml.write_text("<CDXML/>", encoding="utf-8")
        pairs.append((cdxml, folder / f"{name}.pdf"))
    return pairs


def drawn(job):
    """What ChemDraw does: an EPS next to each .cdxml."""
    for item in job["items"]:
        Path(item["eps"]).write_text("%!PS", encoding="utf-8")


def pdf_maker(calls=None, fail=()):
    def make(eps, pdf, timeout):
        if calls is not None:
            calls.append((eps.name, pdf.name, timeout))
        if pdf.stem in fail:
            return False, "boom"
        pdf.write_bytes(b"%PDF")
        return True, ""
    return make


# --------------------------------------------------------------------------- availability

def test_switched_off_in_the_tests():
    assert si_office.chemdraw_available() is False and si_office.word_available() is False


def test_availability_follows_the_installation(installed, monkeypatch):
    assert si_office.chemdraw_available() and si_office.word_available()
    assert si_office.epstopdf_available()
    monkeypatch.setattr(si_office, "_word_prog_id", lambda: None)
    assert si_office.word_available() is False
    monkeypatch.setattr(si_office.shutil, "which", lambda name: None)
    assert si_office.epstopdf_available() is False


def test_word_env_switch_is_read_by_the_real_lookup(monkeypatch):
    monkeypatch.setenv(si_office.NO_WORD_ENV, "1")
    assert si_office._word_prog_id() is None


def test_needs_render(tmp_path):
    cdxml, pdf = make_cdxmls(tmp_path)[0]
    assert si_office.needs_render(cdxml, pdf)                       # no pdf yet
    pdf.write_bytes(b"%PDF")
    os.utime(cdxml, (1000, 1000))
    os.utime(pdf, (2000, 2000))
    assert not si_office.needs_render(cdxml, pdf)
    os.utime(cdxml, (3000, 3000))                                    # edited later
    assert si_office.needs_render(cdxml, pdf)


def test_the_steps_fit_into_the_export_time_limit():
    total = si_office.CHEMDRAW_TIMEOUT_S + si_office.EPSTOPDF_BUDGET_S + si_office.WORD_TIMEOUT_S
    assert total + 30 < protocol.EXPORT_SI_TIMEOUT_S


def test_the_scripts_are_ascii_and_fit_a_command_line(tmp_path):
    # .gitattributes checks *.ps1 out with CRLF, but a working copy may have LF:
    # the command PowerShell receives must be the same either way
    for script in (si_office._RENDER_SCRIPT, si_office._EMBED_SCRIPT, si_office._WORD_CLEANUP):
        raw = script.read_bytes()
        raw.decode("ascii")
        lf = raw.replace(b"\r\n", b"\n")
        commands = []
        for name, data in (("lf.ps1", lf), ("crlf.ps1", lf.replace(b"\n", b"\r\n"))):
            (tmp_path / name).write_bytes(data)
            commands.append(chemdraw.script_args("powershell.exe", tmp_path / name, ProgId="X"))
        assert commands[0] == commands[1]
        assert commands[0][-2] == "-EncodedCommand"


# --------------------------------------------------------------------------- render_pdfs

def test_render_makes_pdfs_and_removes_the_eps(installed, tmp_path):
    pairs = make_cdxmls(tmp_path)
    runner = Runner(output=lambda job: "before:7,9\n" + line(
        {"ok": True, "results": [{"cdxml": i["cdxml"], "ok": True, "message": ""}
                                 for i in job["items"]]}), make=drawn)
    calls = []
    result = si_office.render_pdfs(pairs, runner=runner, pdf_maker=pdf_maker(calls))
    assert result.available and result.warnings == []
    assert result.rendered == [pdf for _c, pdf in pairs]
    assert all(pdf.is_file() for _c, pdf in pairs)
    assert list(tmp_path.glob("*.eps")) == []
    assert [c[:2] for c in calls] == [("A.eps", "A.pdf"), ("B.eps", "B.pdf")]
    job = runner.jobs[0]
    assert [Path(i["cdxml"]).name for i in job["items"]] == ["A.cdxml", "B.cdxml"]
    assert [Path(i["eps"]).name for i in job["items"]] == ["A.eps", "B.eps"]
    assert len(runner.jobs) == 1                                     # ONE ChemDraw for all
    assert runner.args[0][0] == "powershell.exe" and "-EncodedCommand" in runner.args[0]
    assert runner.timeouts == [si_office.CHEMDRAW_TIMEOUT_S]


def test_render_reports_what_chemdraw_or_epstopdf_could_not_do(installed, tmp_path):
    pairs = make_cdxmls(tmp_path, ("A", "B", "C"))

    def answer(job):
        items = job["items"]
        return line({"ok": True, "results": [
            {"cdxml": items[0]["cdxml"], "ok": True, "message": ""},
            {"cdxml": items[1]["cdxml"], "ok": False, "message": "cannot open"},
            {"cdxml": items[2]["cdxml"], "ok": True, "message": ""}]})

    def draw_some(job):                                  # nothing written for B
        for item in job["items"]:
            if "B" not in Path(item["eps"]).name:
                Path(item["eps"]).write_text("%!PS", encoding="utf-8")

    runner = Runner(output=answer, make=draw_some)
    result = si_office.render_pdfs(pairs, runner=runner, pdf_maker=pdf_maker(fail=("C",)))
    assert result.rendered == [pairs[0][1]]
    assert any("B.cdxml" in w and "cannot open" in w for w in result.warnings)
    assert any("C.cdxml" in w and "boom" in w for w in result.warnings)
    assert list(tmp_path.glob("*.eps")) == []


def test_render_without_files_does_nothing(installed):
    runner = Runner(output="")
    result = si_office.render_pdfs([], runner=runner)
    assert result.rendered == [] and runner.jobs == []


def test_render_without_chemdraw_or_epstopdf(tmp_path, monkeypatch, installed):
    pairs = make_cdxmls(tmp_path)
    runner = Runner(output="")
    monkeypatch.setattr(chemdraw, "find_prog_id", lambda: None)
    result = si_office.render_pdfs(pairs, runner=runner, pdf_maker=pdf_maker())
    assert not result.available and "ChemDraw was not found" in result.warnings[0]
    monkeypatch.setattr(chemdraw, "find_prog_id", lambda: "ChemDraw.Application")
    monkeypatch.setattr(si_office.shutil, "which", lambda name: None)
    result = si_office.render_pdfs(pairs, runner=runner)
    assert not result.available and "epstopdf" in result.warnings[0]
    assert runner.jobs == []


def test_render_timeout_stops_our_own_chemdraw(installed, tmp_path, monkeypatch):
    pairs = make_cdxmls(tmp_path)
    stopped = []
    monkeypatch.setattr(chemdraw, "_stop_leftovers", lambda before: stopped.append(before))
    runner = Runner(output="before:11,12\n", timed_out=True, make=drawn)
    result = si_office.render_pdfs(pairs, runner=runner, pdf_maker=pdf_maker(), timeout=3)
    assert stopped == [[11, 12]]
    assert result.rendered == [] and "did not finish within 3 seconds" in result.warnings[0]
    assert list(tmp_path.glob("*.eps")) == []


def test_render_failures_of_the_script(installed, tmp_path):
    pairs = make_cdxmls(tmp_path)
    result = si_office.render_pdfs(pairs, runner=Runner(output=""), pdf_maker=pdf_maker())
    assert "gave no answer" in result.warnings[0]
    bad = line({"ok": False, "stage": "start", "message": "no licence"})
    result = si_office.render_pdfs(pairs, runner=Runner(output=bad), pdf_maker=pdf_maker())
    assert "failed (start): no licence" in result.warnings[0] and result.rendered == []

    def broken(args, stdin, timeout):
        raise OSError("PowerShell is blocked")

    result = si_office.render_pdfs(pairs, runner=broken, pdf_maker=pdf_maker())
    assert "could not be started" in result.warnings[0]


# --------------------------------------------------------------------------- embed_schemes

PLACEHOLDERS = [("[[SCHEME:A]]", Path("C:/si/schemes/A.cdxml")),
                ("[[SCHEME:B]]", Path("C:/si/schemes/B.cdxml"))]


def test_embed_sends_the_job_and_reports(installed, tmp_path):
    runner = Runner(output="before:5\n" + line(
        {"ok": True, "embedded": 2, "failed": [], "missing": [], "quit": True}))
    result = si_office.embed_schemes(tmp_path / "t.docx", PLACEHOLDERS, tmp_path / "si.docx",
                                     runner=runner, fallback=lambda t: "Scheme: " + t)
    assert result.available and result.saved and result.embedded == 2 and result.warnings == []
    job = runner.jobs[0]
    assert job["docx"] == str(tmp_path / "t.docx") and job["out"] == str(tmp_path / "si.docx")
    assert job["items"][0] == {"text": "[[SCHEME:A]]", "cdxml": str(PLACEHOLDERS[0][1]),
                               "fallback": "Scheme: [[SCHEME:A]]"}
    assert runner.timeouts == [si_office.WORD_TIMEOUT_S]
    assert runner.args[0][-2] == "-EncodedCommand"


def test_embed_warnings(installed, tmp_path):
    runner = Runner(output=line({
        "ok": True, "embedded": 1, "failed": [{"text": "[[SCHEME:B]]", "message": "OLE server"}],
        "missing": ["[[SCHEME:C]]"], "quit": False}))
    result = si_office.embed_schemes(tmp_path / "t.docx", PLACEHOLDERS, tmp_path / "si.docx",
                                     runner=runner)
    assert result.saved and result.embedded == 1
    text = "\n".join(result.warnings)
    assert "[[SCHEME:B]]: OLE server" in text
    assert "[[SCHEME:C]] was not found" in text and "already running" in text


def test_embed_failure_time_out_and_unavailable(installed, tmp_path, monkeypatch):
    out = tmp_path / "si.docx"
    bad = Runner(output=line({"ok": False, "stage": "save", "message": "locked"}))
    result = si_office.embed_schemes(tmp_path / "t.docx", PLACEHOLDERS, out, runner=bad)
    assert not result.saved and "failed (save): locked" in result.warnings[0]

    stopped = []
    slow = Runner(output="before:21\n", timed_out=True)
    result = si_office.embed_schemes(tmp_path / "t.docx", PLACEHOLDERS, out, runner=slow,
                                     cleanup=stopped.append, timeout=5)
    assert stopped == [[21]] and not result.saved
    assert "did not finish within 5 seconds" in result.warnings[0]

    silent = Runner(output="")
    result = si_office.embed_schemes(tmp_path / "t.docx", PLACEHOLDERS, out, runner=silent)
    assert not result.saved and "gave no answer" in result.warnings[0]

    monkeypatch.setattr(si_office, "_word_prog_id", lambda: None)
    result = si_office.embed_schemes(tmp_path / "t.docx", PLACEHOLDERS, out, runner=silent)
    assert not result.available and "Word was not found" in result.warnings[0]
    monkeypatch.setattr(si_office, "_word_prog_id", lambda: "Word.Application")
    monkeypatch.setattr(chemdraw, "find_prog_id", lambda: None)
    result = si_office.embed_schemes(tmp_path / "t.docx", PLACEHOLDERS, out, runner=silent)
    assert not result.available and "ChemDraw was not found" in result.warnings[0]


def test_embed_without_placeholders_does_not_start_word(installed, tmp_path):
    runner = Runner(output="")
    result = si_office.embed_schemes(tmp_path / "t.docx", [], tmp_path / "si.docx", runner=runner)
    assert runner.jobs == [] and not result.saved


def test_the_word_cleanup_runs_the_script_with_the_earlier_ids(installed, monkeypatch):
    seen = {}

    def fake_run(args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs

    monkeypatch.setattr(si_office.subprocess, "run", fake_run)
    si_office._stop_word([4, 8])
    assert seen["args"][0] == "powershell.exe" and seen["kwargs"]["timeout"] == 10
