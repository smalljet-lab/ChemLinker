"""Supporting information: the pure builder (si.py), the ion helpers of
publication.py and the NMR report parser.

A fake ``SiData`` holds invented compounds (textbook molecules, experiment
codes ABC-001...); nothing here reads a registry.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

from compound_registry import protocol, publication, si
from compound_registry.cdxml import render_route
from compound_registry.route_model import BatchRef, Route
from compound_registry.si_model import PublicationBatch, Run, plain

MINUS = "\u2212"
EN = "\u2013"


def molfile(smiles: str) -> str:
    return Chem.MolToMolBlock(Chem.MolFromSmiles(smiles))


BENZALDEHYDE = molfile("O=Cc1ccccc1")
AMINE = molfile("CC(N)c1ccccc1")
IMINE = molfile("CC(N=Cc1ccccc1)c1ccccc1")
BENZYL_BROMIDE = molfile("BrCc1ccccc1")
ACETOPHENONE = molfile("CC(=O)c1ccccc1")
CYCLOHEXANONE = molfile("O=C1CCCCC1")


def pub_data(**changes: Any) -> dict:
    data = {
        "hrms": {"method": None, "ion": None, "found": None},
        "rf": {"value": None, "eluent": []},
        "ir": None,
        "rotation": {"value": None, "temperature": None, "concentration": None, "solvent": None},
        "appearance": {"state": None, "color": None},
        "melting_point": {"from": None, "to": None, "decomposes": False},
    }
    for key, value in changes.items():
        data[key] = {**data[key], **value} if isinstance(value, dict) and key != "rf" else value
    return data


def comp(row: int, name: str | None, molfile_: str | None = None, eq: float | None = None,
         **extra: Any) -> dict:
    return {"row": row, "name": name, "formula": None, "molfile": molfile_,
            "actual": None, "planned": {"eq": eq} if eq is not None else None, **extra}


def spectrum(full_id: str, key: str, nucleus: str, report: str | None, *, at: str,
             doc: str | None = "a.mnova", html_: str | None = None, **data: Any) -> dict:
    body = {"nucleus": nucleus, "dimensions": 1, "title": key.split(" | ")[0], **data}
    if doc:
        body["mnova_file"] = doc
    if report is not None:
        body["report"] = report
    if html_ is not None:
        body["report_html"] = html_
    return {"full_id": full_id, "spectrum_key": key, "data": body, "updated_at": at}


class Fake:
    """An in-memory ``SiData``."""

    def __init__(self) -> None:
        self.pubs: list[PublicationBatch] = []
        self.refs: list[BatchRef] = []
        self.reactions: dict[str, dict] = {}
        self.molfiles: dict[str, str] = {}
        self.settings: dict[str, dict] = {}
        self.spectra: dict[str, list[dict]] = {}
        self.ids: dict[str, list[str]] = {}
        self.identity: dict[str, str] = {}

    def add(self, cs: str, exp: str, *, reaction: dict | None = None, mol: str = BENZALDEHYDE,
            isolated: float | None = 60.0, data: dict | None = None, missing: tuple = (),
            neutral: dict | None = None, name: str | None = None, mode: str = "abs",
            created: str | None = None, product_index: int = 1, selected: bool = True,
            batch: str = "001") -> str:
        full_id = f"{cs}_{batch}"
        code = f"ABC-{exp}"
        self.molfiles[cs] = mol
        self.identity[mol] = cs
        self.ids.setdefault(cs, []).append(full_id)
        self.refs.append(BatchRef(full_id, cs, exp, code, None, product_index, isolated, None))
        if reaction is not None:
            body = dict(reaction)
            if created is not None:
                body["details"] = {**(body.get("details") or {}), "created": created}
            self.reactions[exp] = body
        elif created is not None:
            self.reactions[exp] = {"reactants": [], "reagents": [], "solvents": [],
                                   "details": {"created": created}}
        if selected:
            self.pubs.append(PublicationBatch(
                full_id=full_id, core_stereo_id=cs, experiment_ref=exp, experiment_code=code,
                experiment_url=None, product_index=product_index, stereo_mode=mode, name=name,
                data=data, missing=missing, neutral=neutral, isolated=isolated))
        return full_id

    # -- SiData
    def batches_of(self, cs):
        return [b for b in self.refs if b.core_stereo_id == cs]

    def batches_in(self, exp):
        return [b for b in self.refs if b.experiment_ref == exp]

    def reaction(self, exp):
        return self.reactions.get(exp)

    def identify(self, mol):
        return self.identity.get(mol)

    def stereo_molfile(self, cs):
        return self.molfiles.get(cs)

    def limiting_choice(self, exp):
        return None

    def stereo_label(self, cs):
        return cs

    def publication_batches(self):
        return list(self.pubs)

    def si_settings(self, cs):
        return self.settings.get(cs)

    def spectra_of(self, cs):
        return list(self.spectra.get(cs, []))

    def batch_ids_of(self, cs):
        return list(self.ids.get(cs, []))


def one_entry(fake: Fake, cs: str = "000001_01"):
    document = si.build_document(fake)
    return next(e for e in document.entries if e.core_stereo_id == cs)


def lines(entry, key: str) -> list:
    return [line.para for line in entry.lines if line.key == key]


def text_of(entry, key: str) -> list[str]:
    return [plain(p) for p in lines(entry, key)]


# --------------------------------------------------------------------------- ordering and labels

def chain() -> Fake:
    """imine <- benzaldehyde + amine; amine <- acetophenone (two steps);
    benzyl bromide is bought (depth 0)."""
    f = Fake()
    f.add("000003_01", "003", mol=AMINE, reaction={"reactants": [comp(1, "acetophenone", ACETOPHENONE)]},
          created="2026-03-01T10:00:00+01:00")
    f.add("000004_01", "004", mol=IMINE, created="2026-03-02T10:00:00+01:00",
          reaction={"reactants": [comp(1, "benzaldehyde", BENZALDEHYDE), comp(2, "amine", AMINE)]})
    f.add("000001_01", "001", mol=BENZYL_BROMIDE, created="2026-01-01T10:00:00+01:00")
    f.add("000002_01", "002", mol=CYCLOHEXANONE, created="2026-01-01T09:00:00+00:00")
    f.add("000005_01", "005", mol=ACETOPHENONE)          # no reaction stored: depth 0
    return f


def test_order_is_depth_then_created_then_natural_cs():
    f = chain()
    doc = si.build_document(f)
    order = [(e.core_stereo_id, e.depth) for e in doc.entries]
    # depth 0: 000005 (no reaction). Depth 1 (one step from purchased or SI material): 000001 and
    # 000002 were created at the same moment (09:00Z) -> natural order; 000003 is later.
    # Depth 2: 000004 (made from 000003).
    assert order == [("000005_01", 0), ("000001_01", 1), ("000002_01", 1), ("000003_01", 1),
                     ("000004_01", 2)]
    assert [e.position for e in doc.entries] == [1, 2, 3, 4, 5]
    assert [e.label for e in doc.entries] == ["S1", "S2", "S3", "S4", "S5"]
    assert doc.labels["000005_01"] == "S1" and doc.labels["000004_01"] == "S5"


def test_created_decides_among_equal_depth_and_unknown_is_last():
    f = Fake()
    none = {"reactants": []}                                        # a reaction without a date
    f.add("000001_01", "001", reaction=none)
    f.add("000002_01", "002", created="2026-05-01T08:00:00+02:00")
    f.add("000003_01", "003", created="2026-04-30T23:00:00Z")      # earlier than 000002
    f.add("000010_01", "010", reaction=none)                        # unknown too: natural order
    f.add("000009_01", "009", reaction=none)
    doc = si.build_document(f)
    assert [e.core_stereo_id for e in doc.entries] == [
        "000003_01", "000002_01", "000001_01", "000009_01", "000010_01"]


def test_a_longer_path_wins_for_depth():
    f = Fake()
    f.add("000001_01", "001", mol=ACETOPHENONE)
    f.add("000002_01", "002", mol=AMINE, reaction={"reactants": [comp(1, "a", ACETOPHENONE)]})
    # product with two reactants: one made in 1 step, one bought -> depth 2
    f.add("000003_01", "003", mol=IMINE, reaction={
        "reactants": [comp(1, "b", BENZALDEHYDE), comp(2, "c", AMINE)]})
    doc = si.build_document(f)
    assert {e.core_stereo_id: e.depth for e in doc.entries} == {
        "000001_01": 0, "000002_01": 1, "000003_01": 2}


def test_unselected_batches_are_not_entries():
    f = Fake()
    f.add("000001_01", "001")
    f.add("000002_01", "002", selected=False)
    assert [e.core_stereo_id for e in si.build_document(f).entries] == ["000001_01"]


def test_labels_auto_rac_custom_and_duplicates():
    f = Fake()
    f.add("000001_01", "001", created="2026-01-01T00:00:00Z")
    f.add("000002_01", "002", created="2026-01-02T00:00:00Z", mode="rac")
    f.add("000003_01", "003", created="2026-01-03T00:00:00Z")
    f.add("000004_01", "004", created="2026-01-04T00:00:00Z")
    f.settings["000003_01"] = {"label": "7a", "procedure": None, "spectra": None}
    f.settings["000004_01"] = {"label": "S1", "procedure": None, "spectra": None}   # duplicate
    doc = si.build_document(f)
    by = {e.core_stereo_id: e for e in doc.entries}
    assert by["000002_01"].label == "S2-rac" and by["000002_01"].auto_label == "S2-rac"
    assert by["000003_01"].label == "7a" and by["000003_01"].auto_label == "S3"
    assert by["000003_01"].label_custom and not by["000001_01"].label_custom
    assert by["000004_01"].auto_label == "S4" and by["000004_01"].label == "S1"
    assert len(doc.warnings) == 1 and "S1" in doc.warnings[0]
    assert "000001_01" in doc.warnings[0] and "000004_01" in doc.warnings[0]
    assert doc.warnings[0] in by["000001_01"].warnings and doc.warnings[0] in by["000004_01"].warnings
    assert not by["000002_01"].warnings
    assert doc.labels["000003_01"] == "7a"


def test_heading_with_and_without_name():
    f = Fake()
    f.add("000001_01", "001", name="N-benzylidene-1-phenylethylamine", created="2026-01-01T00:00:00Z")
    f.add("000002_01", "002", created="2026-01-02T00:00:00Z")
    named, bare = si.build_document(f).entries
    assert named.heading == (Run("N-benzylidene-1-phenylethylamine ("),
                             Run("S1", bold=True, compound="000001_01"), Run(")"))
    assert plain(named.heading) == "N-benzylidene-1-phenylethylamine (S1)"
    assert bare.heading == (Run("S2", bold=True, compound="000002_01"),)
    assert named.name == "N-benzylidene-1-phenylethylamine" and bare.name is None


# --------------------------------------------------------------------------- data lines

def test_yield_line():
    f = Fake()
    f.add("000001_01", "001", isolated=76.0,
          reaction={"reactants": [], "products": [{"row": 1, "m": 1.20, "m_unit": "g"}]})
    e = one_entry(f)
    assert text_of(e, "yield") == ["Yield: 1.2 g, 76%."]
    assert all(m.key != "yield" for m in e.missing)

    f = Fake()                                     # no stored yield: the product row's one
    f.add("000001_01", "001", isolated=None, reaction={"reactants": [], "products": [
        {"row": 1, "m": 5, "m_unit": "mg", "yield_isolated": 8.5}]})
    assert text_of(one_entry(f), "yield") == ["Yield: 5 mg, 8.5%."]

    f = Fake()                                     # only a yield / only a mass / the right row
    f.add("000001_01", "001", isolated=33.25, reaction={"reactants": [], "products": [
        {"row": 1, "m": 99, "m_unit": "mg"}, {"row": 2, "m": 4.0, "m_unit": "mg"}]},
          product_index=2)
    assert text_of(one_entry(f), "yield") == ["Yield: 4 mg, 33.25%."]
    f = Fake()
    f.add("000001_01", "001", isolated=None, reaction={"reactants": [], "products": [
        {"row": 1, "m": 12.5, "m_unit": None}]})
    assert text_of(one_entry(f), "yield") == ["Yield: 12.5."]
    f = Fake()
    f.add("000001_01", "001", isolated=40.0)
    assert text_of(one_entry(f), "yield") == ["Yield: 40%."]

    f = Fake()                                     # neither: no line, missing yield
    f.add("000001_01", "001", isolated=None, reaction={"reactants": [], "products": [{"row": 1}]})
    e = one_entry(f)
    assert not lines(e, "yield") and "yield" in [m.key for m in e.missing]


def test_rf_line():
    f = Fake()
    f.add("000001_01", "001", data=pub_data(rf={"value": 0.25, "eluent": [
        {"solvent": "cyclohexane", "ratio": 80}, {"solvent": "EtOAc", "ratio": 20}]}))
    (para,) = lines(one_entry(f), "rf")
    assert plain(para) == "Rf: 0.25 (cyclohexane/EtOAc 80:20)."
    assert para == (Run("R", bold=True), Run("f", sub=True, bold=True), Run(":", bold=True),
                    Run(" 0.25 (cyclohexane/EtOAc 80:20)."))

    for eluent, expected in (
            ([{"solvent": "EtOAc", "ratio": None}], "Rf: 0.30 (EtOAc)."),
            ([{"solvent": "EtOAc", "ratio": 1.5}], "Rf: 0.30 (EtOAc)."),
            ([{"solvent": "hexane", "ratio": 4.5}, {"solvent": "EtOAc", "ratio": 1}],
             "Rf: 0.30 (hexane/EtOAc 4.5:1)."),
            ([{"solvent": "hexane", "ratio": None}, {"solvent": "EtOAc", "ratio": 1}],
             "Rf: 0.30 (hexane/EtOAc)."),
            ([], "Rf: 0.30.")):
        f = Fake()
        f.add("000001_01", "001", data=pub_data(rf={"value": 0.3, "eluent": eluent}))
        assert text_of(one_entry(f), "rf") == [expected]
    f = Fake()
    f.add("000001_01", "001", data=pub_data(rf={"value": None, "eluent": [{"solvent": "a", "ratio": 1}]}))
    assert not lines(one_entry(f), "rf")


def test_aspect_line():
    for appearance, expected in (({"state": "oil", "color": "yellow"}, ["Aspect: yellow oil."]),
                                 ({"state": "oil", "color": None}, ["Aspect: oil."]),
                                 ({"state": None, "color": "white"}, ["Aspect: white."]),
                                 ({"state": None, "color": None}, [])):
        f = Fake()
        f.add("000001_01", "001", data=pub_data(appearance=appearance))
        assert text_of(one_entry(f), "aspect") == expected


def test_melting_point_line():
    for mp, expected in (
            ({"from": 123, "to": 125, "decomposes": False}, "Mp: 123\u2013125 \u00b0C."),
            ({"from": 123, "to": None, "decomposes": False}, "Mp: 123 \u00b0C."),
            ({"from": 123.0, "to": 123.0, "decomposes": False}, "Mp: 123 \u00b0C."),
            ({"from": 88.5, "to": 90, "decomposes": True}, "Mp: 88.5\u201390 \u00b0C (decomp.)."),
            ({"from": 123, "to": None, "decomposes": True}, "Mp: 123 \u00b0C (decomp.)."),
            ({"from": -5, "to": 3, "decomposes": False}, f"Mp: {MINUS}5{EN}3 \u00b0C.")):
        f = Fake()
        f.add("000001_01", "001", data=pub_data(melting_point=mp))
        assert text_of(one_entry(f), "melting_point") == [expected]
    f = Fake()
    f.add("000001_01", "001", data=pub_data(melting_point={"from": None, "to": 10, "decomposes": True}))
    assert not lines(one_entry(f), "melting_point")


def test_rotation_line():
    f = Fake()
    f.add("000001_01", "001", data=pub_data(rotation={
        "value": 12.3, "temperature": 20, "concentration": 1.0, "solvent": "CHCl3"}))
    (para,) = lines(one_entry(f), "rotation")
    assert para == (Run("[\u03b1]", bold=True), Run("D", sub=True, bold=True), Run("20", sup=True, bold=True),
                    Run(" = +12.3 ("),
                    Run("c", italic=True), Run(" 1.00, CHCl"), Run("3", sub=True), Run(")."))
    assert plain(para) == "[\u03b1]D20 = +12.3 (c 1.00, CHCl3)."

    cases = (
        ({"value": -45.60, "temperature": 22.5, "concentration": 0.5, "solvent": "MeOH"},
         f"[\u03b1]D22.5 = {MINUS}45.6 (c 0.50, MeOH)."),
        ({"value": 8, "temperature": None, "concentration": 2, "solvent": None},
         "[\u03b1]D = +8 (c 2.00)."),
        ({"value": 8, "temperature": 20, "concentration": None, "solvent": "EtOH"},
         "[\u03b1]D20 = +8 (EtOH)."),
        ({"value": 0, "temperature": 20, "concentration": None, "solvent": None},
         "[\u03b1]D20 = +0."),
    )
    for rotation, expected in cases:
        f = Fake()
        f.add("000001_01", "001", data=pub_data(rotation=rotation))
        assert text_of(one_entry(f), "rotation") == [expected]
    f = Fake()
    f.add("000001_01", "001", data=pub_data(rotation={"value": None, "temperature": 20,
                                                      "concentration": 1, "solvent": "x"}))
    assert not lines(one_entry(f), "rotation")


def test_ir_line():
    f = Fake()
    f.add("000001_01", "001", data=pub_data(ir="2929, 1641, 1449, 644 cm-1"))
    (para,) = lines(one_entry(f), "ir")
    assert para == (Run("IR", bold=True), Run(" (ATR): \u03bd"), Run("max", sub=True), Run(" 2929, 1641, 1449, 644 cm"),
                    Run(MINUS + "1", sup=True), Run("."))
    assert plain(para) == "IR (ATR): \u03bdmax 2929, 1641, 1449, 644 cm\u22121."
    for stored in ("2929, 1641, 1449, 644", "2929, 1641, 1449, 644 cm\u22121", "2929, 1641, 1449, 644 CM-1",
                   "2929, 1641, 1449, 644 cm^-1", "2929, 1641, 1449, 644 cm<sup>-1</sup>",
                   "2929, 1641, 1449, 644 cm\u20131", "2929,\n1641,\n\n1449\n644,",
                   "2929, 1641, , 1449, 644,, cm-1", "\n2929\n1641\n1449\n644"):
        f = Fake()
        f.add("000001_01", "001", data=pub_data(ir=stored))
        assert text_of(one_entry(f), "ir") == ["IR (ATR): \u03bdmax 2929, 1641, 1449, 644 cm\u22121."], stored
    f = Fake()
    f.add("000001_01", "001", data=pub_data(ir=None))
    assert not lines(one_entry(f), "ir")


NEUTRAL = {"formula": "C7H7Br", "monoisotopic_mass": 169.973114, "charge": 0, "fragments": 1}


def test_hrms_line():
    amine = {"formula": "C8H11N", "monoisotopic_mass": 121.089149, "charge": 0, "fragments": 1}
    f = Fake()
    f.add("000001_01", "001", neutral=amine, data=pub_data(
        hrms={"method": "ESI", "ion": "M+H", "found": 122.0965}))
    (para,) = lines(one_entry(f), "hrms")
    assert para == (Run("HRMS:", bold=True), Run(" (ESI) "), Run("m/z", italic=True), Run(" [M + H]"), Run("+", sup=True),
                    Run(" calculated for C"), Run("8", sub=True), Run("H"), Run("12", sub=True),
                    Run("N"), Run("+", sup=True), Run(": 122.0964; found: 122.0965."))
    assert plain(para) == "HRMS: (ESI) m/z [M + H]+ calculated for C8H12N+: 122.0964; found: 122.0965."

    def hrms_text(ion: str, neutral=amine, found=100.0, method="APCI") -> str:
        f = Fake()
        f.add("000001_01", "001", neutral=neutral, data=pub_data(
            hrms={"method": method, "ion": ion, "found": found}))
        return text_of(one_entry(f), "hrms")[0]

    assert hrms_text("M-H") == (f"HRMS: (APCI) m/z [M {MINUS} H]{MINUS} calculated for C8H10N{MINUS}: "
                                "120.0819; found: 100.0000.")
    assert "[M + CH3COO]" + MINUS in hrms_text("M+CH3COO")
    assert "calculated for C10H14NO2" + MINUS in hrms_text("M+CH3COO")
    assert "[M]+\u00b7 calculated for C8H11N+\u00b7:" in hrms_text("M+.")
    assert "[M + Na]+ calculated for C8H11NNa+:" in hrms_text("M+Na")
    para = lines(one_entry_with_ion("M+CH3COO", amine), "hrms")[0]
    assert Run("3", sub=True) in para                       # digits of the ion label are subscripts
    assert Run("[M + CH") in para or Run(" [M + CH") in para


def one_entry_with_ion(ion: str, neutral: dict):
    f = Fake()
    f.add("000001_01", "001", neutral=neutral, data=pub_data(hrms={"method": "ESI", "ion": ion, "found": 5.0}))
    return one_entry(f)


def test_hrms_needs_method_ion_found_and_neutral():
    amine = {"formula": "C8H11N", "monoisotopic_mass": 121.089149, "charge": 0, "fragments": 1}
    for hrms, neutral in (({"method": None, "ion": "M+H", "found": 1.0}, amine),
                          ({"method": "ESI", "ion": None, "found": 1.0}, amine),
                          ({"method": "ESI", "ion": "M+H", "found": None}, amine),
                          ({"method": "ESI", "ion": "M+H", "found": 1.0}, None),
                          ({"method": "ESI", "ion": "M+H", "found": 1.0},
                           {**amine, "charge": 1})):
        f = Fake()
        f.add("000001_01", "001", neutral=neutral, data=pub_data(hrms=hrms))
        assert not lines(one_entry(f), "hrms")


def test_lines_are_in_contract_order():
    f = Fake()
    f.add("000001_01", "001", isolated=50, neutral={"formula": "C8H11N", "monoisotopic_mass": 121.089149,
                                                     "charge": 0, "fragments": 1},
          data=pub_data(hrms={"method": "ESI", "ion": "M+H", "found": 122.0965}, ir="1600",
                        rf={"value": 0.5, "eluent": []}, appearance={"state": "oil", "color": "white"},
                        melting_point={"from": 1, "to": None, "decomposes": False},
                        rotation={"value": 1, "temperature": None, "concentration": None, "solvent": None}),
          reaction={"reactants": [], "products": [{"row": 1, "m": 1, "m_unit": "g"}]})
    f.spectra["000001_01"] = [spectrum("000001_01_001", "x | 1H | 1D", "1H", "1H NMR.", at="2026-01-01"),
                              spectrum("000001_01_001", "y | 13C | 1D", "13C", "13C NMR.", at="2026-01-02")]
    keys = [line.key for line in one_entry(f).lines]
    assert keys == ["yield", "rf", "aspect", "melting_point", "rotation", "nmr", "nmr", "ir", "hrms"]
    assert set(keys) <= set(protocol.SI_LINE_KEYS)


# --------------------------------------------------------------------------- NMR

def test_report_runs_keeps_flags_drops_other_tags_and_decodes():
    html_ = ('<html><head><meta charset="utf-8"><title>Multiplet Report</title></head><body>'
             '<font style="font-size: 10pt"><sup>1</sup>H NMR (500 MHz, CDCl<sub>3</sub>) &delta;  '
             '7.40 (t, <i>J</i> = 1.9 Hz, 1H),  7.36 &ndash; 7.31 (m, 1H),  0.86 (s, 9H).</font>'
             '</body></html>')
    runs = si.report_runs(html_)
    assert runs == (Run("1", sup=True), Run("H NMR (500 MHz, CDCl"), Run("3", sub=True),
                    Run(") \u03b4 7.40 (t, "), Run("J", italic=True),
                    Run(" = 1.9 Hz, 1H), 7.36 \u2013 7.31 (m, 1H), 0.86 (s, 9H)."))
    assert plain(runs) == "1H NMR (500 MHz, CDCl3) \u03b4 7.40 (t, J = 1.9 Hz, 1H), 7.36 \u2013 7.31 (m, 1H), 0.86 (s, 9H)."


def test_report_runs_nested_tags_whitespace_and_full_stop():
    runs = si.report_runs("<p>13C NMR\n  (126 MHz,\tCDCl<b><sub>3</sub></b>)  <em>x<sup><i>2</i></sup></em> "
                          "&nbsp; 171.1, 60.4 <span class='q'>&amp;</span> a&lt;b</p>")
    assert plain(runs) == "13C NMR (126 MHz, CDCl3) x2 171.1, 60.4 & a<b."
    assert Run("3", bold=True, sub=True) in runs
    assert Run("x", italic=True) in runs
    assert Run("2", italic=True, sup=True) in runs
    # a report that ends with a full stop keeps exactly one
    assert plain(si.report_runs("<b>abc.</b>")) == "abc."
    assert si.report_runs("<b>abc.</b>") == (Run("abc.", bold=True),)
    # the full stop goes after the styled run's text, in its style
    assert si.report_runs("x <sup>1</sup>") == (Run("x "), Run("1.", sup=True))


def test_report_runs_falls_back_to_the_plain_report():
    assert si.report_runs(None, "1H NMR  (400 MHz) \u03b4 1.0") == (Run("1H NMR (400 MHz) \u03b4 1.0."),)
    assert si.report_runs("", "abc.") == (Run("abc."),)
    assert si.report_runs("<html><head><title>T</title></head><body></body></html>", "abc") == (Run("abc."),)
    assert si.report_runs("   ", None) == ()


def nmr_fixture() -> Fake:
    f = Fake()
    f.add("000001_01", "001", batch="001")
    return f


def spectra_for(f: Fake, *items: dict) -> None:
    f.spectra["000001_01"] = list(items)


def chosen(entry) -> list[tuple[str, str]]:
    return [(s.nucleus, s.spectrum_key.split(" | ")[0]) for s in entry.spectra if s.selected]


def test_nmr_default_is_latest_13c_with_its_document():
    f = nmr_fixture()
    fid = "000001_01_001"
    spectra_for(
        f,
        spectrum(fid, "p1 | 1H | 1D", "1H", "H old.", at="2026-01-01T10:00:00Z", doc="a.mnova"),
        spectrum(fid, "p2 | 1H | 1D", "1H", "H new.", at="2026-01-03T10:00:00Z", doc="b.mnova"),
        spectrum(fid, "p3 | 13C | 1D", "13C", "C old.", at="2026-01-02T10:00:00Z", doc="a.mnova"),
        spectrum(fid, "p4 | 13C | 1D", "13C", "C new.", at="2026-01-04T10:00:00Z", doc="b.mnova"),
        spectrum(fid, "p5 | 19F | 1D", "19F", "F.", at="2026-01-05T10:00:00Z", doc="b.mnova"),
        spectrum(fid, "p6 | 13C | 1D", "13C", "C other doc.", at="2026-01-06T10:00:00Z", doc="c.mnova",
                 crude=True),                                                # crude: never used
        spectrum(fid, "p7 | 1H | 2D", "1H", "HSQC.", at="2026-01-07T10:00:00Z", doc="b.mnova",
                 dimensions=2),                                              # not 1D
        spectrum(fid, "p8 | 1H | 1D", "1H", None, at="2026-01-08T10:00:00Z", doc="b.mnova"),   # no report
        spectrum(fid, "p9 | 31P | 1D", "31P", "P side.", at="2026-01-09T10:00:00Z", doc="b.mnova",
                 side_product=True),
        spectrum(fid, "pa | 1H | 1D", "1H", "H purif.", at="2026-01-10T10:00:00Z", doc="b.mnova",
                 purification=True))
    e = one_entry(f)
    # 13C of doc b (p4, newest), with every other usable spectrum of b: p2 (1H), p5 (19F)
    assert chosen(e) == [("19F", "p5"), ("13C", "p4"), ("1H", "p2")]       # newest first
    assert [s.default for s in e.spectra] == [s.selected for s in e.spectra]
    assert not e.spectra_custom
    assert [line.key for line in e.lines if line.key == "nmr"] == ["nmr", "nmr", "nmr"]
    assert text_of(e, "nmr") == ["H new.", "C new.", "F."]
    # the list: every usable 1D spectrum, newest first
    assert [s.spectrum_key.split(" | ")[0] for s in e.spectra] == ["p5", "p4", "p2", "p3", "p1"]
    assert all(m.key not in ("nmr.1H", "nmr.13C") for m in e.missing)


def test_nmr_default_without_13c_uses_the_newest_1h_and_its_document():
    f = nmr_fixture()
    fid = "000001_01_001"
    spectra_for(
        f,
        spectrum(fid, "p1 | 1H | 1D", "1H", "H a.", at="2026-01-01T10:00:00Z", doc="a.mnova"),
        spectrum(fid, "p2 | 1H | 1D", "1H", "H b.", at="2026-01-02T10:00:00Z", doc="b.mnova"),
        spectrum(fid, "p3 | 19F | 1D", "19F", "F a.", at="2026-01-03T10:00:00Z", doc="a.mnova"))
    e = one_entry(f)
    assert chosen(e) == [("1H", "p2")]
    assert text_of(e, "nmr") == ["H b."]
    assert "nmr.13C" in [m.key for m in e.missing] and "nmr.1H" not in [m.key for m in e.missing]


def test_nmr_default_ignores_spectra_of_other_batches_and_nothing_gives_no_lines():
    f = nmr_fixture()
    spectra_for(f, spectrum("000001_01_002", "p1 | 13C | 1D", "13C", "C.", at="2026-01-01"))
    e = one_entry(f)
    assert chosen(e) == [] and not lines(e, "nmr")
    assert [s.selected for s in e.spectra] == [False]            # still listed, not used
    assert {"nmr.1H", "nmr.13C"} <= {m.key for m in e.missing}
    f.spectra.clear()
    assert one_entry(f).spectra == ()


def test_nmr_without_a_document_uses_only_that_spectrum():
    f = nmr_fixture()
    fid = "000001_01_001"
    spectra_for(f, spectrum(fid, "p1 | 13C | 1D", "13C", "C.", at="2026-01-02", doc=None),
                spectrum(fid, "p2 | 1H | 1D", "1H", "H.", at="2026-01-01", doc=None))
    assert chosen(one_entry(f)) == [("13C", "p1")]


def test_nmr_ordering_of_lines():
    f = nmr_fixture()
    fid = "000001_01_001"
    spectra_for(
        f,
        spectrum(fid, "p1 | 15N | 1D", "15N", "N.", at="2026-01-01"),
        spectrum(fid, "p2 | 31P | 1D", "31P", "P.", at="2026-01-01"),
        spectrum(fid, "p3 | 13C | 1D", "13C", "C.", at="2026-01-01"),
        spectrum(fid, "p4 | 11B | 1D", "11B", "B.", at="2026-01-01"),
        spectrum(fid, "p5 | 19F | 1D", "19F", "F.", at="2026-01-01"),
        spectrum(fid, "p6 | 1H | 1D", "1H", "H new.", at="2026-01-03"),
        spectrum(fid, "p7 | 1H | 1D", "1H", "H old.", at="2026-01-02"))
    assert text_of(one_entry(f), "nmr") == ["H new.", "H old.", "C.", "F.", "P.", "B.", "N."]


def test_nmr_custom_choice_replaces_the_default_and_skips_stale_refs():
    f = nmr_fixture()
    f.add("000001_01", "009", batch="002", selected=False)          # a second batch of the variant
    fid, other = "000001_01_001", "000001_01_002"
    spectra_for(
        f,
        spectrum(fid, "p1 | 1H | 1D", "1H", "H sel.", at="2026-01-01"),
        spectrum(fid, "p2 | 13C | 1D", "13C", "C sel.", at="2026-01-02"),
        spectrum(other, "q1 | 19F | 1D", "19F", "F other batch.", at="2026-01-03"))
    f.settings["000001_01"] = {"label": None, "procedure": None, "spectra": [
        {"full_id": other, "spectrum_key": "q1 | 19F | 1D"},
        {"full_id": fid, "spectrum_key": "gone | 1H | 1D"},
        {"full_id": fid, "spectrum_key": "p1 | 1H | 1D"}]}
    e = one_entry(f)
    assert e.spectra_custom
    assert text_of(e, "nmr") == ["H sel.", "F other batch."]
    assert [(s.spectrum_key.split(" | ")[0], s.selected, s.default) for s in e.spectra] == [
        ("q1", True, False), ("p2", False, True), ("p1", True, True)]
    assert len(e.warnings) == 1 and "gone | 1H | 1D" in e.warnings[0]
    # an empty custom list means: no NMR at all
    f.settings["000001_01"]["spectra"] = []
    e = one_entry(f)
    assert e.spectra_custom and not lines(e, "nmr") and not e.warnings


def test_nmr_line_uses_report_html_when_stored():
    f = nmr_fixture()
    spectra_for(f, spectrum("000001_01_001", "p1 | 13C | 1D", "13C", "13C NMR (CDCl3) 1.0",
                            at="2026-01-01", html_="<sup>13</sup>C NMR (CDCl<sub>3</sub>) 1.0"))
    (para,) = lines(one_entry(f), "nmr")
    assert para == (Run("13", sup=True, bold=True), Run("C NMR", bold=True), Run(" (CDCl"), Run("3", sub=True),
                    Run(") 1.0."))



def test_the_name_of_each_analysis_is_bold():
    f = Fake()
    f.add("000001_01", "001", isolated=40.0, data=pub_data(
        appearance={"state": "oil", "color": "yellow"},
        melting_point={"from": 123, "to": None, "decomposes": False}))
    e = one_entry(f)
    assert lines(e, "yield") == [(Run("Yield:", bold=True), Run(" 40%."))]
    assert lines(e, "aspect") == [(Run("Aspect:", bold=True), Run(" yellow oil."))]
    assert lines(e, "melting_point") == [(Run("Mp:", bold=True), Run(" 123 \u00b0C."))]


def test_bold_name_of_nmr_reports():
    assert si.bold_name("nmr", (Run("1H NMR (400 MHz, CDCl3) \u03b4 7.26."),)) == (
        Run("1H NMR", bold=True), Run(" (400 MHz, CDCl3) \u03b4 7.26."))
    assert si.bold_name("nmr", (Run("13C{1H} NMR: \u03b4 128.0."),)) == (
        Run("13C{1H} NMR", bold=True), Run(": \u03b4 128.0."))
    assert si.bold_name("nmr", (Run("\u03b4 7.26 (s, 1H, NMR)."),)) == (Run("\u03b4 7.26 (s, 1H, NMR)."),)
    assert si.bold_name("nmr", (Run("(CDCl3) NMR 1.0."),)) == (Run("(CDCl3) NMR 1.0."),)
    assert si.bold_name("yield", (Run("no colon."),)) == (Run("no colon."),)


# --------------------------------------------------------------------------- procedure

def test_procedure_eln_text_paragraphs_and_custom_text():
    eln = "Benzaldehyde (1 g) was stirred in\nMeCN for 2 h.\n\n\nThe mixture was filtered.\r\n \r\nDone."
    f = Fake()
    f.add("000001_01", "001", reaction={"reactants": [], "details": {"procedure": eln}})
    e = one_entry(f)
    assert e.procedure_source == "eln" and e.procedure_text == eln and e.eln_procedure == eln
    assert [plain(p) for p in e.procedure] == [
        "Benzaldehyde (1 g) was stirred in MeCN for 2 h.", "The mixture was filtered.", "Done."]
    assert "procedure" not in [m.key for m in e.missing]

    f.settings["000001_01"] = {"label": None, "procedure": "My own text.\n\nSecond.", "spectra": None}
    e = one_entry(f)
    assert e.procedure_source == "custom" and e.procedure_text == "My own text.\n\nSecond."
    assert e.eln_procedure == eln
    assert [plain(p) for p in e.procedure] == ["My own text.", "Second."]


def test_procedure_missing():
    f = Fake()
    f.add("000001_01", "001", reaction={"reactants": [], "details": {"procedure": "  \n "}})
    e = one_entry(f)
    assert e.procedure_text is None and e.procedure_source is None and e.eln_procedure is None
    assert e.procedure == () and "procedure" in [m.key for m in e.missing]


def test_procedure_replaces_ids_of_si_entries_by_bold_labels():
    f = Fake()
    f.add("000001_01", "001", created="2026-01-01T00:00:00Z")
    f.add("000002_01", "002", created="2026-01-02T00:00:00Z", reaction={
        "reactants": [], "details": {"procedure": (
            "From 000001_01 (1 g) and batch 000001_01_001; 000001_01_002 too, not 000001_01_0019 "
            "nor x000001_01 nor 000003_01. 000002_01.")}})
    f.add("000001_01", "009", batch="002", selected=False)          # a second batch of 000001_01
    doc = si.build_document(f)
    e = doc.entries[1]
    (para,) = e.procedure
    s1 = Run("S1", bold=True, compound="000001_01")
    assert para == (Run("From "), s1, Run(" (1 g) and batch "), s1, Run("; "), s1,
                    Run(" too, not 000001_01_0019 nor x000001_01 nor 000003_01. "),
                    Run("S2", bold=True, compound="000002_01"), Run("."))


def test_procedure_uses_custom_labels():
    f = Fake()
    f.add("000001_01", "001", created="2026-01-01T00:00:00Z", reaction={
        "reactants": [], "details": {"procedure": "Compound 000001_01 was made."}})
    f.settings["000001_01"] = {"label": "3a", "procedure": None, "spectra": None}
    assert one_entry(f).procedure == ((Run("Compound "), Run("3a", bold=True, compound="000001_01"),
                                       Run(" was made.")),)


# --------------------------------------------------------------------------- scheme

def scheme_fake() -> Fake:
    f = Fake()
    f.add("000001_01", "001", mol=AMINE)
    f.add("000002_01", "002", mol=IMINE, created="2026-01-02T00:00:00Z", reaction={
        "reactants": [comp(1, "benzaldehyde", BENZALDEHYDE, eq=1.0),
                      comp(2, "1-phenylethylamine", AMINE, eq=1.1)],
        "reagents": [{"row": 1, "name": "K2CO3", "formula": None, "actual": None, "planned": {"eq": 2.0}},
                     {"row": 2, "name": "Molecular sieves", "formula": "x", "actual": {"eq": 0.5}, "planned": None},
                     {"row": 3, "name": None, "formula": "MgSO4", "actual": None, "planned": None},
                     {"row": 4, "name": None, "formula": None, "actual": None, "planned": None}],
        "solvents": [{"name": "CH2Cl2", "volume": 1, "unit": "ml"}, {"name": "toluene"}, {"name": " "}],
        "temperature": "40", "details": {"duration": "16"},
        "products": [{"row": 1, "m": 1.2, "m_unit": "g"}]})
    return f


def test_scheme_step():
    doc = si.build_document(scheme_fake())
    step = doc.entries[1].scheme
    assert step is not None and step.runs == ()
    labels = [p.label for p in step.reactants]
    assert labels == [None, "S1"]                                  # amine is an SI entry
    assert [p.key.split(":")[0] for p in step.reactants] == ["ik", "cs"]
    assert step.reactants[1].core_stereo_id == "000001_01" and step.reactants[1].molfile == AMINE
    assert step.reactants[0].name == "benzaldehyde"
    assert step.product.label == "S2" and step.product.core_stereo_id == "000002_01"
    assert step.product.molfile == IMINE
    assert [(t.text, t.formula) for t in step.above] == [
        ("K2CO3 (2 eq)", True), ("Molecular sieves (0.5 eq)", False), ("MgSO4", True)]
    assert [(t.text, t.formula) for t in step.below] == [
        ("CH2Cl2", True), ("toluene", False), ("40 \u00b0C", False), ("16 h", False)]
    assert doc.entries[0].scheme is None
    assert "reaction" in [m.key for m in doc.entries[0].missing]
    assert "reaction" not in [m.key for m in doc.entries[1].missing]


def test_scheme_temperature_and_duration_variants():
    def below(temperature, duration):
        f = Fake()
        f.add("000001_01", "001", reaction={"reactants": [], "temperature": temperature,
                                            "details": {"duration": duration}})
        return [t.text for t in one_entry(f).scheme.below]

    assert below("rt", "2.5") == ["rt", "2.5 h"]
    assert below("-78", "overnight") == ["-78 \u00b0C", "overnight"]
    assert below("0 to rt", "3 h") == ["0 to rt", "3 h"]
    assert below(None, None) == []


def test_scheme_renders_with_cdxml_without_runs():
    step = si.build_document(scheme_fake()).entries[1].scheme
    text = render_route(Route(target=step.product, steps=(step,)))
    root = ET.fromstring(text.split("?>", 1)[-1].split("<!DOCTYPE", 1)[-1].split(">", 1)[-1]
                         if text.startswith("<?xml") and "<!DOCTYPE" in text else text)
    assert root.tag == "CDXML"
    assert text.count("<fragment") == 3
    assert "S1" in text and "S2" in text and "40 \u00b0C" in text


def test_scheme_with_a_step_of_no_reactants_still_renders():
    f = Fake()
    f.add("000001_01", "001", reaction={"reactants": [], "reagents": [], "solvents": []})
    step = one_entry(f).scheme
    assert step is not None and step.reactants == ()
    render_route(Route(target=step.product, steps=(step,)))


# --------------------------------------------------------------------------- missing, json

def test_missing_lists_si_keys_then_publication_keys():
    f = Fake()
    f.add("000001_01", "001", isolated=None, missing=(
        {"key": "hrms.found", "group": "hrms", "label": "HRMS found m/z"},
        {"key": "ir", "group": "ir", "label": "IR peaks"}))
    e = one_entry(f)
    assert [(m.key, m.label) for m in e.missing] == [
        ("reaction", "Reaction (not stored)"), ("procedure", "Procedure"), ("yield", "Yield"),
        ("nmr.1H", "1H NMR"), ("nmr.13C", "13C NMR"),
        ("hrms.found", "HRMS found m/z"), ("ir", "IR peaks")]
    assert [m.key for m in e.missing][:5] == list(protocol.SI_MISSING_LABELS)


def test_complete_entry_has_nothing_missing():
    f = Fake()
    f.add("000001_01", "001", reaction={"reactants": [], "products": [{"row": 1, "m": 1, "m_unit": "g"}],
                                        "details": {"procedure": "Text."}})
    f.spectra["000001_01"] = [spectrum("000001_01_001", "a | 13C | 1D", "13C", "C.", at="2026-01-02"),
                              spectrum("000001_01_001", "b | 1H | 1D", "1H", "H.", at="2026-01-01")]
    assert one_entry(f).missing == ()


def test_entry_json_follows_the_protocol_shape():
    f = scheme_fake()
    f.settings["000002_01"] = {"label": "2b", "procedure": None, "spectra": None}
    f.spectra["000002_01"] = [spectrum("000002_01_001", "a | 1H | 1D", "1H", "H NMR.", at="2026-01-01",
                                       title="user.011.1.fid")]
    f.pubs[1] = PublicationBatch(**{**f.pubs[1].__dict__, "data": pub_data(
        appearance={"state": "oil", "color": "yellow"})})
    entry = si.build_document(f).entries[1]
    doc = si.entry_json(entry)
    assert set(doc) == {"core_stereo_id", "id", "experiment_ref", "experiment_code", "experiment_url",
                        "name", "position", "depth", "label", "auto_label", "label_custom",
                        "procedure", "procedure_source", "eln_procedure", "spectra", "spectra_custom",
                        "lines", "scheme", "missing", "warnings"}
    assert doc["id"] == "000002_01_001" and doc["position"] == 2 and doc["depth"] == 1
    assert doc["label"] == "2b" and doc["auto_label"] == "S2" and doc["label_custom"] is True
    assert doc["scheme"] is True and doc["procedure_source"] is None
    assert doc["lines"] == [{"key": "yield", "text": "Yield: 1.2 g, 60%."},
                            {"key": "aspect", "text": "Aspect: yellow oil."},
                            {"key": "nmr", "text": "H NMR."}]
    assert doc["spectra"] == [{"full_id": "000002_01_001", "spectrum_key": "a | 1H | 1D", "nucleus": "1H",
                               "title": "user.011.1.fid", "mnova_file": "a.mnova",
                               "updated_at": "2026-01-01", "selected": True, "default": True}]
    assert {"key": "procedure", "label": "Procedure"} in doc["missing"]


def test_an_empty_registry_gives_an_empty_document():
    doc = si.build_document(Fake())
    assert doc.entries == () and doc.labels == {} and doc.warnings == ()


# --------------------------------------------------------------------------- ions (publication.py)

def exact(smiles: str) -> float:
    return rdMolDescriptors.CalcExactMolWt(Chem.MolFromSmiles(smiles))


AMINE_NEUTRAL = publication.neutral_mass(AMINE)


@pytest.mark.parametrize("key,ion_smiles,formula", [
    ("M+H", "CC([NH3+])c1ccccc1", "C8H12N"),
    ("M+Na", "CC(N)c1ccccc1.[Na+]", "C8H11NNa"),
    ("M+K", "CC(N)c1ccccc1.[K+]", "C8H11KN"),
    ("M+NH4", "CC(N)c1ccccc1.[NH4+]", "C8H15N2"),
    ("M-H", "CC([NH-])c1ccccc1", "C8H10N"),
    ("M+Cl", "CC(N)c1ccccc1.[Cl-]", "C8H11ClN"),
    ("M+HCOO", "CC(N)c1ccccc1.[O-]C=O", "C9H12NO2"),
    ("M+CH3COO", "CC(N)c1ccccc1.CC(=O)[O-]", "C10H14NO2"),
])
def test_ion_mz_and_formula_match_rdkit(key, ion_smiles, formula):
    assert AMINE_NEUTRAL["formula"] == "C8H11N"
    assert publication.ion_formula("C8H11N", key) == formula
    assert publication.ion_mz(AMINE_NEUTRAL, key) == pytest.approx(exact(ion_smiles), abs=2e-5)


def test_ion_radicals_and_removal():
    assert publication.ion_mz(AMINE_NEUTRAL, "M+.") == pytest.approx(
        exact("CC(N)c1ccccc1") - protocol.ELECTRON_MASS, abs=1e-6)
    assert publication.ion_mz(AMINE_NEUTRAL, "M-.") == pytest.approx(
        exact("CC(N)c1ccccc1") + protocol.ELECTRON_MASS, abs=1e-6)
    assert publication.ion_formula("C8H11N", "M+.") == "C8H11N"


def test_ion_helpers_return_none_when_they_cannot_compute():
    assert publication.ion_formula("C8H11N", "M+X") is None
    assert publication.ion_formula("", "M+H") is None
    assert publication.ion_formula("C8H11N+", "M+H") is None
    assert publication.ion_formula("(CH3)2", "M+H") is None
    assert publication.ion_formula("C8", "M-H") is None             # no hydrogen to remove
    assert publication.ion_formula("CCl", "M+H") == "CHCl"
    assert publication.ion_formula("BrCl", "M+Na") == "BrClNa"      # no carbon: alphabetical
    assert publication.ion_formula(None, "M+H") is None             # type: ignore[arg-type]
    assert publication.ion_mz(None, "M+H") is None
    assert publication.ion_mz({**AMINE_NEUTRAL, "charge": 1}, "M+H") is None
    assert publication.ion_mz({"formula": "C8H11N+", "monoisotopic_mass": 1.0, "charge": 0}, "M+H") is None
    assert publication.ion_mz(AMINE_NEUTRAL, "nope") is None


def test_formula_solvents_get_subscripts_in_rf_and_rotation():
    f = Fake()
    f.add("000001_01", "001", data=pub_data(rf={"value": 0.3, "eluent": [
        {"solvent": "pentane", "ratio": 9}, {"solvent": "Et2O", "ratio": 1}]}))
    (para,) = lines(one_entry(f), "rf")
    assert plain(para) == "Rf: 0.30 (pentane/Et2O 9:1)."
    assert Run("2", sub=True) in para


def test_experiment_code_of_an_entry_becomes_its_label_in_procedures():
    f = Fake()
    f.add("000001_01", "001")
    f.add("000002_01", "002", mol=ACETOPHENONE, reaction={
        "reactants": [], "reagents": [], "solvents": [],
        "details": {"procedure": "A solution of ABC-001 (1 eq) and ABC-0010 in THF; see ABC-009."}})
    doc = si.build_document(f)
    entry = next(e for e in doc.entries if e.core_stereo_id == "000002_01")
    label = doc.labels["000001_01"]
    (para,) = entry.procedure
    assert Run(label, bold=True, compound="000001_01") in para
    assert plain(para) == f"A solution of {label} (1 eq) and ABC-0010 in THF; see ABC-009."
