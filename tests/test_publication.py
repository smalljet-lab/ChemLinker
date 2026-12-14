"""``publication.py``: validation, completeness and the neutral mass (pure functions)."""

from __future__ import annotations

import copy

import pytest
from chem_helpers import molblock

from compound_registry import protocol
from compound_registry.publication import clean_publication_data, completeness, neutral_mass


def full_data() -> dict:
    """A complete, valid PublicationData (a solid, so with a melting point)."""
    return {
        "hrms": {"method": "ESI", "ion": "M+H", "found": 123.4567},
        "rf": {"value": 0.35, "eluent": [{"solvent": "EtOAc", "ratio": 1}, {"solvent": "hexane", "ratio": 4}]},
        "ir": "2957, 1601 cm-1",
        "rotation": {"value": -12.5, "temperature": 20, "concentration": 1.0, "solvent": "CHCl3"},
        "appearance": {"state": "solid", "color": "white"},
        "melting_point": {"from": 101, "to": 103, "decomposes": False},
    }


def empty_data() -> dict:
    return {
        "hrms": {"method": None, "ion": None, "found": None},
        "rf": {"value": None, "eluent": []},
        "ir": None,
        "rotation": {"value": None, "temperature": None, "concentration": None, "solvent": None},
        "appearance": {"state": None, "color": None},
        "melting_point": {"from": None, "to": None, "decomposes": False},
    }


def bad(mutate, fragment: str) -> None:
    data = full_data()
    mutate(data)
    with pytest.raises(ValueError) as info:
        clean_publication_data(data)
    assert fragment in str(info.value)


# --------------------------------------------------------------------------- validation

def test_a_complete_object_is_accepted_and_idempotent():
    cleaned = clean_publication_data(full_data())
    assert cleaned["hrms"]["found"] == 123.4567
    assert clean_publication_data(cleaned) == cleaned
    assert clean_publication_data(empty_data()) == empty_data()


def test_input_is_not_modified():
    data = full_data()
    before = copy.deepcopy(data)
    clean_publication_data(data)
    assert data == before


def test_rounding():
    data = full_data()
    data["hrms"]["found"] = 123.456789
    data["rf"]["value"] = 0.3549
    data["rf"]["eluent"][0]["ratio"] = 1.005001
    data["rotation"].update(value=-12.3456, temperature=20.004, concentration=1.239)
    data["melting_point"].update({"from": 100.456, "to": 101.999})
    out = clean_publication_data(data)
    assert out["hrms"]["found"] == 123.4568
    assert out["rf"]["value"] == 0.35
    assert out["rf"]["eluent"][0]["ratio"] == 1.01
    assert out["rotation"] == {"value": -12.35, "temperature": 20.0, "concentration": 1.24,
                               "solvent": "CHCl3"}
    assert out["melting_point"] == {"from": 100.46, "to": 102.0, "decomposes": False}
    assert clean_publication_data(out) == out


def test_negative_zero_is_stored_as_zero():
    data = full_data()
    data["rotation"]["temperature"] = -0.001
    out = clean_publication_data(data)
    assert str(out["rotation"]["temperature"]) == "0.0"


def test_text_is_stripped_and_blank_becomes_null():
    data = full_data()
    data["ir"] = "  \n  "
    data["rotation"]["solvent"] = "   "
    data["rf"]["eluent"][0]["solvent"] = "  EtOAc "
    out = clean_publication_data(data)
    assert out["ir"] is None and out["rotation"]["solvent"] is None
    assert out["rf"]["eluent"][0]["solvent"] == "EtOAc"
    data = full_data()
    data["ir"] = " 2957,\r\n1601 cm-1\n"
    assert clean_publication_data(data)["ir"] == "2957,\n1601 cm-1"


def test_keys_are_required_and_unknown_keys_refused():
    for group in protocol.PUBLICATION_GROUPS:
        data = full_data()
        del data[group]
        with pytest.raises(ValueError, match=group):
            clean_publication_data(data)
    bad(lambda d: d.update(extra=1), "extra")
    bad(lambda d: d["hrms"].update(extra=1), "hrms")
    bad(lambda d: d["hrms"].pop("ion"), "hrms")
    bad(lambda d: d["melting_point"].pop("decomposes"), "melting_point")
    bad(lambda d: d["rf"]["eluent"][0].pop("ratio"), "rf.eluent[1]")
    for value in (None, [], "x", 3):
        with pytest.raises(ValueError):
            clean_publication_data(value)


def test_numbers_are_checked():
    bad(lambda d: d["hrms"].update(found=0), "hrms.found")
    bad(lambda d: d["hrms"].update(found=0.00001), "hrms.found")       # rounds to 0
    bad(lambda d: d["hrms"].update(found=protocol.MAX_MZ + 1), "hrms.found")
    bad(lambda d: d["hrms"].update(found=float("nan")), "hrms.found")
    bad(lambda d: d["hrms"].update(found=float("inf")), "hrms.found")
    bad(lambda d: d["hrms"].update(found="123"), "hrms.found")
    bad(lambda d: d["hrms"].update(found=True), "hrms.found")           # a bool is not a number
    bad(lambda d: d["rf"].update(value=0), "rf.value")
    bad(lambda d: d["rf"].update(value=1.01), "rf.value")
    bad(lambda d: d["rf"].update(value=True), "rf.value")
    bad(lambda d: d["rf"]["eluent"][0].update(ratio=0), "rf.eluent[1].ratio")
    bad(lambda d: d["rf"]["eluent"][0].update(ratio=1000.5), "rf.eluent[1].ratio")
    bad(lambda d: d["rotation"].update(value=protocol.MAX_ROTATION + 1), "rotation.value")
    bad(lambda d: d["rotation"].update(temperature=-101), "rotation.temperature")
    bad(lambda d: d["rotation"].update(temperature=201), "rotation.temperature")
    bad(lambda d: d["rotation"].update(concentration=0), "rotation.concentration")
    bad(lambda d: d["rotation"].update(concentration=100.5), "rotation.concentration")
    bad(lambda d: d["melting_point"].update({"from": -101}), "melting_point.from")
    bad(lambda d: d["melting_point"].update({"to": 601}), "melting_point.to")
    bad(lambda d: d["melting_point"].update({"from": 110, "to": 100}), "melting_point.to")


def test_limits_that_are_allowed():
    data = full_data()
    data["hrms"]["found"] = protocol.MAX_MZ
    data["rf"]["value"] = 1
    data["rf"]["eluent"][0]["ratio"] = 1000
    data["rotation"].update(value=-protocol.MAX_ROTATION, temperature=-100, concentration=100)
    data["melting_point"].update({"from": 600, "to": 600})
    assert clean_publication_data(data)["melting_point"] == {"from": 600.0, "to": 600.0,
                                                             "decomposes": False}
    data["melting_point"].update({"from": -100, "to": None})
    assert clean_publication_data(data)["melting_point"]["to"] is None


def test_choices_are_checked():
    bad(lambda d: d["hrms"].update(method="MALDI"), "hrms.method")
    bad(lambda d: d["hrms"].update(ion="M+2H"), "hrms.ion")
    bad(lambda d: d["appearance"].update(state="gas"), "appearance.state")
    bad(lambda d: d["appearance"].update(color="Blue"), "appearance.color")
    bad(lambda d: d["appearance"].update(state=3), "appearance.state")
    for method in protocol.HRMS_METHODS:
        data = full_data()
        data["hrms"]["method"] = method
        clean_publication_data(data)
    for ion in protocol.HRMS_ION_KEYS:
        data = full_data()
        data["hrms"]["ion"] = ion
        clean_publication_data(data)


def test_eluent_rules():
    bad(lambda d: d["rf"].update(eluent="EtOAc"), "rf.eluent")
    bad(lambda d: d["rf"].update(eluent=[{"solvent": "a", "ratio": 1}] * 4), "at most 3")
    bad(lambda d: d["rf"]["eluent"][1].update(solvent=" ETOAC "), "listed twice")
    bad(lambda d: d["rf"]["eluent"][1].update(solvent="  "), "must not be blank")
    bad(lambda d: d["rf"]["eluent"][1].update(solvent=None), "rf.eluent[2].solvent")
    bad(lambda d: d["rf"]["eluent"].append("x"), "rf.eluent[3]")
    data = full_data()
    data["rf"]["eluent"] = [{"solvent": "a", "ratio": None}, {"solvent": "b", "ratio": None},
                            {"solvent": "c", "ratio": 2}]
    assert len(clean_publication_data(data)["rf"]["eluent"]) == 3     # a missing ratio is allowed


def test_text_limits():
    bad(lambda d: d["rotation"].update(solvent="x" * (protocol.MAX_PUBLICATION_TEXT + 1)),
        "rotation.solvent")
    bad(lambda d: d["rotation"].update(solvent="CH\nCl3"), "rotation.solvent")
    bad(lambda d: d["rf"]["eluent"][0].update(solvent="a\tb"), "rf.eluent[1].solvent")
    bad(lambda d: d.update(ir="x" * (protocol.MAX_IR_TEXT + 1)), "ir")
    bad(lambda d: d.update(ir="a\x00b"), "ir")
    bad(lambda d: d.update(ir=5), "ir")
    data = full_data()
    data["ir"] = "x" * protocol.MAX_IR_TEXT
    data["rotation"]["solvent"] = "x" * protocol.MAX_PUBLICATION_TEXT
    clean_publication_data(data)


def test_decomposes_must_be_a_boolean():
    bad(lambda d: d["melting_point"].update(decomposes=None), "decomposes")
    bad(lambda d: d["melting_point"].update(decomposes=1), "decomposes")
    data = full_data()
    data["melting_point"]["decomposes"] = True
    assert clean_publication_data(data)["melting_point"]["decomposes"] is True


# --------------------------------------------------------------------------- completeness

def keys(result) -> list[str]:
    return [m["key"] for m in result["missing"]]


def test_everything_given_is_complete():
    result = completeness(clean_publication_data(full_data()), "chiral")
    assert result == {"complete": True, "missing": [],
                      "groups": {g: "ok" for g in protocol.PUBLICATION_GROUPS}}


def test_no_data_lists_every_key_but_the_ratio():
    result = completeness(None, "chiral")
    assert not result["complete"]
    assert keys(result) == [k for k in protocol.PUBLICATION_MISSING_LABELS if k != "rf.ratio"]
    assert set(result["groups"].values()) == {"missing"}
    for item in result["missing"]:
        assert item == {"key": item["key"], "group": item["key"].split(".")[0],
                        "label": protocol.PUBLICATION_MISSING_LABELS[item["key"]]}
    assert result["missing"][2] == {"key": "hrms.found", "group": "hrms", "label": "HRMS found m/z"}
    achiral = completeness(None, "achiral")
    assert achiral["groups"]["rotation"] == "not_required"
    assert not any(k.startswith("rotation") for k in keys(achiral))
    assert achiral["groups"]["melting_point"] == "missing" and "melting_point" in keys(achiral)


def test_empty_object_equals_no_data_except_for_what_it_cannot_know():
    assert completeness(empty_data(), "chiral") == completeness(None, "chiral")


@pytest.mark.parametrize("status", ["achiral", "racemic", "undefined", "mixture"])
def test_rotation_is_not_required_unless_chiral(status):
    data = full_data()
    data["rotation"] = empty_data()["rotation"]
    result = completeness(data, status)
    assert result["complete"] and result["groups"]["rotation"] == "not_required"
    result = completeness(data, "chiral")
    assert not result["complete"] and result["groups"]["rotation"] == "missing"
    assert keys(result) == ["rotation.value", "rotation.temperature", "rotation.concentration",
                            "rotation.solvent"]


def test_rotation_parts_are_listed_individually():
    data = full_data()
    data["rotation"].update(temperature=None, solvent=None)
    result = completeness(data, "chiral")
    assert keys(result) == ["rotation.temperature", "rotation.solvent"]
    assert result["groups"]["rotation"] == "missing"


def test_hrms_parts():
    data = full_data()
    data["hrms"].update(method=None, found=None)
    assert keys(completeness(data, "achiral")) == ["hrms.method", "hrms.found"]


@pytest.mark.parametrize("state,required", [
    ("crystalline solid", True), ("solid", True), ("powder", True), ("amorphous solid", False),
    ("foam", False), ("wax", False), ("gum", False), ("oil", False), ("thick oil", False),
    ("liquid", False), (None, True)])
def test_melting_point_depends_on_the_state(state, required):
    assert set(protocol.MP_REQUIRED_STATES) == {"crystalline solid", "solid", "powder"}
    data = full_data()
    data["appearance"]["state"] = state
    data["melting_point"] = {"from": None, "to": None, "decomposes": False}
    result = completeness(data, "achiral")
    if required:
        assert result["groups"]["melting_point"] == "missing" and "melting_point" in keys(result)
    else:
        assert result["groups"]["melting_point"] == "not_required"
        assert "melting_point" not in keys(result)
    if state is None:
        assert "appearance.state" in keys(result)
    data["melting_point"]["from"] = 50
    result = completeness(data, "achiral")
    assert "melting_point" not in keys(result)
    assert result["groups"]["melting_point"] == ("ok" if required else "not_required")


def test_melting_point_needs_only_from():
    data = full_data()
    data["melting_point"] = {"from": 90, "to": None, "decomposes": True}
    assert completeness(data, "achiral")["complete"]
    data["melting_point"] = {"from": None, "to": 90, "decomposes": False}
    assert not completeness(data, "achiral")["complete"]


def test_rf_rules():
    data = full_data()
    data["rf"] = {"value": 0.5, "eluent": []}
    assert keys(completeness(data, "achiral")) == ["rf.eluent"]
    data["rf"] = {"value": None, "eluent": [{"solvent": "EtOAc", "ratio": None}]}
    assert keys(completeness(data, "achiral")) == ["rf.value"]      # one solvent: no ratio needed
    data["rf"] = {"value": 0.5, "eluent": [{"solvent": "EtOAc", "ratio": 1},
                                           {"solvent": "hexane", "ratio": None}]}
    result = completeness(data, "achiral")
    assert keys(result) == ["rf.ratio"] and result["groups"]["rf"] == "missing"
    assert result["missing"][0]["label"] == "Rf eluent ratio"
    data["rf"]["eluent"][1]["ratio"] = 4
    assert completeness(data, "achiral")["complete"]


def test_missing_items_follow_the_label_order():
    data = empty_data()
    data["appearance"]["state"] = "oil"
    result = completeness(data, "chiral")
    order = list(protocol.PUBLICATION_MISSING_LABELS)
    assert keys(result) == [k for k in order if k not in ("rf.ratio", "appearance.state",
                                                          "melting_point")]
    assert completeness(data, "racemic")["groups"]["melting_point"] == "not_required"


def test_ir_and_appearance():
    data = full_data()
    data["ir"] = None
    data["appearance"]["color"] = None
    assert keys(completeness(data, "achiral")) == ["ir", "appearance.color"]


# --------------------------------------------------------------------------- neutral mass

def test_neutral_mass_of_a_simple_molecule():
    result = neutral_mass(molblock("CCO"))
    assert result == {"formula": "C2H6O", "monoisotopic_mass": 46.041865, "charge": 0,
                      "fragments": 1}


def test_neutral_mass_uses_the_largest_fragment_of_a_salt():
    result = neutral_mass(molblock("CC(=O)[O-].[Na+]"))
    assert result["fragments"] == 2
    assert result["formula"] == "C2H3O2"                 # no charge sign
    assert result["charge"] == -1
    assert result["monoisotopic_mass"] == 59.013853      # as RDKit gives it for the anion
    hydrochloride = neutral_mass(molblock("CCN.Cl"))
    assert hydrochloride["fragments"] == 2 and hydrochloride["formula"] == "C2H7N"
    assert hydrochloride["charge"] == 0 and hydrochloride["monoisotopic_mass"] == 45.057849


def test_neutral_mass_of_a_charged_species():
    result = neutral_mass(molblock("C[N+](C)(C)C"))
    assert result["formula"] == "C4H12N" and result["charge"] == 1 and result["fragments"] == 1
    assert result["monoisotopic_mass"] == 74.096426      # RDKit: electron mass already removed
    result = neutral_mass(molblock("[O-]C(=O)C(=O)[O-]"))
    assert result["charge"] == -2 and result["formula"] == "C2O4"


def test_neutral_mass_ties_pick_the_heavier_then_the_first_fragment():
    result = neutral_mass(molblock("CC.CCO"))            # 2 and 3 heavy atoms
    assert result["formula"] == "C2H6O"
    result = neutral_mass(molblock("CO.CS"))             # same heavy atoms: sulfur is heavier
    assert result["formula"] == "CH4S"


def test_neutral_mass_of_an_unreadable_molfile():
    for text in ("", "   ", "not a molfile", None, 5):
        assert neutral_mass(text) is None                # type: ignore[arg-type]
