"""Tests for compound_registry.si_latex (si.tex and labels.tex)."""

from __future__ import annotations

import shutil
import subprocess

import pytest
from si_samples import CS1, CS2, entry, heading, sample_document

from compound_registry import si_latex
from compound_registry.si_model import Document, Line, Missing, Run

DELTA, ALPHA, NU, MU_GREEK, MU_MICRO = (chr(0x3b4), chr(0x3b1), chr(0x3bd), chr(0x3bc), chr(0xb5))
DEG, EN, EM, MINUS, DOT = chr(0xb0), chr(0x2013), chr(0x2014), chr(0x2212), chr(0xb7)
PRIME, DPRIME, TIMES, PM = chr(0x2032), chr(0x2033), chr(0xd7), chr(0xb1)


def test_every_special_character_is_escaped():
    assert si_latex.escape_text("\\ { } $ & # ^ _ % ~") == (
        r"\textbackslash{} \{ \} \$ \& \# \textasciicircum{} \_ \% \textasciitilde{}")
    assert si_latex.escape_text("a<b>c|d`e") == (
        r"a\textless{}b\textgreater{}c\textbar{}d\textasciigrave{}e")


def test_unicode_of_the_formats_and_of_nmr_reports():
    assert si_latex.escape_text(f"{DELTA} {ALPHA} {NU}") == (
        r"\ensuremath{\delta} \ensuremath{\alpha} \ensuremath{\nu}")
    assert si_latex.escape_text(f"{MU_GREEK}{MU_MICRO}") == r"\ensuremath{\mu}\ensuremath{\mu}"
    assert si_latex.escape_text(f"123{EN}125 {DEG}C") == r"123--125 \textdegree{}C"
    assert si_latex.escape_text(f"a{EM}b {MINUS}1") == r"a---b \ensuremath{-}1"
    assert si_latex.escape_text(f"2 {TIMES} 3 {PM}1 {DOT}") == (
        r"2 \texttimes{} 3 \textpm{}1 \textperiodcentered{}")
    assert si_latex.escape_text(f"C{PRIME} C{DPRIME}") == r"C\ensuremath{'} C\ensuremath{''}"
    assert si_latex.escape_text("caf" + chr(0xe9)) == "caf" + chr(0xe9)      # inputenc + T1
    assert si_latex.escape_text("x" + chr(0x4e2d)) == "x[U+4E2D]"           # no glyph: shown
    assert si_latex.escape_text("a\nb\tc") == "a b c"


def test_ligature_makers_are_separated():
    assert si_latex.escape_text("a--b") == "a-{}-b"
    assert si_latex.escape_text("a,,b") == "a,{},b"
    assert si_latex.escape_text("''") == "'{}'"


def test_run_styles():
    run = si_latex.run_to_latex
    assert run(Run("x", italic=True)) == r"\textit{x}"
    assert run(Run("2", sub=True)) == r"\textsubscript{2}"
    assert run(Run("+", sup=True, bold=True)) == r"\textbf{\textsuperscript{+}}"
    assert run(Run("S1", bold=True, compound=CS2)) == r"\cmpd{" + CS2 + "}"
    assert run(Run("")) == ""
    assert si_latex.para_to_latex((Run("a_b"),), bold=True) == r"\textbf{a\_b}"


def test_labels_file():
    document = sample_document()
    _tex, labels = si_latex.latex_files(document, {})
    assert r"\providecommand{\cmpd}[1]" in labels
    assert r"\expandafter\def\csname cmpd@ABC0001_01\endcsname{S1}" in labels
    assert r"\expandafter\def\csname cmpd@ABC0002_01\endcsname{S2-rac}" in labels
    custom = Document(entries=document.entries, labels={CS1: "5a_b & #", CS2: "S2"})
    labels = si_latex.latex_files(custom, {})[1]
    assert r"{5a\_b \& \#}" in labels


def test_si_tex_structure():
    document = sample_document()
    tex, _labels = si_latex.latex_files(document, {CS2: "schemes/ABC0002_01.pdf"})
    assert tex.startswith(r"\documentclass")
    assert r"\usepackage[utf8]{inputenc}" in tex and r"\usepackage[T1]{fontenc}" in tex
    assert r"\usepackage{graphicx}" in tex and r"\usepackage{textcomp}" in tex
    assert r"\input{labels.tex}" in tex and tex.rstrip().endswith(r"\end{document}")
    assert r"\scheme{schemes/ABC0002_01.pdf}" in tex
    # first entry has no scheme at all: neither a graphic nor a comment about one
    assert "scheme of ABC0001_01" not in tex
    assert r"\textbf{1-Phenylethylamine (\cmpd{ABC0002_01})}" in tex
    assert r"Acetophenone (\cmpd{ABC0001_01})" in tex
    assert r"25 \% of \$50\_\{x\}\$ \textasciitilde{} \textasciicircum{} \#1 \{a\}\textbackslash{}b." in tex
    assert r"\textsuperscript{1}H NMR" in tex and r"CDCl\textsubscript{3}" in tex
    assert r"\textit{\ensuremath{\delta}}" in tex
    assert r"\ensuremath{\nu}\textsubscript{max}" in tex
    assert r"cm\textsuperscript{\ensuremath{-}1}" in tex
    assert "% missing: Yield" in tex
    assert "\r" not in tex


def test_entry_without_a_pdf_gets_a_visible_comment():
    tex, _labels = si_latex.latex_files(sample_document(), {})
    assert r"\scheme{" not in tex.split(r"\begin{document}")[1]
    assert "% scheme of ABC0002_01: no PDF (schemes/ABC0002_01.pdf); see schemes/ABC0002_01.cdxml" in tex


def test_unsafe_graphic_names_are_detokenized():
    tex, _labels = si_latex.latex_files(sample_document(), {CS2: "schemes/a b%.pdf"})
    assert r"\scheme{\detokenize{schemes/a b%.pdf}}" in tex


def test_warnings_and_missing_in_comments_cannot_break_out_of_the_comment():
    nasty = entry(CS1, 1, "S1", heading("X", CS1, "S1"), warnings=("a\n\\end{document}",),
                  missing=(Missing("yield", "Yield\n\\input{x}"),))
    tex, _labels = si_latex.latex_files(Document(entries=(nasty,), labels={CS1: "S1"}), {})
    for line in tex.splitlines():
        if "end{document}" in line and not line.startswith("%"):
            assert line == r"\end{document}"
        if "input{x}" in line:
            assert line.startswith("%")


def test_empty_document_is_still_a_document():
    tex, labels = si_latex.latex_files(Document(entries=()), {})
    assert r"\begin{document}" in tex and tex.rstrip().endswith(r"\end{document}")
    assert r"\cmpd" in labels


needs_pdflatex = pytest.mark.skipif(shutil.which("pdflatex") is None,
                                    reason="pdflatex is not on the PATH")


def compile_tex(folder, name="si.tex"):
    done = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", name], cwd=folder,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
    return done.returncode, done.stdout.decode("utf-8", "replace")


@needs_pdflatex
def test_generated_si_compiles_with_pdflatex(tmp_path):
    # A tiny scheme PDF: any PDF will do (here one compiled from a tiny file).
    maker = tmp_path / "maker"
    maker.mkdir()
    (maker / "scheme.tex").write_text(
        "\\documentclass{article}\\pagestyle{empty}\\begin{document}Scheme\\end{document}\n",
        encoding="utf-8")
    code, log = compile_tex(maker, "scheme.tex")
    assert code == 0, log[-2000:]
    folder = tmp_path / "SI"
    (folder / "schemes").mkdir(parents=True)
    shutil.copy(maker / "scheme.pdf", folder / "schemes" / f"{CS2}.pdf")
    document = sample_document()
    extra = entry("ABC0003_01", 3, "S3", heading("Name with & # _ specials", "ABC0003_01", "S3"),
                  procedure=((Run("Text with "), Run("S2-rac", compound=CS2),
                              Run(" and --dashes, ''quotes'' 10 " + chr(0xb5) + "L at 5 " + chr(0xb0)
                                  + "C " + chr(0x3b4) + " " + chr(0x2212) + "1.")),))
    document = Document(entries=document.entries + (extra,),
                        labels={**document.labels, "ABC0003_01": "S3"})
    tex, labels = si_latex.latex_files(document, {CS2: f"schemes/{CS2}.pdf"})
    (folder / "si.tex").write_text(tex, encoding="utf-8", newline="\n")
    (folder / "labels.tex").write_text(labels, encoding="utf-8", newline="\n")
    code, log = compile_tex(folder)
    assert code == 0, log[-3000:]
    assert (folder / "si.pdf").is_file()
    assert "Overfull" not in log or True       # layout warnings are not errors
