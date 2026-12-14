"""Supporting information as LaTeX: the text of ``si.tex`` and ``labels.tex``.

``si.tex`` is a complete ``pdflatex`` document (article class; packages
inputenc/utf8, fontenc/T1, textcomp, graphicx, geometry; nothing exotic). Per
entry: a bold heading paragraph, the scheme (``schemes/<CORE_STEREO>.pdf``,
made from the editable .cdxml by the local ChemDraw; scaled down to the text
width when wider, never scaled up), the procedure paragraphs and the data
lines. When an entry has no PDF a visible LaTeX comment says so instead.

``labels.tex`` defines one macro name per compound, so that
``\\cmpd{EX0001_01}`` (underscores are fine) writes the compound's label in
bold. si.tex ``\\input``s it: change a label there (or in the registry and
export again) and every heading and procedure follows.

Every text is escaped here; no run text contains markup (si_model.py).
"""

from __future__ import annotations

import re

from .si_model import Document, Entry, Para, Run, plain

__all__ = ["latex_files", "escape_text", "run_to_latex", "para_to_latex"]

# What LaTeX needs written differently (every character that is special, plus
# the ones that would form ligatures with their neighbour in T1 encoding).
_SPECIAL = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$", "&": r"\&", "#": r"\#",
    "^": r"\textasciicircum{}", "_": r"\_", "%": r"\%", "~": r"\textasciitilde{}",
    "<": r"\textless{}", ">": r"\textgreater{}", "`": r"\textasciigrave{}",
    "|": r"\textbar{}",
}

# Typographic and chemical characters of the SI formats and of MestReNova NMR
# reports.
_UNICODE_BY_CODE = {
    0xA0: "~", 0x2009: r"\,", 0x202F: r"\,", 0x2002: " ", 0x2003: " ",
    0x2013: "--", 0x2014: "---", 0x2212: r"\ensuremath{-}", 0x2010: "-", 0x2011: "-",
    0xB7: r"\textperiodcentered{}", 0x2022: r"\textbullet{}",
    0x2032: r"\ensuremath{'}", 0x2033: r"\ensuremath{''}",
    0xB0: r"\textdegree{}", 0xD7: r"\texttimes{}", 0xB1: r"\textpm{}",
    0xF7: r"\ensuremath{\div}", 0xB5: r"\ensuremath{\mu}", 0x2018: "`", 0x2019: "'",
    0x201C: "``", 0x201D: "''", 0x2026: r"\ldots{}",
    0x2192: r"\ensuremath{\rightarrow}", 0x2264: r"\ensuremath{\leq}",
    0x2265: r"\ensuremath{\geq}", 0x2248: r"\ensuremath{\approx}",
    0x2030: r"\textperthousand{}", 0xAC: r"\ensuremath{\neg}",
    0x221E: r"\ensuremath{\infty}",
    0xB2: r"\textsuperscript{2}", 0xB3: r"\textsuperscript{3}",
    0xB9: r"\textsuperscript{1}", 0x207A: r"\textsuperscript{+}",
    0x207B: r"\textsuperscript{--}", 0xBD: r"\textonehalf{}",
}
_UNICODE = {chr(code): text for code, text in _UNICODE_BY_CODE.items()}
_GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu", "ν": "nu",
    "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma", "ς": "varsigma", "τ": "tau",
    "υ": "upsilon", "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta", "Λ": "Lambda", "Ξ": "Xi", "Π": "Pi",
    "Σ": "Sigma", "Φ": "Phi", "Ψ": "Psi", "Ω": "Omega",
}
# Greek capitals that look like Latin ones have no math command.
_GREEK_LATIN = {"ο": "o", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I",
                "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Χ": "X",
                "Υ": "Y"}
for _char, _name in _GREEK.items():
    _UNICODE[_char] = "\\ensuremath{\\" + _name + "}"
_UNICODE.update(_GREEK_LATIN)
# Characters that start a ligature when doubled (-- , ,, '' ) are separated.
_LIGATURE = "-,'"
# Latin letters (with accents) are handled by inputenc + T1.
_LATIN_LIMIT = 0x24F


def escape_text(text: str) -> str:
    """``text`` as LaTeX source (text mode): every special character escaped,
    unicode mapped to commands, line breaks and tabs turned into spaces."""
    out: list[str] = []
    previous = ""
    for ch in text:
        if ch in "\r\n\t":
            ch = " "
        piece: str
        if ch in _SPECIAL:
            piece = _SPECIAL[ch]
        elif ch in _UNICODE:
            piece = _UNICODE[ch]
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            continue
        elif ord(ch) <= _LATIN_LIMIT:
            piece = ch
        elif ch.isspace():
            piece = " "
        else:
            piece = f"[U+{ord(ch):04X}]"
        if piece and ch == previous and ch in _LIGATURE:
            piece = "{}" + piece
        out.append(piece)
        previous = ch
    return "".join(out)


def run_to_latex(run: Run, *, bold: bool = False) -> str:
    """One run: a compound label becomes ``\\cmpd{<CORE_STEREO>}``."""
    if run.compound:
        return r"\cmpd{" + run.compound + "}"
    if not run.text:
        return ""
    code = escape_text(run.text)
    if run.sup:
        code = r"\textsuperscript{" + code + "}"
    if run.sub:
        code = r"\textsubscript{" + code + "}"
    if run.italic:
        code = r"\textit{" + code + "}"
    if run.bold or bold:
        code = r"\textbf{" + code + "}"
    return code


def para_to_latex(para: Para, *, bold: bool = False) -> str:
    return "".join(run_to_latex(run, bold=bold) for run in para)


_SAFE_NAME = re.compile(r"^[A-Za-z0-9_./-]+$")


def _comment(text: str) -> str:
    return "% " + " ".join(text.split())


def _graphics(path: str) -> str:
    if _SAFE_NAME.match(path):
        return r"\scheme{" + path + "}"
    return r"\scheme{\detokenize{" + path + "}}"


def _entry(entry: Entry, pdf_names: dict[str, str]) -> list[str]:
    lines = ["", _comment(f"---- {plain(entry.heading)} [{entry.core_stereo_id}]")]
    if entry.missing:
        lines.append(_comment("missing: " + ", ".join(m.label for m in entry.missing)))
    for warning in entry.warnings:
        lines.append(_comment("warning: " + warning))
    lines.append(r"\par\bigskip\noindent\textbf{" + para_to_latex(entry.heading)
                 + r"}\par\nopagebreak")
    if entry.scheme is not None:
        name = pdf_names.get(entry.core_stereo_id)
        if name:
            lines.append(_graphics(name))
        else:
            lines.append(_comment(f"scheme of {entry.core_stereo_id}: no PDF "
                                  f"(schemes/{entry.core_stereo_id}.pdf); see "
                                  f"schemes/{entry.core_stereo_id}.cdxml"))
    for para in entry.procedure:
        lines.append("")
        lines.append(para_to_latex(para) + r"\par")
    if entry.lines:
        lines.append("")
    for line in entry.lines:
        lines.append(para_to_latex(line.para) + r"\par")
    return lines


_PREAMBLE = r"""\documentclass[11pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage{textcomp}
\usepackage{graphicx}
\usepackage[margin=2.5cm]{geometry}
\input{labels.tex}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0.5em}
% \scheme{file.pdf}: centred, scaled down to the text width when wider.
\newsavebox{\schemebox}
\newcommand{\scheme}[1]{\par\medskip\begin{center}%
  \sbox{\schemebox}{\includegraphics{#1}}%
  \ifdim\wd\schemebox>\linewidth\resizebox{\linewidth}{!}{\usebox{\schemebox}}%
  \else\usebox{\schemebox}\fi\end{center}\par}
\begin{document}
\section*{Experimental part}"""


def latex_files(document: Document, pdf_names: dict[str, str]) -> tuple[str, str]:
    """``(si.tex, labels.tex)`` for ``document``. ``pdf_names`` maps a
    CORE_STEREO to the scheme PDF relative to si.tex (``schemes/<CS>.pdf``);
    an entry that is not in it gets a comment instead of the scheme."""
    lines = [_PREAMBLE]
    for entry in document.entries:
        lines.extend(_entry(entry, pdf_names))
    lines.extend(["", r"\end{document}", ""])
    labels = [
        "% Labels of the compounds, written by the registry (labels.tex).",
        r"\providecommand{\cmpd}[1]{\textbf{\ifcsname cmpd@#1\endcsname"
        r"\csname cmpd@#1\endcsname\else\detokenize{#1}\fi}}",
    ]
    seen: set[str] = set()
    for entry in document.entries:
        cs = entry.core_stereo_id
        if cs in seen:
            continue
        seen.add(cs)
        label = document.labels.get(cs, entry.label)
        labels.append(r"\expandafter\def\csname cmpd@" + cs + r"\endcsname{"
                      + escape_text(label) + "}")
    labels.append("")
    return "\n".join(lines), "\n".join(labels)
