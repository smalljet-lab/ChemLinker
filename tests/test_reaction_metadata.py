"""The full metadata of a stored reaction (protocol.py, "Reactions"): products,
the experiment's details, the extra columns of reactants and reagents, the
SMILES the host derives, and the SQL views ``reaction_overview`` /
``reaction_components`` of the registry file.

All data is invented (experiments of tests/data/reactions_example.json).
"""

from __future__ import annotations

import copy
import json
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest
from rdkit import Chem

from compound_registry import host, protocol, sqlite_repo
from compound_registry.errors import RegistryError
from compound_registry.host import HomeChoice
from compound_registry.reaction_data import smiles_of_molfile, with_smiles
from compound_registry.service import RegistryService, clean_reaction
from compound_registry.sqlite_repo import SqliteRepository
from conftest import example_data

DATA = example_data()
ABC006 = DATA["experiments"]["ABC-006"]          # product 2 registered, product 1 not
REF6 = ABC006["experiment_ref"]
BATCH6 = next(b for b in DATA["batches"] if b["experiment_code"] == "ABC-006")


def molfile(smiles: str) -> str:
    return Chem.MolToMolBlock(Chem.MolFromSmiles(smiles))


def product(row: int, **values) -> dict:
    out = {key: None for key in protocol.PRODUCT_KEYS}
    out["row"] = row
    out.update(values)
    return out


def details(**values) -> dict:
    out = {key: None for key in protocol.DETAILS_KEYS}
    out.update(values)
    return out


SAFETY = {"overnight": True, "reflux": False, "heating_stirring": None, "vacuum_pump": False,
          "cryostat": False, "gas_pressure": None, "gas_pressure_unit": None, "room": "B 101", "hood": "3",
          "electrical_other": None, "special_risks": "Flammable.\nKeep away from heat.",
          "how_to_quench": None, "notes": None}


def full_reaction() -> dict:
    """ABC-006 as the new extension sends it: every new key filled somewhere."""
    r = copy.deepcopy(ABC006["reaction"])
    first = r["reactants"][0]
    first.update({"eln_smiles": "c1ccccc1", "mw": 78.11, "concentration": 2.0,
                  "concentration_unit": "M", "density": 0.876, "comment": "dried",
                  "remaining_percent": 40.0, "container": "500 g / 470 g - Room 1, shelf A",
                  "container_code": "10000001", "chemical_ref": "777",
                  "hazard_codes": "GHS02,GHS07", "h_statements": "225-319",
                  "p_statements": "210-305+351+338"})
    r["products"] = [
        product(1, name="Side product", formula="C2H6O", molfile=molfile("CCO"),
                eln_smiles="CCO", mw=46.07, eq=1.0, n=1.5, n_unit="mmol", m=12.0,
                m_unit="mg", grade=95.0, yield_isolated=10.0, comment="discarded"),
        product(2, name="Main product", molfile=BATCH6["molfile"], eq=1.0, n=1.5,
                n_unit="mmol", m=250.0, m_unit="mg", yield_isolated=76.2, lot_no="L-1"),
    ]
    r["details"] = details(
        title="Reduction, second run", carried_out_by="A. Example",
        created="2026-11-18T18:48:23+01:00", lab_journal="ABC", project="Demo project",
        reaction_type="Chemical reaction", reaction_status="completed",
        document_status="open", duration="1.5", pressure="1", pressure_unit="bar",
        gas="Ar", product_retained=True,
        procedure="Step one.\nStep two:\tstir.", observation="Colourless oil.",
        theoretical_background=None, safety=copy.deepcopy(SAFETY))
    return r


def views(home: Path, name: str, where: str = "", args: tuple = ()) -> list[dict]:
    uri = (home / "registry.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(f"SELECT * FROM {name} {where}", args)]


# --------------------------------------------------------------------------- reader

def test_full_reaction_is_accepted_and_kept():
    r = full_reaction()
    clean = clean_reaction(r)
    assert clean["products"] == r["products"]
    assert clean["details"] == r["details"]
    assert clean["reactants"][0]["container_code"] == "10000001"
    assert clean["reactants"][1]["mw"] is None          # optional keys completed with null


def test_old_shape_is_completed():
    clean = clean_reaction(ABC006["reaction"])
    assert clean["products"] == [] and clean["details"] is None
    assert set(clean["reactants"][0]) == set(protocol.COMPONENT_KEYS)
    assert set(clean) == set(protocol.REACTION_KEYS)


def test_long_texts_keep_line_breaks_and_one_line_texts_do_not():
    r = full_reaction()
    r["details"]["procedure"] = "  a\r\nb\rc\td  "
    assert clean_reaction(r)["details"]["procedure"] == "a\nb\nc\td"
    r["details"]["title"] = "a\nb"
    with pytest.raises(RegistryError) as info:
        clean_reaction(r)
    assert info.value.code == "invalid_argument" and "details.title" in info.value.message


@pytest.mark.parametrize("change, where", [
    (lambda r: r["details"].update(created="2026-11-18 18:48"), "details.created"),
    (lambda r: r["details"].update(created="2026-11-18T18:48:23Z"), "details.created"),
    (lambda r: r["details"].update(created="2026-13-18T18:48:23+01:00"), "details.created"),
    (lambda r: r["details"].pop("gas"), "details"),
    (lambda r: r["details"].update(extra=1), "details"),
    (lambda r: r["details"].update(product_retained="yes"), "details.product_retained"),
    (lambda r: r["details"]["safety"].update(reflux=1), "details.safety.reflux"),
    (lambda r: r["details"]["safety"].update(notes="x" * (protocol.MAX_REACTION_LONG_TEXT + 1)),
     "details.safety.notes"),
    (lambda r: r["details"].update(procedure="a\x00b"), "details.procedure"),
    (lambda r: r["products"][0].update(row=0), "products[0].row"),
    (lambda r: r["products"][0].update(grade=-1), "products[0].grade"),
    (lambda r: r["products"][0].update(lot_no=5), "products[0].lot_no"),
    (lambda r: r["products"][0].update(smiles="CCO"), "products[0]"),       # derived: not accepted
    (lambda r: r["reactants"][0].update(smiles="CCO"), "reactants[0]"),
    (lambda r: r.update(reaction_smiles="CCO>>CC"), "reaction"),
    (lambda r: r["reactants"][0].update(density="0.8"), "reactants[0].density"),
    (lambda r: r.update(products=[product(1)] * (protocol.MAX_REACTION_ROWS + 1)), "products"),
])
def test_bad_values_are_refused(change, where):
    r = full_reaction()
    change(r)
    with pytest.raises(RegistryError) as info:
        clean_reaction(r)
    assert info.value.code == "invalid_argument"
    assert f"'reaction.{where}" in info.value.message or f"'{where}" in info.value.message, \
        info.value.message


def test_details_may_be_null_and_safety_too():
    r = full_reaction()
    r["details"]["safety"] = None
    assert clean_reaction(r)["details"]["safety"] is None
    r["details"] = None
    assert clean_reaction(r)["details"] is None


# --------------------------------------------------------------------------- derived SMILES

def test_smiles_are_derived_from_the_molfiles():
    stored = with_smiles(clean_reaction(full_reaction()))
    reactant_smiles = [c["smiles"] for c in stored["reactants"]]
    assert all(reactant_smiles)
    assert stored["products"][0]["smiles"] == "CCO"
    assert stored["products"][1]["smiles"] == smiles_of_molfile(BATCH6["molfile"])
    reagents = [c["smiles"] for c in stored["reagents"] if c["smiles"]]
    assert stored["reaction_smiles"] == ">".join([
        ".".join(reactant_smiles), ".".join(reagents),
        ".".join(p["smiles"] for p in stored["products"])])
    # deterministic, and the input is not changed
    assert with_smiles(clean_reaction(full_reaction())) == stored
    assert "smiles" not in full_reaction()["products"][0]


def test_without_a_molfile_there_is_no_smiles_and_no_reaction_smiles():
    r = full_reaction()
    r["products"][0]["molfile"] = None
    stored = with_smiles(clean_reaction(r))
    assert stored["products"][0]["smiles"] is None
    assert stored["reaction_smiles"] is None
    assert smiles_of_molfile("not a molfile") is None and smiles_of_molfile(None) is None


def test_an_old_reaction_without_products_has_no_reaction_smiles_with_products_missing():
    stored = with_smiles(clean_reaction(ABC006["reaction"]))
    assert stored["reaction_smiles"] is not None and stored["reaction_smiles"].endswith(">")


# --------------------------------------------------------------------------- storage and views

def test_service_stores_everything_and_the_views_show_it(example_home):
    with RegistryService.open(example_home) as svc:
        r = svc.set_reaction(REF6, full_reaction())
        assert r["changed"] is True
        assert svc.set_reaction(REF6, full_reaction())["changed"] is False
        got = svc.reaction("ABC-006")["reaction"]
    assert got["details"]["created"] == "2026-11-18T18:48:23+01:00"
    assert got["products"][1]["lot_no"] == "L-1" and got["products"][0]["smiles"] == "CCO"

    overview = views(example_home, "reaction_overview", "WHERE experiment_ref = ?", (REF6,))
    assert len(overview) == 1
    o = overview[0]
    assert o["experiment_code"] == "ABC-006" and o["created"] == "2026-11-18T18:48:23+01:00"
    assert o["title"] == "Reduction, second run" and o["carried_out_by"] == "A. Example"
    assert o["registered_ids"] == BATCH6["full_id"]
    assert o["reaction_smiles"] == got["reaction_smiles"]
    assert o["product_count"] == 2 and o["product_retained"] == 1
    assert o["procedure"] == "Step one.\nStep two:\tstir."
    assert o["solvents"] == ", ".join(s["name"] for s in got["solvents"])

    rows = views(example_home, "reaction_components", "WHERE experiment_ref = ?", (REF6,))
    roles = [(row["role"], row["row_no"]) for row in rows]
    n_reactants, n_reagents = len(got["reactants"]), len(got["reagents"])
    assert roles == ([("reactant", i + 1) for i in range(n_reactants)]
                     + [("reagent", i + 1) for i in range(n_reagents)]
                     + [("product", 1), ("product", 2)]
                     + [("solvent", i + 1) for i in range(len(got["solvents"]))])
    first = rows[0]
    assert first["smiles"] == got["reactants"][0]["smiles"] and first["eln_smiles"] == "c1ccccc1"
    assert first["eq"] == got["reactants"][0]["actual"]["eq"]
    assert first["container_code"] == "10000001" and first["registered"] is None
    side, main = [row for row in rows if row["role"] == "product"]
    assert (side["registered"], side["full_id"], side["core_stereo_id"]) == (0, None, None)
    assert side["grade"] == 95.0 and side["yield_isolated"] == 10.0 and side["smiles"] == "CCO"
    assert main["registered"] == 1 and main["full_id"] == BATCH6["full_id"]
    assert main["core_stereo_id"] == BATCH6["full_id"].rsplit("_", 1)[0]
    assert main["lot_no"] == "L-1" and main["m"] == 250.0 and main["m_unit"] == "mg"


def test_a_retired_batch_makes_its_product_unregistered_in_the_view(example_home):
    with RegistryService.open(example_home) as svc:
        svc.set_reaction(REF6, full_reaction())
        svc.retire(BATCH6["full_id"], reason="wrong structure")
    rows = views(example_home, "reaction_components",
                 "WHERE experiment_ref = ? AND role = 'product'", (REF6,))
    assert [(row["registered"], row["full_id"]) for row in rows] == [(0, None), (0, None)]
    assert views(example_home, "reaction_overview", "WHERE experiment_ref = ?",
                 (REF6,))[0]["registered_ids"] is None


def test_reactions_stored_before_give_nulls_in_the_new_columns(example_home):
    rows = views(example_home, "reaction_overview")
    assert len(rows) == len(DATA["experiments"])
    assert all(row["created"] is None and row["product_count"] == 0 for row in rows)
    components = views(example_home, "reaction_components", "WHERE role = 'product'")
    assert components == []


def test_host_round_trip_with_everything(example_home):
    body = json.dumps({"id": "r1", "v": protocol.PROTOCOL_VERSION, "op": "set_reaction",
                       "params": {"experiment_ref": REF6, "reaction": full_reaction()}})
    doc = host.handle_message(body.encode("utf-8"),
                              HomeChoice(example_home, "host-config")).response
    assert doc["ok"] is True and doc["result"]["changed"] is True
    with RegistryService.open(example_home) as svc:
        assert svc.reaction(REF6)["reaction"] == with_smiles(clean_reaction(full_reaction()))


# --------------------------------------------------------------------------- views on open

def _objects(path: Path) -> dict[str, tuple[str, str]]:
    with closing(sqlite3.connect(str(path))) as c:
        return {name: (kind, sql) for kind, name, sql in
                c.execute("SELECT type, name, sql FROM sqlite_master")}


def test_views_are_stored_exactly_as_written_so_a_second_open_writes_nothing(example_home):
    path = example_home / "registry.sqlite"
    objects = _objects(path)
    for name, statement in sqlite_repo.VIEW_STATEMENTS.items():
        assert objects[name] == ("view", statement)
    before = (path.stat().st_mtime_ns, path.read_bytes())
    with SqliteRepository(path) as repo:
        assert repo.read_only is False
    assert (path.stat().st_mtime_ns, path.read_bytes()) == before


def test_missing_and_outdated_views_are_made_again_on_open(example_home):
    path = example_home / "registry.sqlite"
    with closing(sqlite3.connect(str(path), isolation_level=None)) as c:
        c.execute("DROP VIEW reaction_overview")
        c.execute("DROP VIEW reaction_components")
        c.execute("CREATE VIEW reaction_components AS SELECT 1 AS old")
    with SqliteRepository(path):
        pass
    objects = _objects(path)
    for name, statement in sqlite_repo.VIEW_STATEMENTS.items():
        assert objects[name] == ("view", statement)


def test_a_table_with_a_view_name_is_left_alone(example_home):
    path = example_home / "registry.sqlite"
    with closing(sqlite3.connect(str(path), isolation_level=None)) as c:
        c.execute("DROP VIEW reaction_overview")
        c.execute("CREATE TABLE reaction_overview (mine TEXT)")
        c.execute("INSERT INTO reaction_overview VALUES ('kept')")
    with SqliteRepository(path):
        pass
    with closing(sqlite3.connect(str(path))) as c:
        assert c.execute("SELECT mine FROM reaction_overview").fetchall() == [("kept",)]


def test_a_read_only_registry_without_views_still_opens(example_home):
    path = example_home / "registry.sqlite"
    with closing(sqlite3.connect(str(path), isolation_level=None)) as c:
        c.execute("DROP VIEW reaction_overview")
    os.chmod(path, stat.S_IREAD)
    try:
        with SqliteRepository(path) as repo:
            assert repo.read_only is True
            assert repo.get_reaction(REF6) is not None
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    assert "reaction_overview" not in _objects(path)


# --------------------------------------------------------------------------- CLI

def test_cli_shows_products_with_and_without_id_and_the_details(example_home, capsys):
    from compound_registry.cli import main

    with RegistryService.open(example_home) as svc:
        svc.set_reaction(REF6, full_reaction())
    capsys.readouterr()
    assert main(["--home", str(example_home), "reaction", "ABC-006"]) == 0
    text = capsys.readouterr().out
    assert "Title: Reduction, second run" in text
    assert "Created: 2026-11-18T18:48:23+01:00" in text
    assert "1. Side product (C2H6O)  [no compound ID]" in text
    assert f"2. Main product  [compound ID {BATCH6['full_id']}]" in text
    assert "SMILES: CCO" in text
    assert "12 mg, n th 1.5 mmol, isolated 10 %, grade 95 %" in text
    assert "250 mg, n th 1.5 mmol, isolated 76.2 %, lot no. L-1" in text
    assert "Reaction SMILES: " in text and "Duration (h): 1.5" in text
    assert "Procedure:\n  Step one.\n  Step two:\tstir.\n" in text


def test_a_long_eln_smiles_is_accepted_up_to_the_long_limit():
    r = full_reaction()
    r["reactants"][0]["eln_smiles"] = "C" * 2000
    r["products"][0]["eln_smiles"] = "C" * 2000
    clean = clean_reaction(r)
    assert clean["reactants"][0]["eln_smiles"] == "C" * 2000
    r["products"][0]["eln_smiles"] = "C" * (protocol.MAX_REACTION_LONG_TEXT + 1)
    with pytest.raises(RegistryError):
        clean_reaction(r)
    r = full_reaction()
    r["reactants"][0]["comment"] = "x" * (protocol.MAX_REACTION_TEXT + 1)
    with pytest.raises(RegistryError):
        clean_reaction(r)


def test_gas_pressure_has_a_unit():
    r = full_reaction()
    r["details"]["safety"].update(gas_pressure="2", gas_pressure_unit="bar")
    assert clean_reaction(r)["details"]["safety"]["gas_pressure_unit"] == "bar"
