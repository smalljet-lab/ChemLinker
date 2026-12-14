"""Supporting information: the data model shared by the SI builder and the
writers (Word, LaTeX, ChemDraw schemes).

CONTRACT (written before the code that uses it). The pieces that meet here:

``si.build_document(data: SiData) -> Document``                  (si.py)
    Pure: decides which compounds are in the SI, their order and labels, and
    every text of every entry (rules: protocol.py, "Supporting information",
    and the formats below). Reads the registry only through ``SiData``.

``si_scheme.scheme_cdxml(entry) -> str | None``                   (si_scheme.py)
    The ChemDraw document of one entry's ``scheme`` (``cdxml.render_route``
    over a one-step ``Route``); None when the entry has no scheme.
``si_scheme.sync_schemes(folder, {core_stereo_id: cdxml}) -> SchemeSync``
    Writes ``schemes/<CORE_STEREO>.cdxml``, keeping the ones the user edited
    (``schemes/manifest.json``, see protocol.py).

``si_latex.latex_files(document, pdf_names) -> tuple[str, str]``  (si_latex.py)
    The text of ``si.tex`` and of ``labels.tex``.
``si_docx.docx_bytes(document) -> bytes``                         (si_docx.py)
    A complete .docx (no dependency: zip + XML) in which every scheme is one
    paragraph holding only :func:`scheme_placeholder` of its compound.
``si_office``                                                     (si_office.py)
    Drives the local ChemDraw (.cdxml -> .eps; then ``epstopdf`` -> .pdf) and
    the local Word (each placeholder paragraph -> embedded ChemDraw object
    from the .cdxml), through Windows PowerShell scripts in this folder, like
    ``chemdraw.py``. Never raises: reports what it could not do.

``RegistryService.si_overview / si_entry / set_si_entry / export_si``
    Implement ``SiData`` over the repository and orchestrate the above.

Nothing in this module does I/O.

Rich text
---------
Every text of the document is a ``Para``: a tuple of ``Run``. A run is plain
text with style flags; the writers map them to Word runs / LaTeX commands.
``Run.compound`` marks the text of a compound label (bold): LaTeX writes
``\\cmpd{<CORE_STEREO>}`` there instead of the text, Word writes the text bold.
Writers must escape everything themselves; no run text contains markup.

Line formats (builder), exactly. ``·`` below marks where one run ends and the
next begins; (i) italic, (sup) superscript, (sub) subscript, (b) bold. Numbers
are written as stored with trailing zeros removed (``fmt``), unless said
otherwise; the minus sign is U+2212. Every line ends with a full stop.

``yield``  "Yield: 1.2 g, 76%."  mass = the product row (``row`` == the batch's
    ``product_index``) of the experiment's stored reaction, ``m`` + " " +
    ``m_unit``; yield = the batch's stored isolated yield, else the product
    row's ``yield_isolated``. Only the part that is known; neither: no line,
    missing ``yield``.
``rf``     "R·f(sub)·: 0.25 (cyclohexane/EtOAc 80:20)."  value with 2 decimals;
    the solvents as stored joined by "/", then the ratios joined by ":" when
    there are two or more solvents ("(EtOAc)" alone otherwise). No value: no
    line.
``aspect`` "Aspect: yellow oil."  color + " " + state as stored; only the one
    known; neither: no line.
``melting_point`` "Mp: 123–125 °C."  (en dash U+2013 between from and to;
    "Mp: 123 °C." when only from or from == to; " (decomp.)" before the
    full stop when ``decomposes``). Only when ``from`` is given.
``rotation`` "[α]·D(sub)·20(sup)· = +12.3 (·c(i)· 1.00, CHCl3)."  sign always
    written ("+" or U+2212); temperature as stored (fmt); concentration with
    2 decimals; solvent as stored. Only when the value is given.
``nmr``    one line per chosen spectrum: the stored ``report_html`` turned into
    runs (``<sup>``, ``<sub>``, ``<i>``/``<em>``, ``<b>``/``<strong>`` kept as
    flags, every other tag dropped, entities decoded, white space collapsed),
    else the plain ``report``; a full stop added when it does not end with one.
    Spectra ordered 1H, 13C, 19F, 31P, then other nuclei (by name), then
    newest first.
``ir``     "IR (ATR): ν·max(sub)· 2929, 1641, 1449, 644 cm·−1(sup)·."  (ATR =
    ``IR_METHOD_TEXT``) the stored IR text with line breaks as ", ", repeated
    separators collapsed, and a trailing unit ("cm-1", "cm−1", "cm^-1",
    "cm<sup>-1</sup>", any case) removed. Only when the text is given.
``hrms``   "HRMS: (ESI) ·m/z(i)· [M + H]·+(sup)· calculated for C·7(sub)·H·15(sub)·BrN·+(sup)·:
    190.0226; found: 190.0229."  The ion as written in ``HRMS_IONS`` label with
    " + " / " − " around the inner sign, its trailing charge ("+", "−", "+·",
    "−·") superscript, digit runs inside the brackets subscript ("CH3COO");
    the ion's Hill formula (neutral formula + delta) with
    digit runs subscript and the charge sign superscript; calculated m/z from
    ``publication.ion_mz`` with 4 decimals; found with 4 decimals. Only when
    method, ion and found are given and the neutral mass is known.

Heading: "<name> (·<label>(b, compound)·)" or "·<label>(b, compound)·".

Procedure: the text split into paragraphs at blank lines (single line breaks
become spaces). Inside, every compound ID of an SI entry written as a whole
word (its CORE_STEREO, or a full batch ID of that variant), and the ELN code
of an entry's experiment ("ABC-006") when that experiment holds exactly one SI
entry, becomes the run of its label (``compound`` set). Nothing else is
changed.

The name of the analysis at the start of each data line is bold (the run
splits shown above are before that; ``si.bold_name``): up to and with the
first colon ("Yield:", "Rf:", "Aspect:", "Mp:", "HRMS:"), "IR", the rotation
symbol "[α]D20" (before " ="), and an NMR report's head up to "NMR" ("1H NMR",
"13C{1H} NMR") when the report starts that way.

Solvent names in the ``rf`` and ``rotation`` lines that read as formulas
(``routes.is_formula_like``: "Et2O", "CHCl3") get their digit runs as
subscripts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol, Sequence

from .route_model import RouteData, Step

__all__ = ["Run", "Para", "SpectrumChoice", "Line", "Missing", "Entry", "Document", "SiData",
           "PublicationBatch", "scheme_placeholder", "plain"]


@dataclass(frozen=True)
class Run:
    text: str
    italic: bool = False
    bold: bool = False
    sup: bool = False
    sub: bool = False
    #: The CORE_STEREO whose label this run is (LaTeX: ``\\cmpd{...}``).
    compound: str | None = None


Para = tuple[Run, ...]


def plain(para: Para) -> str:
    """The text of a paragraph without styles."""
    return "".join(run.text for run in para)


def scheme_placeholder(core_stereo_id: str) -> str:
    """The only text of the .docx paragraph where Word puts the scheme."""
    return f"[[SCHEME:{core_stereo_id}]]"


@dataclass(frozen=True)
class SpectrumChoice:
    full_id: str
    spectrum_key: str
    nucleus: str | None
    title: str | None
    mnova_file: str | None
    updated_at: str
    selected: bool
    default: bool


@dataclass(frozen=True)
class Line:
    key: str           # one of protocol.SI_LINE_KEYS
    para: Para


@dataclass(frozen=True)
class Missing:
    key: str           # a key of SI_MISSING_LABELS or PUBLICATION_MISSING_LABELS
    label: str


@dataclass(frozen=True)
class Entry:
    core_stereo_id: str
    full_id: str                       # the selected batch
    experiment_ref: str
    experiment_code: str | None
    experiment_url: str | None
    name: str | None
    position: int                      # 1-based, SI order
    depth: int
    label: str
    auto_label: str
    label_custom: bool
    heading: Para
    #: One reaction step; ``runs`` empty. None when no reaction is stored.
    scheme: Step | None
    procedure_text: str | None         # the text used (custom, else ELN), as stored
    procedure_source: Literal["custom", "eln"] | None
    eln_procedure: str | None
    procedure: tuple[Para, ...]        # procedure_text as paragraphs, labels substituted
    lines: tuple[Line, ...]            # in SI_LINE_KEYS order (nmr may repeat)
    spectra: tuple[SpectrumChoice, ...]
    spectra_custom: bool
    missing: tuple[Missing, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Document:
    entries: tuple[Entry, ...]         # SI order
    #: CORE_STEREO -> label of every entry (labels.tex, scheme labels).
    labels: dict[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class PublicationBatch:
    """A selected, non-retired for_publi batch, as the builder needs it."""
    full_id: str
    core_stereo_id: str
    experiment_ref: str
    experiment_code: str | None
    experiment_url: str | None
    product_index: int
    stereo_mode: str
    name: str | None
    #: The stored PublicationData (protocol.py), or None.
    data: dict | None
    #: The publication data's ``status.missing`` (``{"key", "group", "label"}``).
    missing: tuple[dict, ...]
    #: ``neutral`` of the publication state (Hill formula, monoisotopic mass,
    #: charge), or None.
    neutral: dict | None
    #: Stored yields in percent, or None.
    isolated: float | None


class SiData(RouteData, Protocol):
    """What the SI builder may ask the registry (plus everything of
    ``RouteData``, used to compute ``depth`` with ``routes.build_route`` and
    to identify reactants). Implemented by the service."""

    def publication_batches(self) -> Sequence[PublicationBatch]:
        """Every selected, non-retired for_publi batch (one per CORE_STEREO)."""
        ...

    def si_settings(self, core_stereo_id: str) -> dict | None:
        """The stored ``{"label", "procedure", "spectra"}`` of a variant, or None."""
        ...

    def spectra_of(self, core_stereo_id: str) -> Sequence[dict]:
        """Every recorded spectrum of the variant's ACTIVE batches:
        ``{"full_id", "spectrum_key", "data", "updated_at"}`` (``data`` as
        ``spectra.clean_spectrum`` stored it)."""
        ...

    def batch_ids_of(self, core_stereo_id: str) -> Sequence[str]:
        """Full IDs of every batch (active or not) of the variant, for
        replacing IDs written in a procedure by the label."""
        ...
