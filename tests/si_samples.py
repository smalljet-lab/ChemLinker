"""Hand-made supporting-information documents for the writer tests (Word,
LaTeX, schemes, export). Invented, textbook compounds only."""

from __future__ import annotations

from rdkit import Chem
from rdkit.Chem import rdDepictor

from compound_registry.route_model import Participant, Step, Text
from compound_registry.si_model import Document, Entry, Line, Missing, Run

CS1 = "ABC0001_01"      # acetophenone (no scheme: purchased)
CS2 = "ABC0002_01"      # 1-phenylethylamine, made from CS1


def molfile(smiles: str) -> str:
    mol = Chem.MolFromSmiles(smiles)
    rdDepictor.Compute2DCoords(mol)
    return Chem.MolToMolBlock(mol)


def participant(cs: str | None, smiles: str, name: str | None = None) -> Participant:
    return Participant(key=f"cs:{cs}" if cs else f"ik:{smiles}", molfile=molfile(smiles),
                       name=name, label=cs, core_stereo_id=cs)


def step_to(cs: str, smiles: str) -> Step:
    """Acetophenone + ammonia -> product, drawn as one step without runs."""
    return Step(product=participant(cs, smiles),
                reactants=(participant(CS1, "CC(=O)c1ccccc1"), participant(None, "N")),
                above=(Text("NaBH3CN (2 eq)", True),), below=(Text("MeOH"), Text("rt"),
                                                              Text("16 h")), runs=())


def entry(cs: str, position: int, label: str, heading: tuple[Run, ...], *,
          scheme: Step | None = None, procedure: tuple[tuple[Run, ...], ...] = (),
          lines: tuple[Line, ...] = (), missing: tuple[Missing, ...] = (),
          warnings: tuple[str, ...] = ()) -> Entry:
    return Entry(
        core_stereo_id=cs, full_id=cs + "_001", experiment_ref="1", experiment_code="ABC-00" + str(position),
        experiment_url=None, name=None, position=position, depth=position - 1, label=label,
        auto_label=label, label_custom=False, heading=heading, scheme=scheme,
        procedure_text=None, procedure_source=None, eln_procedure=None, procedure=procedure,
        lines=lines, spectra=(), spectra_custom=False, missing=missing, warnings=warnings)


def heading(name: str, cs: str, label: str) -> tuple[Run, ...]:
    return (Run(f"{name} ("), Run(label, bold=True, compound=cs), Run(")"))


def sample_document() -> Document:
    first = entry(
        CS1, 1, "S1", heading("Acetophenone", CS1, "S1"),
        procedure=((Run("Bought from a supplier & used as received."),),),
        lines=(Line("aspect", (Run("Aspect: colourless oil."),)),),
        missing=(Missing("yield", "Yield"),))
    second = entry(
        CS2, 2, "S2-rac", heading("1-Phenylethylamine", CS2, "S2-rac"),
        scheme=step_to(CS2, "CC(N)c1ccccc1"),
        procedure=((Run("Acetophenone ("), Run("S1", bold=True, compound=CS1),
                    Run(") (1.0 g, 8.3 mmol) and NH4OAc in MeOH (20 mL) were stirred at 25 % "
                        "of $50_{x}$ ~ ^ #1 {a}\\b.")),
                   (Run("Second paragraph."),)),
        lines=(
            Line("yield", (Run("Yield: 1.2 g, 76%."),)),
            Line("rf", (Run("R"), Run("f", sub=True), Run(": 0.25 (cyclohexane/EtOAc 80:20)."))),
            Line("nmr", (Run("1", sup=True), Run("H NMR (400 MHz, CDCl"), Run("3", sub=True),
                         Run(") "), Run("δ", italic=True),
                         Run(" 7.40 – 7.20 (m, 5H), 1.35 (d, "), Run("J", italic=True),
                         Run(" = 6.6 Hz, 3H)."))),
            Line("rotation", (Run("[α]"), Run("D", sub=True), Run("20", sup=True),
                              Run(" = +12.3 (c 1.00, CHCl3)."))),
            Line("ir", (Run("IR (ATR): ν"), Run("max", sub=True),
                        Run(" 2929, 1641 cm"), Run("−1", sup=True), Run(".")))))
    return Document(entries=(first, second), labels={CS1: "S1", CS2: "S2-rac"})
