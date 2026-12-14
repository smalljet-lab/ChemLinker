"""Supporting information: the builder (``build_document``).

Pure: reads the registry only through :class:`~compound_registry.si_model.SiData`
and does no I/O. The contract (rules, ordering, labels, every line format) is
``protocol.py``, section "Supporting information (SI)", and ``si_model.py``;
this module only applies it. The service calls :func:`build_document`, the
writers (Word, LaTeX, ChemDraw schemes) read the :class:`Document`.

Short version of what is decided here:

* Which compounds: the selected, non-retired "for_publi" batches, one per
  CORE_STEREO (``SiData.publication_batches``).
* Order: ``depth`` (steps on the longest path to the compound, from
  :func:`routes.build_route`), then the ``created`` date of the selected
  batch's experiment (unknown last), then CORE_STEREO in natural order.
* Labels: ``S<position>`` (+ ``-rac`` for racemic variants) unless the user
  stored one; equal labels give a warning.
* Each entry: heading, one scheme step, procedure paragraphs, data lines,
  the NMR spectra used, and what is missing.
"""

from __future__ import annotations

import dataclasses
import math
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Iterable, Sequence

from . import protocol
from .publication import ion_formula, ion_mz
from .route_model import Participant, Route, Step, Text
from .routes import build_route, inchikey_of, is_formula_like, natural_key
from .si_model import (Document, Entry, Line, Missing, Para, PublicationBatch, Run,
                       SiData, SpectrumChoice, plain)

__all__ = ["build_document", "entry_json", "eligible_spectra", "report_runs", "fmt"]

MINUS = "\u2212"
EN_DASH = "\u2013"
#: The order of the nuclei in the NMR lines; others follow by name.
NUCLEUS_ORDER = ("1H", "13C", "19F", "31P")

_NOT_USABLE_MARKS = ("crude", "purification", "side_product")


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def fmt(value: float | int, places: int | None = None) -> str:
    """A number as stored, trailing zeros removed (``places`` None), or with
    exactly ``places`` decimals. A negative number starts with U+2212."""
    number = float(value)
    if places is None:
        text = f"{round(number, 6):.6f}".rstrip("0").rstrip(".")
        if text in ("", "-0"):
            text = "0"
    else:
        text = f"{number:.{places}f}"
        if float(text) == 0:
            text = text.lstrip("-")
    return text.replace("-", MINUS)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(float(value))


def _text(value: object) -> str | None:
    """Stripped non-blank text, else None."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _merge(runs: Iterable[Run]) -> Para:
    """Drop empty runs and join neighbours with the same style."""
    out: list[Run] = []
    for run in runs:
        if not run.text:
            continue
        if out and out[-1].compound is None and run.compound is None \
                and (out[-1].italic, out[-1].bold, out[-1].sup, out[-1].sub) \
                == (run.italic, run.bold, run.sup, run.sub):
            out[-1] = Run(out[-1].text + run.text, run.italic, run.bold, run.sup, run.sub)
        else:
            out.append(run)
    return tuple(out)


_DIGITS = re.compile(r"([0-9]+)")


def _subscript_digits(text: str, **flags: bool) -> list[Run]:
    """``text`` with every digit run a subscript."""
    runs = []
    for i, part in enumerate(_DIGITS.split(text)):
        if part:
            runs.append(Run(part, sub=bool(i % 2), **flags))
    return runs


# --------------------------------------------------------------------------
# NMR report: HTML -> runs
# --------------------------------------------------------------------------

_STYLE_TAGS = {"sup": "sup", "sub": "sub", "i": "italic", "em": "italic",
               "b": "bold", "strong": "bold"}
_SKIPPED_CONTENT = frozenset(["head", "style", "script", "title"])
_BREAKS = frozenset(["br", "p", "div", "tr", "li", "td", "th", "h1", "h2", "h3", "h4", "table"])


class _ReportParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[tuple[str, tuple[bool, bool, bool, bool]]] = []
        self._open = {"italic": 0, "bold": 0, "sup": 0, "sub": 0}
        self._skip = 0
        self._space = True          # the last text written ends with a space (or nothing yet)

    def _flags(self) -> tuple[bool, bool, bool, bool]:
        o = self._open
        return (o["italic"] > 0, o["bold"] > 0, o["sup"] > 0, o["sub"] > 0)

    def _write(self, text: str) -> None:
        text = re.sub(r"\s+", " ", text.replace("\xa0", " "))
        if self._space and text.startswith(" "):
            text = text[1:]
        if text:
            self.parts.append((text, self._flags()))
            self._space = text.endswith(" ")

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        tag = tag.lower()
        if tag in _SKIPPED_CONTENT:
            self._skip += 1
        elif tag in _STYLE_TAGS:
            self._open[_STYLE_TAGS[tag]] += 1
        elif tag in _BREAKS:
            self._write(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIPPED_CONTENT:
            self._skip = max(0, self._skip - 1)
        elif tag in _STYLE_TAGS:
            key = _STYLE_TAGS[tag]
            self._open[key] = max(0, self._open[key] - 1)
        elif tag in _BREAKS:
            self._write(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._write(data)


def report_runs(report_html: str | None, report: str | None = None) -> Para:
    """A stored NMR report as runs: ``<sup>``, ``<sub>``, ``<i>``/``<em>`` and
    ``<b>``/``<strong>`` kept as flags (nesting works), every other tag dropped
    (the content of ``head``, ``style``, ``script`` and ``title`` too),
    entities decoded, white space collapsed, the ends trimmed. Without
    (usable) HTML the plain ``report`` is one run. A full stop is added when
    the text does not end with one. Empty when there is nothing."""
    runs: list[Run] = []
    if isinstance(report_html, str) and report_html.strip():
        parser = _ReportParser()
        try:
            parser.feed(report_html)
            parser.close()
        except Exception:  # noqa: BLE001 - broken markup: fall back to the plain report
            parser.parts = []
        runs = [Run(t, italic=f[0], bold=f[1], sup=f[2], sub=f[3]) for t, f in parser.parts]
    para = list(_merge(runs))
    if para:
        para[-1] = Run(para[-1].text.rstrip(), para[-1].italic, para[-1].bold, para[-1].sup,
                       para[-1].sub)
    if not plain(tuple(para)).strip():
        text = " ".join((report or "").split())
        para = [Run(text)] if text else []
    if para and not plain(tuple(para)).rstrip().endswith("."):
        last = para[-1]
        para[-1] = Run(last.text + ".", last.italic, last.bold, last.sup, last.sub)
    return _merge(para)


# --------------------------------------------------------------------------
# Spectra
# --------------------------------------------------------------------------

def _spectrum_data(record: dict[str, Any]) -> dict[str, Any]:
    data = record.get("data")
    return data if isinstance(data, dict) else {}


def eligible_spectra(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The records (``{"full_id", "spectrum_key", "data", "updated_at"}``) that
    may be written in an SI: a 1D spectrum (no dimension stored counts as 1D)
    with a report that is not crude, not in purification and not a side
    product."""
    out = []
    for record in records:
        data = _spectrum_data(record)
        if any(data.get(mark) for mark in _NOT_USABLE_MARKS):
            continue
        dimensions = data.get("dimensions")
        if dimensions not in (None, 1) or isinstance(dimensions, bool):
            continue
        if not (_text(data.get("report")) or _text(data.get("report_html"))):
            continue
        out.append(record)
    return out


def _nucleus(record: dict[str, Any]) -> str | None:
    return _text(_spectrum_data(record).get("nucleus"))


def _same_nucleus(record: dict[str, Any], nucleus: str) -> bool:
    found = _nucleus(record)
    return found is not None and found.casefold() == nucleus.casefold()


def _newest_first(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(records, key=lambda r: (str(r.get("full_id")), str(r.get("spectrum_key"))))
    return sorted(ordered, key=lambda r: str(r.get("updated_at") or ""), reverse=True)


def _nucleus_rank(record: dict[str, Any]) -> tuple[int, str]:
    nucleus = _nucleus(record) or ""
    for i, known in enumerate(NUCLEUS_ORDER):
        if nucleus.casefold() == known.casefold():
            return (i, "")
    return (len(NUCLEUS_ORDER) if nucleus else len(NUCLEUS_ORDER) + 1, nucleus.casefold())


def _default_spectra(full_id: str, eligible: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The default NMR choice: the newest 13C of the selected batch with every
    other eligible spectrum of the same document; without 13C the newest 1H and
    its document."""
    own = [r for r in eligible if r.get("full_id") == full_id]
    for nucleus in ("13C", "1H"):
        found = _newest_first(r for r in own if _same_nucleus(r, nucleus))
        if not found:
            continue
        document = _text(_spectrum_data(found[0]).get("mnova_file"))
        if document is None:
            return [found[0]]
        return [r for r in own if _text(_spectrum_data(r).get("mnova_file")) == document]
    return []


def _ref(record: dict[str, Any]) -> tuple[str, str]:
    return (str(record.get("full_id")), str(record.get("spectrum_key")))


# --------------------------------------------------------------------------
# Data lines
# --------------------------------------------------------------------------

def _line_yield(reaction: dict[str, Any] | None, batch: PublicationBatch) -> Para | None:
    product: dict[str, Any] | None = None
    products = [p for p in (reaction or {}).get("products") or [] if isinstance(p, dict)]
    for i, candidate in enumerate(products):
        row = candidate.get("row")
        if (row if isinstance(row, int) and not isinstance(row, bool) else i + 1) \
                == batch.product_index:
            product = candidate
            break
    mass = None
    if product is not None and _is_number(product.get("m")):
        mass = fmt(product["m"])
        unit = _text(product.get("m_unit"))
        if unit:
            mass += " " + unit
    percent = batch.isolated
    if not _is_number(percent) and product is not None and _is_number(product.get("yield_isolated")):
        percent = product["yield_isolated"]
    parts = [p for p in (mass, fmt(percent) + "%" if _is_number(percent) else None) if p]
    if not parts:
        return None
    return (Run("Yield: " + ", ".join(parts) + "."),)


def _solvent_runs(name: str) -> list[Run]:
    """A solvent name; digit runs subscript when it reads as a formula ("Et2O", "CHCl3")."""
    return _subscript_digits(name) if is_formula_like(name) else [Run(name)]


def _line_rf(data: dict[str, Any]) -> Para | None:
    rf = data["rf"]
    if rf["value"] is None:
        return None
    runs = [Run("R"), Run("f", sub=True), Run(f": {rf['value']:.2f}")]
    rows = rf["eluent"]
    if rows:
        runs.append(Run(" ("))
        for i, r in enumerate(rows):
            if i:
                runs.append(Run("/"))
            runs += _solvent_runs(r["solvent"])
        if len(rows) >= 2 and all(r["ratio"] is not None for r in rows):
            runs.append(Run(" " + ":".join(fmt(r["ratio"]) for r in rows)))
        runs.append(Run(")"))
    runs.append(Run("."))
    return _merge(runs)


def _line_aspect(data: dict[str, Any]) -> Para | None:
    parts = [p for p in (data["appearance"]["color"], data["appearance"]["state"]) if p]
    return (Run("Aspect: " + " ".join(parts) + "."),) if parts else None


def _line_mp(data: dict[str, Any]) -> Para | None:
    mp = data["melting_point"]
    if mp["from"] is None:
        return None
    text = fmt(mp["from"])
    if mp["to"] is not None and mp["to"] != mp["from"]:
        text += EN_DASH + fmt(mp["to"])
    return (Run(f"Mp: {text} \u00b0C" + (" (decomp.)" if mp["decomposes"] else "") + "."),)


def _line_rotation(data: dict[str, Any]) -> Para | None:
    rot = data["rotation"]
    if rot["value"] is None:
        return None
    value = rot["value"]
    head = f" = {'+' if value >= 0 else MINUS}{fmt(abs(value))}"
    runs = [Run("[\u03b1]"), Run("D", sub=True)]
    if rot["temperature"] is not None:
        runs.append(Run(fmt(rot["temperature"]), sup=True))
    conc, solvent = rot["concentration"], rot["solvent"]
    if conc is not None:
        runs += [Run(head + " ("), Run("c", italic=True), Run(f" {conc:.2f}")]
        if solvent:
            runs += [Run(", ")] + _solvent_runs(solvent)
        runs.append(Run(")."))
    elif solvent:
        runs += [Run(f"{head} (")] + _solvent_runs(solvent) + [Run(").")]
    else:
        runs.append(Run(head + "."))
    return _merge(runs)


_IR_UNIT = re.compile(r"\s*cm\s*(?:\^?\s*[-\u2212\u2013]\s*1|\u207b\u00b9"
                      r"|<sup>\s*[-\u2212\u2013]\s*1\s*</sup>)\s*$", re.IGNORECASE)


def _line_ir(data: dict[str, Any]) -> Para | None:
    text = data["ir"]
    if not text:
        return None
    text = re.sub(r"\s*[\r\n]+\s*", ", ", text.strip())
    text = _IR_UNIT.sub("", text)
    text = re.sub(r"(?:\s*[,;]\s*){2,}", ", ", text)
    text = text.strip(" ,;.")
    if not text:
        return None
    return _merge([Run(f"IR ({protocol.IR_METHOD_TEXT}): \u03bd"), Run("max", sub=True),
                   Run(f" {text} cm"), Run(MINUS + "1", sup=True), Run(".")])


def _ion_label_runs(label: str) -> list[Run]:
    """"[M+H]+" -> "[M + H]" and a superscript "+"; digit runs inside the
    brackets are subscripts ("[M + CH3COO]")."""
    match = re.fullmatch(r"(\[.*\])([+\u2212]\u00b7?)", label) or re.fullmatch(r"(\[.*\])()", label)
    inner, charge = (match.group(1), match.group(2)) if match else (label, "")
    inner = inner.replace("+", " + ").replace(MINUS, f" {MINUS} ")
    runs = _subscript_digits(inner)
    if charge:
        runs.append(Run(charge, sup=True))
    return runs


def _line_hrms(data: dict[str, Any], neutral: dict[str, Any] | None) -> Para | None:
    hrms = data["hrms"]
    if not (hrms["method"] and hrms["ion"] and hrms["found"] is not None) or neutral is None:
        return None
    mz = ion_mz(neutral, hrms["ion"])
    formula = ion_formula(neutral.get("formula"), hrms["ion"])        # type: ignore[arg-type]
    if mz is None or formula is None:
        return None
    label, charge, _delta = protocol.HRMS_IONS[hrms["ion"]]
    runs = [Run(f"HRMS: ({hrms['method']}) "), Run("m/z", italic=True), Run(" ")]
    runs += _ion_label_runs(label)
    runs.append(Run(" calculated for "))
    runs += _subscript_digits(formula)
    # The ion's charge as its label writes it: "+", "−", or "+·" / "−·" for a radical ion.
    sign = re.search(r"[+\u2212]\u00b7?$", label)
    runs += [Run(sign.group(0) if sign else ("+" if charge > 0 else MINUS), sup=True),
             Run(f": {mz:.4f}; found: {hrms['found']:.4f}.")]
    return _merge(runs)


_NMR_NAME = re.compile(r"[^(:δ]{0,40}?NMR\b")


def _name_length(key: str, text: str) -> int:
    """How many leading characters of a data line are the name of the analysis:
    up to and with the first colon ("Yield:", "Rf:", "HRMS:"), "IR", the
    rotation symbol before " =", and an NMR report's head up to "NMR"
    ("1H NMR", "13C{1H} NMR"). 0 when the line does not start that way."""
    if key == "nmr":
        match = _NMR_NAME.match(text)
        return match.end() if match else 0
    if key == "ir":
        return 2 if text.startswith("IR") else 0
    if key == "rotation":
        return max(text.find(" ="), 0)
    return text.find(":") + 1


def bold_name(key: str, para: Para) -> Para:
    """``para`` with the name of the analysis (see ``_name_length``) bold;
    leading white space is not counted, other styles are kept."""
    text = plain(para)
    start = len(text) - len(text.lstrip())
    end = start + _name_length(key, text[start:])
    if end <= start:
        return para
    out: list[Run] = []
    pos = 0
    for run in para:
        cut = min(max(end - pos, 0), len(run.text))
        head, tail = run.text[:cut], run.text[cut:]
        if head:
            out.append(dataclasses.replace(run, text=head, bold=True))
        if tail:
            out.append(dataclasses.replace(run, text=tail))
        pos += len(run.text)
    return _merge(out)


# --------------------------------------------------------------------------
# Procedure
# --------------------------------------------------------------------------

def _paragraphs(text: str) -> list[str]:
    """Paragraphs at blank lines; a single line break inside becomes a space."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for block in re.split(r"\n[ \t]*\n\s*", text.strip()):
        block = re.sub(r"[ \t]*\n[ \t]*", " ", block.strip())
        if block:
            out.append(block)
    return out


def _procedure_paras(text: str | None, ids: dict[str, str], labels: dict[str, str]
                     ) -> tuple[Para, ...]:
    """``text`` as paragraphs; every ID of ``ids`` (ID -> CORE_STEREO) written
    as a whole word becomes the bold run of its label."""
    if not text:
        return ()
    pattern = None
    if ids:
        alternatives = "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True))
        pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)")
    out = []
    for block in _paragraphs(text):
        if pattern is None:
            out.append((Run(block),))
            continue
        runs, at = [], 0
        for found in pattern.finditer(block):
            cs = ids[found.group(0)]
            runs.append(Run(block[at:found.start()]))
            runs.append(Run(labels[cs], bold=True, compound=cs))
            at = found.end()
        runs.append(Run(block[at:]))
        out.append(_merge(runs))
    return tuple(out)


# --------------------------------------------------------------------------
# Scheme
# --------------------------------------------------------------------------

_PLAIN_NUMBER = re.compile(r"^[+\-\u2212]?\d+(?:[.,]\d+)?$")
_DURATION_WITH_UNIT = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:h|hr|hrs|hours?|min|d|days?)\b", re.I)


def _eq_of(component: dict[str, Any]) -> float | None:
    for which in ("actual", "planned"):
        amounts = component.get(which)
        if isinstance(amounts, dict) and _is_number(amounts.get("eq")):
            return float(amounts["eq"])
    return None


def _reagent_texts(reaction: dict[str, Any]) -> list[Text]:
    out = []
    for component in reaction.get("reagents") or []:
        if not isinstance(component, dict):
            continue
        name, formula = _text(component.get("name")), _text(component.get("formula"))
        shown = name or formula
        if shown is None:
            continue
        eq = _eq_of(component)
        out.append(Text(shown + (f" ({fmt(eq)} eq)" if eq is not None else ""),
                        is_formula_like(name) if name else True))
    return out


def _below_texts(reaction: dict[str, Any]) -> list[Text]:
    out = []
    for solvent in reaction.get("solvents") or []:
        name = _text(solvent.get("name")) if isinstance(solvent, dict) else None
        if name:
            out.append(Text(name, is_formula_like(name)))
    temperature = _text(reaction.get("temperature"))
    if temperature:
        out.append(Text(f"{temperature} \u00b0C" if _PLAIN_NUMBER.match(temperature)
                        else temperature))
    details = reaction.get("details")
    duration = _text(details.get("duration")) if isinstance(details, dict) else None
    if duration:
        out.append(Text(f"{duration} h" if _PLAIN_NUMBER.match(duration)
                        and not duration.startswith(("-", MINUS)) else duration))
    return out


def _reactant(data: SiData, ref: str, index: int, row: dict[str, Any],
              labels: dict[str, str]) -> Participant:
    name = _text(row.get("name"))
    molfile = row["molfile"] if isinstance(row.get("molfile"), str) and row["molfile"].strip() \
        else None
    row_no = row.get("row") if isinstance(row.get("row"), int) else index + 1
    cs: str | None = None
    if molfile:
        try:
            cs = data.identify(molfile)
        except Exception:  # noqa: BLE001 - an unreadable structure is not registered
            cs = None
    elif _text(row.get("source_experiment_ref")):
        try:
            made = {b.core_stereo_id for b in data.batches_in(row["source_experiment_ref"].strip())}
        except Exception:  # noqa: BLE001
            made = set()
        cs = next(iter(made)) if len(made) == 1 else None
    if cs is not None and cs in labels:
        try:
            drawn = data.stereo_molfile(cs)
        except Exception:  # noqa: BLE001
            drawn = None
        return Participant(key=f"cs:{cs}", molfile=drawn or molfile, name=name,
                           label=labels[cs], core_stereo_id=cs)
    if molfile:
        key = inchikey_of(molfile)
        if key is not None:
            return Participant(key=f"ik:{key}", molfile=molfile, name=name, label=None)
    if name:
        return Participant(key=f"nm:{name.casefold()}", molfile=None, name=name, label=None)
    return Participant(key=f"rw:{ref}:{row_no}", molfile=None, name=_text(row.get("formula")),
                       label=None)


def _scheme(data: SiData, batch: PublicationBatch, reaction: dict[str, Any] | None,
            labels: dict[str, str]) -> Step | None:
    if reaction is None:
        return None
    cs = batch.core_stereo_id
    reactants = tuple(_reactant(data, batch.experiment_ref, i, row, labels)
                      for i, row in enumerate(reaction.get("reactants") or [])
                      if isinstance(row, dict))
    try:
        drawn = data.stereo_molfile(cs)
    except Exception:  # noqa: BLE001
        drawn = None
    product = Participant(key=f"cs:{cs}", molfile=drawn, name=labels[cs], label=labels[cs],
                          core_stereo_id=cs)
    return Step(product=product, reactants=reactants, above=tuple(_reagent_texts(reaction)),
                below=tuple(_below_texts(reaction)), runs=())


# --------------------------------------------------------------------------
# Ordering
# --------------------------------------------------------------------------

def _depth(route: Route, cs: str) -> int:
    """Steps on the longest path ending at ``cs`` (steps come in synthesis order)."""
    depth: dict[str, int] = {}
    for step in route.steps:
        made = step.product.core_stereo_id
        if made is None:
            continue
        deepest = max((depth.get(r.core_stereo_id, 0) for r in step.reactants
                       if r.core_stereo_id), default=0)
        depth[made] = max(depth.get(made, 0), deepest + 1)
    return depth.get(cs, 0)


def _created(reaction: dict[str, Any] | None) -> float | None:
    details = (reaction or {}).get("details")
    text = _text(details.get("created")) if isinstance(details, dict) else None
    if text is None:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


# --------------------------------------------------------------------------
# The document
# --------------------------------------------------------------------------

def _settings(data: SiData, cs: str) -> dict[str, Any]:
    found = data.si_settings(cs)
    return found if isinstance(found, dict) else {}


def build_document(data: SiData) -> Document:
    """The whole SI as a :class:`Document` (rules: module text and protocol.py)."""
    batches = list(data.publication_batches())
    reactions: dict[str, dict[str, Any] | None] = {}
    for b in batches:
        if b.experiment_ref not in reactions:
            found = data.reaction(b.experiment_ref)
            reactions[b.experiment_ref] = found if isinstance(found, dict) else None

    depths = {b.core_stereo_id: _depth(build_route(b.core_stereo_id, data), b.core_stereo_id)
              for b in batches}

    def order(b: PublicationBatch) -> tuple[Any, ...]:
        created = _created(reactions[b.experiment_ref])
        return (depths[b.core_stereo_id], 1 if created is None else 0, created or 0.0,
                natural_key(b.core_stereo_id), b.core_stereo_id)

    ordered = sorted(batches, key=order)

    settings = {b.core_stereo_id: _settings(data, b.core_stereo_id) for b in ordered}
    labels: dict[str, str] = {}
    autos: dict[str, str] = {}
    customs: set[str] = set()
    for position, b in enumerate(ordered, 1):
        cs = b.core_stereo_id
        autos[cs] = f"{protocol.SI_LABEL_PREFIX}{position}" \
            + (protocol.SI_RAC_SUFFIX if b.stereo_mode == "rac" else "")
        custom = _text(settings[cs].get("label"))
        if custom:
            customs.add(cs)
        labels[cs] = custom or autos[cs]

    by_label: dict[str, list[str]] = {}
    for cs, label in labels.items():
        by_label.setdefault(label, []).append(cs)
    doc_warnings: list[str] = []
    duplicate: dict[str, str] = {}
    for label, members in by_label.items():
        if len(members) > 1:
            text = f"The label {label} is used by {len(members)} compounds ({', '.join(members)})."
            doc_warnings.append(text)
            for cs in members:
                duplicate[cs] = text

    ids: dict[str, str] = {}
    # The ELN code of an entry's experiment names that compound in other procedures
    # ("a solution of ABC-006"): replaced by the label too, when that experiment
    # holds exactly one SI entry. IDs win over codes.
    by_code: dict[str, set[str]] = {}
    for b in ordered:
        code = _text(b.experiment_code)
        if code:
            by_code.setdefault(code, set()).add(b.core_stereo_id)
    for code, members in by_code.items():
        if len(members) == 1:
            ids[code] = next(iter(members))
    for cs in labels:
        ids[cs] = cs
        for full_id in data.batch_ids_of(cs):
            ids[full_id] = cs

    entries = []
    for position, b in enumerate(ordered, 1):
        cs = b.core_stereo_id
        entries.append(_entry(data, b, position, depths[cs], reactions[b.experiment_ref],
                              settings[cs], labels, autos[cs], cs in customs, ids,
                              duplicate.get(cs)))
    return Document(entries=tuple(entries), labels=labels, warnings=tuple(doc_warnings))


def _entry(data: SiData, b: PublicationBatch, position: int, depth: int,
           reaction: dict[str, Any] | None, settings: dict[str, Any], labels: dict[str, str],
           auto_label: str, label_custom: bool, ids: dict[str, str],
           duplicate_warning: str | None) -> Entry:
    cs = b.core_stereo_id
    label = labels[cs]
    warnings: list[str] = [duplicate_warning] if duplicate_warning else []
    heading = _merge([Run(f"{b.name} ("), Run(label, bold=True, compound=cs), Run(")")]) \
        if b.name else (Run(label, bold=True, compound=cs),)

    # procedure
    details = reaction.get("details") if reaction is not None else None
    eln = details.get("procedure") if isinstance(details, dict) else None
    eln = eln if isinstance(eln, str) and eln.strip() else None
    custom = settings.get("procedure")
    custom = custom if isinstance(custom, str) and custom.strip() else None
    procedure_text = custom if custom is not None else eln
    source = "custom" if custom is not None else ("eln" if eln is not None else None)

    # spectra
    eligible = eligible_spectra(r for r in data.spectra_of(cs))
    default_refs = {_ref(r) for r in _default_spectra(b.full_id, eligible)}
    wanted = settings.get("spectra")
    custom_spectra = isinstance(wanted, list)
    if custom_spectra:
        by_ref = {_ref(r): r for r in eligible}
        chosen_refs = set()
        for item in wanted:
            ref = (str(item.get("full_id")), str(item.get("spectrum_key"))) \
                if isinstance(item, dict) else None
            if ref in by_ref:
                chosen_refs.add(ref)
            else:
                warnings.append(f"The chosen spectrum {ref[1] if ref else item} of "
                                f"{ref[0] if ref else cs} no longer exists and was left out.")
    else:
        chosen_refs = default_refs
    choices = []
    for r in _newest_first(eligible):
        d = _spectrum_data(r)
        choices.append(SpectrumChoice(
            full_id=str(r.get("full_id")), spectrum_key=str(r.get("spectrum_key")),
            nucleus=_nucleus(r), title=_text(d.get("title")), mnova_file=_text(d.get("mnova_file")),
            updated_at=str(r.get("updated_at") or ""), selected=_ref(r) in chosen_refs,
            default=_ref(r) in default_refs))
    chosen = sorted((r for r in _newest_first(eligible) if _ref(r) in chosen_refs),
                    key=_nucleus_rank)

    # lines
    pub = b.data
    lines: list[Line] = []

    def add(key: str, para: Para | None) -> None:
        if para:
            lines.append(Line(key, bold_name(key, para)))

    add("yield", _line_yield(reaction, b))
    if pub is not None:
        add("rf", _line_rf(pub))
        add("aspect", _line_aspect(pub))
        add("melting_point", _line_mp(pub))
        add("rotation", _line_rotation(pub))
    for r in chosen:
        d = _spectrum_data(r)
        add("nmr", report_runs(d.get("report_html"), d.get("report")))
    if pub is not None:
        add("ir", _line_ir(pub))
        add("hrms", _line_hrms(pub, b.neutral))

    # missing
    scheme = _scheme(data, b, reaction, labels)
    nuclei = {(_nucleus(r) or "").casefold() for r in chosen}
    missing = []
    for key, text in protocol.SI_MISSING_LABELS.items():
        applies = {
            "reaction": reaction is None,
            "procedure": procedure_text is None,
            "yield": not any(line.key == "yield" for line in lines),
            "nmr.1H": "1h" not in nuclei,
            "nmr.13C": "13c" not in nuclei,
        }[key]
        if applies:
            missing.append(Missing(key, text))
    missing += [Missing(m["key"], m["label"]) for m in b.missing]

    return Entry(
        core_stereo_id=cs, full_id=b.full_id, experiment_ref=b.experiment_ref,
        experiment_code=b.experiment_code, experiment_url=b.experiment_url, name=b.name,
        position=position, depth=depth, label=label, auto_label=auto_label,
        label_custom=label_custom, heading=heading, scheme=scheme,
        procedure_text=procedure_text, procedure_source=source,       # type: ignore[arg-type]
        eln_procedure=eln, procedure=_procedure_paras(procedure_text, ids, labels),
        lines=tuple(lines), spectra=tuple(choices), spectra_custom=custom_spectra,
        missing=tuple(missing), warnings=tuple(warnings))


def entry_json(entry: Entry) -> dict[str, Any]:
    """An :class:`Entry` as the ``SiEntry`` object of protocol.py (lines as
    plain text)."""
    return {
        "core_stereo_id": entry.core_stereo_id, "id": entry.full_id,
        "experiment_ref": entry.experiment_ref, "experiment_code": entry.experiment_code,
        "experiment_url": entry.experiment_url, "name": entry.name,
        "position": entry.position, "depth": entry.depth, "label": entry.label,
        "auto_label": entry.auto_label, "label_custom": entry.label_custom,
        "procedure": entry.procedure_text, "procedure_source": entry.procedure_source,
        "eln_procedure": entry.eln_procedure,
        "spectra": [{"full_id": s.full_id, "spectrum_key": s.spectrum_key,
                     "nucleus": s.nucleus, "title": s.title, "mnova_file": s.mnova_file,
                     "updated_at": s.updated_at, "selected": s.selected, "default": s.default}
                    for s in entry.spectra],
        "spectra_custom": entry.spectra_custom,
        "lines": [{"key": line.key, "text": plain(line.para)} for line in entry.lines],
        "scheme": entry.scheme is not None,
        "missing": [{"key": m.key, "label": m.label} for m in entry.missing],
        "warnings": list(entry.warnings),
    }
