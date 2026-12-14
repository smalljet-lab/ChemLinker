"""Supporting information on the registry side: the ``si_entries`` table, the
repository methods, ``RegistryService.si_overview / si_entry / set_si_entry``
(+ ``_si_document`` / ``_si_folder``) and the host operations.

All data is invented (benzaldehyde, 1-phenylethylamine, an imine, experiments
ABC-101...).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from rdkit import Chem

from compound_registry import cli, host, protocol, sqlite_repo
from compound_registry.errors import NotFoundError, RegistryError
from compound_registry.host import HomeChoice
from compound_registry.service import RegistryService
from compound_registry.si_model import Document

ALDEHYDE = "O=Cc1ccccc1"
AMINE = "CC(N)c1ccccc1"
IMINE = "CC(N=Cc1ccccc1)c1ccccc1"


def mol(smiles: str) -> str:
    return Chem.MolToMolBlock(Chem.MolFromSmiles(smiles))


def amounts(**values) -> dict:
    out = {key: None for key in ("eq", "n", "n_unit", "m", "m_unit", "v", "v_unit")}
    out.update(values)
    return out


def component(row: int, name: str, smiles: str, eq: float) -> dict:
    return {"row": row, "name": name, "formula": None, "cas": None, "source_experiment_ref": None,
            "source_experiment_code": None, "molfile": mol(smiles), "actual": None,
            "planned": amounts(eq=eq)}


def reaction(procedure: str | None = "Benzaldehyde and the amine were stirred 2 h.") -> dict:
    details = {key: None for key in protocol.DETAILS_KEYS}
    details.update({"procedure": procedure, "created": "2026-02-01T09:00:00+01:00", "duration": "2"})
    return {"reactants": [component(1, "benzaldehyde", ALDEHYDE, 1.0),
                          component(2, "1-phenylethylamine", AMINE, 1.1)],
            "reagents": [], "solvents": [{"name": "MeCN", "volume": None, "unit": None}],
            "temperature": "rt", "reference_amount": None, "amounts_shown": None, "details": details}


def report_spectrum(sample: str, nucleus: str, **extra) -> dict:
    data = {"title": f"user.{sample}.1.fid", "nucleus": nucleus, "dimensions": 1,
            "report_html": f"<sup>{nucleus[:-1]}</sup>{nucleus[-1]} NMR (CDCl<sub>3</sub>) 1.0",
            "mnova_file": f"C:/nmr/{sample}.mnova"}
    data.update(extra)
    return data


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("COMPOUND_REGISTRY_HOME", str(tmp_path / "env-home"))
    for var in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cli, "_is_interactive", lambda: False)


@pytest.fixture
def home(tmp_path) -> Path:
    path = tmp_path / "home"
    with RegistryService.open(path) as svc:
        a = svc.register(smiles=ALDEHYDE, experiment_ref="101", experiment_code="ABC-101")["id"]
        b = svc.register(smiles=AMINE, experiment_ref="102", experiment_code="ABC-102")["id"]
        c = svc.register(smiles=IMINE, experiment_ref="103", experiment_code="ABC-103")["id"]
        assert (a, b, c) == ("000001_01_001", "000002_01_001", "000003_01_001")
        svc.set_yield(c, "103", 1, 70.0, None)
        svc.set_reaction("103", reaction(), experiment_code="ABC-103")
        svc.set_publication(c, True, None)
    return path


C1 = "000003_01_001"
CS = "000003_01"


def db(home: Path) -> Path:
    return home / "registry.sqlite"


def events(home: Path) -> list[dict]:
    with closing(sqlite3.connect(db(home).resolve().as_uri() + "?mode=ro", uri=True)) as c:
        rows = c.execute("SELECT full_id, details FROM events WHERE event = 'si_entry_set' "
                         "ORDER BY event_id").fetchall()
    for full_id, _ in rows:
        assert full_id is None
    return [json.loads(details) for _, details in rows]


def stored(home: Path) -> list[tuple]:
    with closing(sqlite3.connect(db(home).resolve().as_uri() + "?mode=ro", uri=True)) as c:
        return c.execute("SELECT core_stereo_id, data FROM si_entries").fetchall()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ask(home, op, params):
    body = json.dumps({"id": "p1", "v": 1, "op": op, "params": params}).encode("utf-8")
    return host.handle_message(body, HomeChoice(home, "host-config")).response


# --------------------------------------------------------------------------- storage

def test_table_exists_in_a_new_registry_and_is_an_annotation(home):
    with closing(sqlite3.connect(str(db(home)))) as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    assert "si_entries" in names
    assert "si_entries" in sqlite_repo._SCHEMA_TABLES and "si_entries" not in sqlite_repo._TABLES
    assert "si_entries" in sqlite_repo.SCHEMA_OBJECTS


def test_table_constraints(home):
    with closing(sqlite3.connect(str(db(home)), isolation_level=None)) as c:
        c.execute("PRAGMA foreign_keys = ON")
        at = "'2026-12-14T00:00:00Z'"
        with pytest.raises(sqlite3.IntegrityError):               # unknown variant
            c.execute(f"INSERT INTO si_entries VALUES ('000099_01', '{{}}', {at})")
        with pytest.raises(sqlite3.IntegrityError):               # data must be JSON
            c.execute(f"INSERT INTO si_entries VALUES ('{CS}', 'nope', {at})")
        with pytest.raises(sqlite3.IntegrityError):               # data is required
            c.execute(f"INSERT INTO si_entries VALUES ('{CS}', NULL, {at})")
        c.execute(f"INSERT INTO si_entries VALUES ('{CS}', '{{}}', {at})")


def test_an_existing_registry_without_the_table_gets_it_on_open(home):
    with closing(sqlite3.connect(str(db(home)), isolation_level=None)) as c:
        c.execute("DROP TABLE si_entries")
    with closing(sqlite3.connect(str(db(home)))) as c:
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'si_entries'").fetchall()
    with RegistryService.open(home) as svc:
        assert svc.doctor()["integrity"] == "ok"
        assert svc.set_si_entry(CS, {"label": "3a"})["changed"] is True
    assert [row[0] for row in stored(home)] == [CS]


def test_repository_methods_event_and_changed_flag(home):
    with RegistryService.open(home) as svc:
        repo = svc.repo
        assert repo.get_si_entry(CS) is None and repo.list_si_entries() == []
        none = {"label": None, "procedure": None, "spectra": None}
        assert repo.set_si_entry(CS, none) == (None, False)         # nothing to store
        row, changed = repo.set_si_entry(CS, {"label": "3a", "procedure": "x", "spectra": None})
        assert changed is True
        assert row["core_stereo_id"] == CS and row["data"] == {"label": "3a", "procedure": "x",
                                                               "spectra": None}
        assert row["updated_at"].endswith("Z")
        again, changed = repo.set_si_entry(CS, {"label": "3a", "procedure": "x", "spectra": None})
        assert changed is False and again == row
        assert repo.get_si_entry(CS) == row and repo.list_si_entries() == [row]
        row2, changed = repo.set_si_entry(CS, none)                   # back to defaults: a row of nulls
        assert changed is True and row2["data"] == none
        assert repo.set_si_entry(CS, none)[1] is False
        with pytest.raises(NotFoundError):
            repo.set_si_entry("000099_01", none)
        with pytest.raises(RegistryError):
            repo.set_si_entry(CS, {"label": None})
    texts = [row[1] for row in stored(home)]
    assert texts == ['{"label":null,"procedure":null,"spectra":null}']
    first = '{"label":"3a","procedure":"x","spectra":null}'
    assert events(home) == [{"core_stereo_id": CS, "data_sha256": digest(first)},
                            {"core_stereo_id": CS, "data_sha256": digest(texts[0])}]


# --------------------------------------------------------------------------- service

def test_si_overview_lists_the_selected_batch(home):
    with RegistryService.open(home) as svc:
        result = svc.si_overview()
        assert set(result) == {"entries", "folder", "warnings"}
        assert result["folder"] == str(home / "SI") and svc._si_folder() == home / "SI"
        assert isinstance(svc._si_document(), Document)
        (entry,) = result["entries"]
        assert entry["core_stereo_id"] == CS and entry["id"] == C1
        assert entry["experiment_ref"] == "103" and entry["experiment_code"] == "ABC-103"
        assert entry["position"] == 1 and entry["depth"] == 1
        assert entry["label"] == "S1" and entry["auto_label"] == "S1" and entry["label_custom"] is False
        assert entry["procedure"].startswith("Benzaldehyde and the amine") and entry["procedure_source"] == "eln"
        assert entry["eln_procedure"] == entry["procedure"] and entry["scheme"] is True
        assert [line["key"] for line in entry["lines"]] == ["yield"]
        assert entry["lines"][0]["text"] == "Yield: 70%."
        assert [m["key"] for m in entry["missing"]][:2] == ["nmr.1H", "nmr.13C"]
        assert "hrms.method" in [m["key"] for m in entry["missing"]]
        assert entry["spectra"] == [] and entry["spectra_custom"] is False


def test_unticked_and_retired_batches_are_not_in_the_si(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(C1, False, None)
        assert svc.si_overview()["entries"] == []
        svc.set_publication(C1, True, None)
        svc.retire(C1, "registered by mistake")
        assert svc.si_overview()["entries"] == []
        assert svc.si_entry(CS)["entry"] is None


def test_reactant_that_is_an_si_entry_is_labelled_in_the_scheme(home):
    with RegistryService.open(home) as svc:
        svc.set_yield("000002_01_001", "102", 1, 80.0, None)
        svc.set_reaction("102", dict(reaction(), reactants=[component(1, "x", ALDEHYDE, 1.0)]),
                         experiment_code="ABC-102")
        svc.set_publication("000002_01_001", True, None)
        doc = svc._si_document()
        by = {e.core_stereo_id: e for e in doc.entries}
        assert [e.core_stereo_id for e in doc.entries] == ["000002_01", CS]
        step = by[CS].scheme
        # the amine (000002_01) is a reactant of ABC-103 and an SI entry (S1); the aldehyde is not
        assert [(p.core_stereo_id, p.label) for p in step.reactants] == [
            (None, None), ("000002_01", "S1")]
        assert by[CS].depth == 2 and by["000002_01"].depth == 1


def test_si_entry_and_unknown_variant(home):
    with RegistryService.open(home) as svc:
        result = svc.si_entry(CS)
        assert set(result) == {"entry", "warnings"} and result["entry"]["core_stereo_id"] == CS
        assert svc.si_entry("000001_01")["entry"] is None            # registered, not in the SI
        with pytest.raises(NotFoundError):
            svc.si_entry("000099_01")
        with pytest.raises(RegistryError) as err:
            svc.si_entry("  ")
        assert err.value.code == "invalid_argument"


def test_set_si_entry_label_procedure_and_merge(home):
    with RegistryService.open(home) as svc:
        result = svc.set_si_entry(CS, {"label": "3a"})
        assert set(result) == {"entry", "changed"} and result["changed"] is True
        assert result["entry"]["label"] == "3a" and result["entry"]["label_custom"] is True
        assert result["entry"]["auto_label"] == "S1"
        result = svc.set_si_entry(CS, {"procedure": "My text."})      # label is kept
        assert result["entry"]["label"] == "3a" and result["entry"]["procedure"] == "My text."
        assert result["entry"]["procedure_source"] == "custom"
        assert result["entry"]["eln_procedure"].startswith("Benzaldehyde")
        assert svc.set_si_entry(CS, {"procedure": "My text.", "label": "3a"})["changed"] is False
        result = svc.set_si_entry(CS, {"label": None, "procedure": None})
        assert result["changed"] is True and result["entry"]["label"] == "S1"
        assert result["entry"]["procedure_source"] == "eln"
        assert svc.set_si_entry(CS, {"label": None})["changed"] is False
    assert len(events(home)) == 3


def test_settings_for_a_variant_outside_the_si_apply_later(home):
    with RegistryService.open(home) as svc:
        result = svc.set_si_entry("000001_01", {"label": "1a"})
        assert result["entry"] is None and result["changed"] is True
        svc.set_yield("000001_01_001", "101", 1, 90.0, None)
        svc.set_publication("000001_01_001", True, None)
        entries = {e["core_stereo_id"]: e for e in svc.si_overview()["entries"]}
        assert entries["000001_01"]["label"] == "1a"
        with pytest.raises(NotFoundError):
            svc.set_si_entry("000099_01", {"label": "x"})
        with pytest.raises(RegistryError) as err:
            svc.set_si_entry(CS, {})
        assert err.value.code == "invalid_argument"


def test_duplicate_labels_warn_in_the_overview(home):
    with RegistryService.open(home) as svc:
        svc.set_yield("000001_01_001", "101", 1, 90.0, None)
        svc.set_publication("000001_01_001", True, None)
        svc.set_si_entry(CS, {"label": "A"})
        svc.set_si_entry("000001_01", {"label": "A"})
        result = svc.si_overview()
        assert any("A" in w and "000001_01" in w for w in result["warnings"])
        assert all(e["warnings"] for e in result["entries"])


def test_spectra_choice_default_custom_and_validation(home):
    with RegistryService.open(home) as svc:
        svc.record_spectra(C1, [
            report_spectrum("011", "1H"), report_spectrum("012", "13C"),
            report_spectrum("013", "19F", mnova_file="C:/nmr/other.mnova"),
            report_spectrum("014", "1H", dimensions=2),
            report_spectrum("015", "1H", crude=True),
            report_spectrum("016", "31P", side_product=True)])
        svc.record_spectra("000002_01_001", [report_spectrum("021", "1H")])    # another variant
        entry = svc.si_entry(CS)["entry"]
        keys = {s["spectrum_key"]: s for s in entry["spectra"]}
        assert sorted(keys) == ["user.011.1.fid | 1H | 1D", "user.012.1.fid | 13C | 1D",
                                "user.013.1.fid | 19F | 1D"]
        # 13C and the other spectrum of ITS document (the 1H of 011.mnova is another file here)
        selected = {k for k, s in keys.items() if s["selected"]}
        assert selected == {"user.012.1.fid | 13C | 1D"}
        assert all(s["default"] == s["selected"] for s in keys.values())
        assert [line["key"] for line in entry["lines"]] == ["yield", "nmr"]
        assert entry["lines"][1]["text"] == "13C NMR (CDCl3) 1.0."
        assert not entry["spectra_custom"] and not any(m["key"] == "nmr.13C" for m in entry["missing"])

        pick = [{"full_id": C1, "spectrum_key": "user.011.1.fid | 1H | 1D"},
                {"full_id": C1, "spectrum_key": "user.013.1.fid | 19F | 1D"}]
        result = svc.set_si_entry(CS, {"spectra": pick})
        assert result["changed"] is True and result["entry"]["spectra_custom"] is True
        assert [line["text"] for line in result["entry"]["lines"] if line["key"] == "nmr"] == [
            "1H NMR (CDCl3) 1.0.", "19F NMR (CDCl3) 1.0."]
        assert svc.set_si_entry(CS, {"spectra": list(reversed(pick))})["changed"] is True   # order is kept
        assert svc.set_si_entry(CS, {"spectra": list(reversed(pick))})["changed"] is False
        assert svc.set_si_entry(CS, {"spectra": None})["entry"]["spectra_custom"] is False
        assert svc.set_si_entry(CS, {"spectra": []})["entry"]["spectra_custom"] is True

        for bad in ([{"full_id": C1, "spectrum_key": "user.014.1.fid | 1H | 2D"}],       # 2D
                    [{"full_id": C1, "spectrum_key": "user.015.1.fid | 1H | 1D"}],       # crude
                    [{"full_id": C1, "spectrum_key": "user.016.1.fid | 31P | 1D"}],      # side product
                    [{"full_id": C1, "spectrum_key": "nope"}],                           # unknown
                    [{"full_id": "000002_01_001", "spectrum_key": "user.021.1.fid | 1H | 1D"}],  # other variant
                    [{"full_id": "000003_01_009", "spectrum_key": "x"}]):
            with pytest.raises(RegistryError) as err:
                svc.set_si_entry(CS, {"spectra": bad})
            assert err.value.code == "invalid_argument"


def test_spectra_of_a_retired_batch_are_not_offered(home):
    with RegistryService.open(home) as svc:
        second = svc.register(smiles=IMINE, experiment_ref="104", experiment_code="ABC-104")["id"]
        assert second == "000003_01_002"
        svc.record_spectra(second, [report_spectrum("031", "13C")])
        assert [s["full_id"] for s in svc.si_entry(CS)["entry"]["spectra"]] == [second]
        # not the selected batch: listed but not used by default
        assert svc.si_entry(CS)["entry"]["spectra"][0]["selected"] is False
        svc.set_si_entry(CS, {"spectra": [{"full_id": second, "spectrum_key": "user.031.1.fid | 13C | 1D"}]})
        svc.retire(second, "mistake")
        entry = svc.si_entry(CS)["entry"]
        assert entry["spectra"] == []
        assert any("no longer exists" in w for w in entry["warnings"])      # stale choice skipped
        with pytest.raises(RegistryError):
            svc.set_si_entry(CS, {"spectra": [{"full_id": second,
                                               "spectrum_key": "user.031.1.fid | 13C | 1D"}]})


def test_backend_without_si_support_is_refused(home):
    with RegistryService.open(home) as svc:
        class Plain:
            def __getattr__(self, name):
                if name in ("get_si_entry", "set_si_entry", "list_si_entries"):
                    raise AttributeError(name)
                return getattr(svc.repo, name)
        other = RegistryService.__new__(RegistryService)
        other.__dict__.update(svc.__dict__)
        other.repo = Plain()
        with pytest.raises(RegistryError) as err:
            other.set_si_entry(CS, {"label": "x"})
        assert err.value.code == "not_supported"
        with pytest.raises(RegistryError) as err:
            other.si_overview()
        assert err.value.code == "not_supported"


# --------------------------------------------------------------------------- host

def test_host_round_trip(home):
    doc = ask(home, "si_overview", {})
    assert doc["ok"] is True and doc["result"]["entries"][0]["core_stereo_id"] == CS

    doc = ask(home, "set_si_entry", {"core_stereo_id": CS, "label": "3a", "procedure": None})
    assert doc["ok"] and doc["result"]["changed"] is True
    assert doc["result"]["entry"]["label"] == "3a"

    doc = ask(home, "si_entry", {"core_stereo_id": CS})
    assert doc["ok"] and doc["result"]["entry"]["label"] == "3a" and doc["result"]["warnings"] == []

    assert ask(home, "si_entry", {"core_stereo_id": "000001_01"})["result"]["entry"] is None
    assert ask(home, "si_entry", {"core_stereo_id": "000099_01"})["error"]["code"] == "not_found"
    assert ask(home, "set_si_entry", {"core_stereo_id": "000099_01", "label": "x"})["error"]["code"] == "not_found"
    bad = ask(home, "set_si_entry", {"core_stereo_id": CS,
                                     "spectra": [{"full_id": C1, "spectrum_key": "nope"}]})
    assert bad["ok"] is False and bad["error"]["code"] == "invalid_argument"
    for op, params in (("si_overview", {"x": 1}), ("si_entry", {}), ("set_si_entry", {"core_stereo_id": CS}),
                       ("set_si_entry", {"core_stereo_id": CS, "label": 5}),
                       ("set_si_entry", {"core_stereo_id": CS, "spectra": [{"full_id": C1}]})):
        assert ask(home, op, params)["error"]["code"] == "bad_request", (op, params)
