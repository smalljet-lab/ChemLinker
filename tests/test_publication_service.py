"""Publication data ("for_publi"): storage, service, host ops and CLI."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_publication import empty_data, full_data

from compound_registry import cli, host, protocol, sqlite_repo
from compound_registry.cli import main
from compound_registry.errors import BatchRetiredError, NotFoundError, PublicationTakenError
from compound_registry.host import HomeChoice
from compound_registry.service import RegistryService
from compound_registry.sqlite_repo import SqliteRepository

AMINE_R = "C[C@H](N)c1ccccc1"
AMINE_S = "C[C@@H](N)c1ccccc1"
ETHANOL = "CCO"

A1, A2, A3 = "000001_01_001", "000001_01_002", "000001_01_003"     # same stereo variant
S1 = "000001_02_001"                                               # its enantiomer
E1 = "000002_01_001"                                               # achiral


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
        assert svc.register(smiles=AMINE_R, experiment_ref="101", experiment_code="ABC-10")["id"] == A1
        assert svc.register(smiles=AMINE_R, experiment_ref="102", experiment_code="ABC-9")["id"] == A2
        assert svc.register(smiles=AMINE_R, experiment_ref="103", experiment_code="ABC-11")["id"] == A3
        assert svc.register(smiles=AMINE_S, experiment_ref="104", experiment_code="ABC-12")["id"] == S1
        assert svc.register(smiles=ETHANOL, experiment_ref="105", experiment_code="ABC-006")["id"] == E1
    return path


def db(home: Path) -> Path:
    return home / "registry.sqlite"


def events(home: Path) -> list[dict]:
    with closing(sqlite3.connect(db(home).resolve().as_uri() + "?mode=ro", uri=True)) as c:
        rows = c.execute("SELECT full_id, details FROM events WHERE event = 'publication_set' "
                         "ORDER BY event_id").fetchall()
    for full_id, _ in rows:
        assert full_id is None            # like the other annotations: the ID is in the details
    return [json.loads(details) for _, details in rows]


def rows_of(home: Path) -> list[tuple]:
    with closing(sqlite3.connect(db(home).resolve().as_uri() + "?mode=ro", uri=True)) as c:
        return c.execute("SELECT full_id, selected, data FROM publication ORDER BY full_id").fetchall()


def digest(data: dict) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- schema

def test_table_and_index_exist_in_a_new_registry(home):
    with closing(sqlite3.connect(str(db(home)))) as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    assert {"publication", "publication_one_per_variant"} <= names
    assert "publication" in sqlite_repo._SCHEMA_TABLES
    assert "publication" not in sqlite_repo._TABLES          # an annotation: not "damaged" when absent


def test_table_constraints(home):
    with closing(sqlite3.connect(str(db(home)), isolation_level=None)) as c:
        c.execute("PRAGMA foreign_keys = ON")
        at = "'2026-12-14T00:00:00Z'"
        with pytest.raises(sqlite3.IntegrityError):           # unknown batch
            c.execute(f"INSERT INTO publication VALUES ('000099_01_001', '000099_01', 1, NULL, {at})")
        with pytest.raises(sqlite3.IntegrityError):           # selected must be 0 or 1
            c.execute(f"INSERT INTO publication VALUES ('{A1}', '000001_01', 2, NULL, {at})")
        with pytest.raises(sqlite3.IntegrityError):           # data must be JSON
            c.execute(f"INSERT INTO publication VALUES ('{A1}', '000001_01', 0, 'nope', {at})")
        c.execute(f"INSERT INTO publication VALUES ('{A1}', '000001_01', 1, NULL, {at})")
        with pytest.raises(sqlite3.IntegrityError):           # second selected batch of the variant
            c.execute(f"INSERT INTO publication VALUES ('{A2}', '000001_01', 1, NULL, {at})")
        c.execute(f"INSERT INTO publication VALUES ('{A2}', '000001_01', 0, NULL, {at})")


def test_a_registry_without_the_table_and_index_gets_them_on_open(home):
    with closing(sqlite3.connect(str(db(home)), isolation_level=None)) as c:
        c.execute("DROP TABLE publication")                   # drops its index too
    with closing(sqlite3.connect(str(db(home)))) as c:
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'publication%'").fetchall()
    with RegistryService.open(home) as svc:
        assert svc.doctor()["integrity"] == "ok"
        assert svc.set_publication(A1, True, None)["changed"] is True
    with closing(sqlite3.connect(str(db(home)))) as c:
        assert c.execute("SELECT full_id, selected FROM publication").fetchall() == [(A1, 1)]
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name = 'publication_one_per_variant'"
                         ).fetchone()
        assert c.execute("PRAGMA user_version").fetchone()[0] == sqlite_repo.SCHEMA_VERSION == 1


def test_a_registry_with_the_table_but_without_the_index_gets_the_index(home):
    with closing(sqlite3.connect(str(db(home)), isolation_level=None)) as c:
        c.execute("DROP INDEX publication_one_per_variant")
    with RegistryService.open(home) as svc:
        svc.set_publication(A1, True, None)
    with closing(sqlite3.connect(str(db(home)), isolation_level=None)) as c:
        c.execute("PRAGMA foreign_keys = ON")
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name = 'publication_one_per_variant'"
                         ).fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            c.execute(f"INSERT INTO publication VALUES ('{A2}', '000001_01', 1, NULL, 'x')")


# --------------------------------------------------------------------------- service

def test_a_batch_without_a_row(home):
    with RegistryService.open(home) as svc:
        state = svc.publication(A1)
    assert state["id"] == A1 and state["core_stereo_id"] == "000001_01"
    assert (state["experiment_ref"], state["experiment_code"], state["product_index"]) == (
        "101", "ABC-10", 1)
    assert state["experiment_url"] is None and state["retired"] is False
    assert state["selected"] is False and state["data"] is None and state["updated_at"] is None
    assert state["holder"] is None and state["warnings"] == []
    assert state["optical"] == {"status": "chiral", "label": "chiral"}
    assert state["neutral"] == {"formula": "C8H11N", "monoisotopic_mass": 121.089149,
                                "charge": 0, "fragments": 1}
    assert state["status"]["complete"] is False
    assert state["status"]["groups"]["rotation"] == "missing"
    assert len(state["status"]["missing"]) == len(protocol.PUBLICATION_MISSING_LABELS) - 1
    assert set(state) == {"id", "core_stereo_id", "experiment_ref", "experiment_code",
                          "experiment_url", "product_index", "retired", "selected", "data",
                          "updated_at", "status", "optical", "neutral", "holder", "warnings"}


def test_optical_status_of_an_achiral_compound(home):
    with RegistryService.open(home) as svc:
        state = svc.publication(E1)
    assert state["optical"] == {"status": "achiral", "label": "compound achiral"}
    assert state["status"]["groups"]["rotation"] == "not_required"


def test_unknown_ids_and_bad_arguments(home):
    with RegistryService.open(home) as svc:
        for call in (lambda i: svc.publication(i), lambda i: svc.set_publication(i, True, None)):
            with pytest.raises(NotFoundError):
                call("000009_01_001")
        for bad in ("", "  ", None, 5):
            with pytest.raises(Exception) as info:
                svc.publication(bad)
            assert info.value.code == "invalid_argument"
        for selected in (1, None, "yes"):
            with pytest.raises(Exception) as info:
                svc.set_publication(A1, selected, None)
            assert info.value.code == "invalid_argument"
        data = full_data()
        data["rf"]["value"] = 5
        with pytest.raises(Exception) as info:
            svc.set_publication(A1, True, data)
        assert info.value.code == "invalid_argument" and "rf.value" in info.value.message
    assert events(home) == [] and rows_of(home) == []


def test_select_and_store_data(home):
    with RegistryService.open(home) as svc:
        result = svc.set_publication(A1, True, full_data())
    assert result["changed"] is True and result["selected"] is True
    assert result["updated_at"] is not None and result["holder"] is None
    assert result["data"]["hrms"]["found"] == 123.4567
    assert result["status"]["complete"] is True
    with RegistryService.open(home) as svc:
        again = svc.publication(A1)
        assert {k: v for k, v in result.items() if k != "changed"} == again
        same = svc.set_publication(A1, True, full_data())
        assert same["changed"] is False and same["updated_at"] == result["updated_at"]
    assert events(home) == [{"full_id": A1, "selected": True,
                             "data_sha256": digest(again["data"])}]
    (_, selected, stored), = rows_of(home)
    assert selected == 1 and json.loads(stored) == again["data"]


def test_data_is_stored_as_canonical_json(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(A1, True, full_data())
    (_, _, stored), = rows_of(home)
    assert stored == json.dumps(json.loads(stored), sort_keys=True, separators=(",", ":"))
    assert stored.startswith('{"appearance":{"color":"white","state":"solid"}')


def test_data_none_keeps_what_is_stored_and_unticking_keeps_data(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(A1, True, full_data())
        kept = svc.set_publication(A1, True, None)
        assert kept["changed"] is False and kept["data"] == svc.publication(A1)["data"]
        unticked = svc.set_publication(A1, False, None)
        assert unticked["changed"] is True and unticked["selected"] is False
        assert unticked["data"] is not None and unticked["data"]["ir"] == "2957, 1601 cm-1"
        assert svc.publication(A1)["data"] == unticked["data"]
        again = svc.set_publication(A1, True, None)             # ticking again shows it again
        assert again["selected"] is True and again["data"] == unticked["data"]
        replaced = full_data()
        replaced["ir"] = "1700 cm-1"
        changed = svc.set_publication(A1, True, replaced)
        assert changed["changed"] is True and changed["data"]["ir"] == "1700 cm-1"
    assert [(e["selected"], e["data_sha256"] is not None) for e in events(home)] == [
        (True, True), (False, True), (True, True), (True, True)]


def test_a_row_is_only_created_when_there_is_something_to_store(home):
    with RegistryService.open(home) as svc:
        nothing = svc.set_publication(A1, False, None)
        assert nothing["changed"] is False and nothing["selected"] is False
        assert nothing["data"] is None and nothing["updated_at"] is None
        assert svc.publications(selected_only=False)["total"] == 0
        data_only = svc.set_publication(A1, False, full_data())
        assert data_only["changed"] is True and data_only["selected"] is False
        assert data_only["data"] is not None
    assert events(home) == [{"full_id": A1, "selected": False,
                             "data_sha256": digest(data_only["data"])}]
    assert rows_of(home)[0][:2] == (A1, 0)


def test_data_of_an_empty_object_is_stored(home):
    with RegistryService.open(home) as svc:
        result = svc.set_publication(A1, False, empty_data())
        assert result["changed"] is True and result["data"] == empty_data()
        assert svc.publication(A1)["status"]["complete"] is False


def test_only_one_batch_per_variant(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(A1, True, full_data())
        with pytest.raises(PublicationTakenError) as info:
            svc.set_publication(A2, True, full_data())
        error = info.value
        assert error.code == "publication_taken"
        assert error.to_dict()["holder"] == {"id": A1, "experiment_ref": "101",
                                             "experiment_code": "ABC-10", "experiment_url": None}
        assert A1 in error.message
        # nothing was written for A2, not even its data
        assert svc.publication(A2)["data"] is None and svc.publication(A2)["selected"] is False
        assert svc.publication(A2)["holder"] == error.to_dict()["holder"]
        assert svc.publication(A1)["holder"] is None
        # A2 may store data without the tick
        assert svc.set_publication(A2, False, full_data())["holder"]["id"] == A1
        # once A1 is unticked, A2 can have it
        svc.set_publication(A1, False, None)
        assert svc.set_publication(A2, True, None)["selected"] is True
        with pytest.raises(PublicationTakenError) as info:
            svc.set_publication(A1, True, None)
        assert info.value.to_dict()["holder"]["id"] == A2
    assert [(e["full_id"], e["selected"]) for e in events(home)] == [
        (A1, True), (A2, False), (A1, False), (A2, True)]


def test_the_repository_enforces_it_too(home):
    with SqliteRepository(db(home)) as repo:
        repo.set_publication(A1, True, None)
        with pytest.raises(PublicationTakenError) as info:
            repo.set_publication(A2, True, {"x": 1})
        assert info.value.holder["id"] == A1
        assert repo.get_publication(A2)["data"] is None
        assert repo.publication_holder("000001_01", A2)["full_id"] == A1
        assert repo.publication_holder("000001_01", A1) is None
        assert repo.publication_holder("000001_02") is None
        assert repo.get_publication("nope") is None
        with pytest.raises(NotFoundError):
            repo.set_publication("nope", True, None)


def test_two_enantiomers_can_each_be_selected(home):
    with RegistryService.open(home) as svc:
        a = svc.set_publication(A1, True, None)
        s = svc.set_publication(S1, True, None)
        assert a["selected"] and s["selected"] and s["holder"] is None
        assert a["core_stereo_id"] == "000001_01" and s["core_stereo_id"] == "000001_02"
        assert svc.publications()["total"] == 2


def test_a_retired_holder_is_released(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(A3, True, full_data())
        svc.retire(A3, "wrong product")
        assert svc.publication(A3)["retired"] is True and svc.publication(A3)["selected"] is True
        assert svc.publication(A1)["holder"] is None          # a retired batch is no holder
        result = svc.set_publication(A1, True, None)
        assert result["changed"] is True and result["selected"] is True
        released = svc.publication(A3)
        assert released["selected"] is False and released["data"] is not None
    got = events(home)
    assert [(e["full_id"], e["selected"]) for e in got] == [(A3, True), (A3, False), (A1, True)]
    assert got[1]["data_sha256"] == got[0]["data_sha256"]
    assert len(rows_of(home)) == 2


def test_a_retired_batch_cannot_be_selected(home):
    with RegistryService.open(home) as svc:
        svc.retire(A2, "dropped")
        with pytest.raises(BatchRetiredError) as info:
            svc.set_publication(A2, True, full_data())
        assert info.value.code == "batch_retired" and A2 in info.value.message
        assert svc.publication(A2)["data"] is None
        # unticking and data of a retired batch are allowed
        kept = svc.set_publication(A2, False, full_data())
        assert kept["changed"] is True and kept["retired"] is True
    assert len(events(home)) == 1


def test_a_refused_tick_releases_nothing(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(A3, True, None)
        svc.retire(A3, "x")
        svc.retire(A2, "y")
        with pytest.raises(BatchRetiredError):
            svc.set_publication(A2, True, None)
        assert svc.publication(A3)["selected"] is True        # still held: nothing was released
    assert len(events(home)) == 1


def test_backup_runs_after_a_change_and_its_warning_is_reported(home, monkeypatch):
    from compound_registry import backup as backup_mod
    calls = []

    def fake(repo, config):
        calls.append(1)
        return backup_mod.BackupOutcome(performed=False, path=None, warning="backup trouble",
                                        removed=[])

    monkeypatch.setattr(backup_mod, "maybe_backup", fake)
    with RegistryService.open(home) as svc:
        result = svc.set_publication(A1, True, None)
        assert calls == [1] and "backup trouble" in result["warnings"]
        svc.set_publication(A1, True, None)                   # no change: no backup
        assert calls == [1]


def test_an_unreadable_drawing_gives_undefined_and_a_warning(home, monkeypatch):
    from compound_registry import chem
    from compound_registry.errors import ChemistryError

    def broken(molfile, mode):
        raise ChemistryError("cannot read")

    monkeypatch.setattr(chem, "optical_activity", broken)
    with RegistryService.open(home) as svc:
        state = svc.publication(A1)
    assert state["optical"] == {"status": "undefined", "label": "stereo undefined"}
    assert any("000001_01" in w and "optical rotation" in w for w in state["warnings"])
    assert state["status"]["groups"]["rotation"] == "not_required"


def test_neutral_failure_gives_null_and_a_warning(home, monkeypatch):
    from compound_registry import publication
    monkeypatch.setattr(publication, "neutral_mass", lambda molfile: None)
    with RegistryService.open(home) as svc:
        state = svc.publication(A1)
    assert state["neutral"] is None and any("mass" in w for w in state["warnings"])


# --------------------------------------------------------------------------- listing

def test_publications_listing(home):
    with RegistryService.open(home) as svc:
        assert svc.publications() == {"total": 0, "complete": 0, "offset": 0,
                                      "limit": protocol.MAX_PUBLICATION_PAGE_SIZE, "items": [],
                                      "warnings": []}
        svc.set_publication(A1, True, full_data())                 # ABC-10, complete
        svc.set_publication(S1, True, None)                        # ABC-12, nothing
        done = full_data()
        done["rotation"] = empty_data()["rotation"]
        svc.set_publication(E1, True, done)                        # ABC-006, achiral: complete
        svc.set_publication(A2, False, full_data())                # data only (ABC-9)
        result = svc.publications()
        assert [i["id"] for i in result["items"]] == [E1, A1, S1]  # ABC-006, ABC-10, ABC-12
        assert (result["total"], result["complete"]) == (3, 2)
        row = result["items"][1]
        assert row["name"] is None and "holder" not in row and "changed" not in row
        assert set(row) == {"id", "core_stereo_id", "experiment_ref", "experiment_code",
                            "experiment_url", "product_index", "retired", "selected", "data",
                            "updated_at", "status", "optical", "neutral", "warnings", "name"}
        assert result["items"][2]["status"]["complete"] is False
        everything = svc.publications(selected_only=False)
        assert [i["id"] for i in everything["items"]] == [E1, A2, A1, S1]   # ABC-9 before ABC-10
        assert (everything["total"], everything["complete"]) == (4, 3)
        assert everything["items"][1]["selected"] is False


def test_publications_text_filter_paging_and_names(home):
    with RegistryService.open(home) as svc:
        for full_id in (A1, S1, E1):
            svc.set_publication(full_id, True, None)
        svc.set_name("000001_02", "(S)-1-phenylethylamine")
        by_name = svc.publications(text="PHENYLETH")
        assert [i["id"] for i in by_name["items"]] == [S1] and by_name["items"][0]["name"]
        assert svc.publications(text="abc-10")["total"] == 1
        assert svc.publications(text="000001_01")["total"] == 1
        assert svc.publications(text="104")["total"] == 1          # internal experiment key
        assert svc.publications(text="nothing")["items"] == []
        page = svc.publications(offset=1, limit=1)
        assert page["total"] == 3 and page["limit"] == 1 and [i["id"] for i in page["items"]] == [A1]
        assert svc.publications(offset=5)["items"] == []
        rest = svc.publications(offset=1, limit=None)
        assert len(rest["items"]) == 2 and rest["limit"] == 2
        with pytest.raises(Exception):
            svc.publications(selected_only="yes")


def test_complete_counts_all_matches_not_just_the_page(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(A1, True, full_data())
        svc.set_publication(S1, True, full_data())
        page = svc.publications(limit=1)
        assert (page["total"], page["complete"], len(page["items"])) == (2, 2, 1)


def test_a_retired_batch_is_listed_with_its_flag(home):
    with RegistryService.open(home) as svc:
        svc.set_publication(A3, True, None)
        svc.retire(A3, "x")
        items = svc.publications()["items"]
        assert [(i["id"], i["retired"], i["selected"]) for i in items] == [(A3, True, True)]


# --------------------------------------------------------------------------- host

def ask(home, op, params):
    body = json.dumps({"id": "p1", "v": 1, "op": op, "params": params}).encode("utf-8")
    return host.handle_message(body, HomeChoice(home, "host-config")).response


def test_host_round_trip(home):
    doc = ask(home, "publication", {"id": A1})
    assert doc["ok"] is True and doc["id"] == "p1"
    assert doc["result"]["selected"] is False and doc["result"]["data"] is None

    doc = ask(home, "set_publication", {"id": A1, "selected": True, "data": full_data()})
    assert doc["ok"] is True and doc["result"]["changed"] is True
    stored = doc["result"]["data"]
    assert doc["result"]["status"]["complete"] is True

    doc = ask(home, "publication", {"id": A1})
    assert doc["result"]["data"] == stored and doc["result"]["selected"] is True

    doc = ask(home, "publications", {})
    assert doc["ok"] and doc["result"]["total"] == 1 and doc["result"]["complete"] == 1
    assert doc["result"]["limit"] == protocol.MAX_PUBLICATION_PAGE_SIZE
    assert doc["result"]["items"][0]["id"] == A1

    doc = ask(home, "set_publication", {"id": A1, "selected": False, "data": None})
    assert doc["ok"] and doc["result"]["data"] == stored and doc["result"]["changed"] is True
    assert ask(home, "publications", {})["result"]["total"] == 0
    listing = ask(home, "publications", {"selected_only": False, "text": "abc", "limit": 5})
    assert listing["result"]["total"] == 1 and listing["result"]["limit"] == 5


def test_host_errors(home):
    assert ask(home, "publication", {"id": "000009_01_001"})["error"]["code"] == "not_found"
    assert ask(home, "set_publication", {"id": "000009_01_001", "selected": True,
                                         "data": None})["error"]["code"] == "not_found"
    ask(home, "set_publication", {"id": A1, "selected": True, "data": None})
    taken = ask(home, "set_publication", {"id": A2, "selected": True, "data": None})
    assert taken["ok"] is False and taken["error"]["code"] == "publication_taken"
    assert taken["error"]["holder"] == {"id": A1, "experiment_ref": "101",
                                        "experiment_code": "ABC-10", "experiment_url": None}
    ask(home, "retire", {"id": A3, "reason": "x"})
    retired = ask(home, "set_publication", {"id": A3, "selected": True, "data": None})
    assert retired["error"]["code"] == "batch_retired"
    assert [e["full_id"] for e in events(home)] == [A1]


def test_host_bad_requests(home):
    ok_params = {"id": A1, "selected": True, "data": None}
    assert ask(home, "set_publication", ok_params)["ok"]

    def bad(op, params):
        doc = ask(home, op, params)
        assert doc["ok"] is False and doc["error"]["code"] == "bad_request", (op, params, doc)
        return doc["error"]["message"]

    for key in ("id", "selected", "data"):
        params = dict(ok_params)
        del params[key]
        bad("set_publication", params)
    bad("set_publication", {**ok_params, "selected": 1})
    bad("set_publication", {**ok_params, "selected": None})
    bad("set_publication", {**ok_params, "unknown": 1})
    bad("set_publication", {**ok_params, "id": "  "})
    bad("set_publication", {**ok_params, "data": "x"})
    bad("set_publication", {**ok_params, "data": {}})
    data = full_data()
    data["rf"]["value"] = 2
    assert "rf.value" in bad("set_publication", {**ok_params, "data": data})
    data = full_data()
    data["extra"] = 1
    bad("set_publication", {**ok_params, "data": data})
    data = full_data()
    data["rf"]["eluent"] = [{"solvent": "a", "ratio": 1}, {"solvent": "A", "ratio": 1}]
    bad("set_publication", {**ok_params, "data": data})
    bad("publication", {})
    bad("publication", {"id": A1, "x": 1})
    for params in ({"limit": 0}, {"limit": protocol.MAX_PUBLICATION_PAGE_SIZE + 1},
                   {"offset": -1}, {"selected_only": "yes"}, {"text": 5}, {"x": 1}):
        bad("publications", params)
    assert ask(home, "publications", {"limit": protocol.MAX_PUBLICATION_PAGE_SIZE})["ok"]
    assert len(events(home)) == 1                              # only the one valid tick


def test_host_cleans_data_before_storing(home):
    data = full_data()
    data["hrms"]["found"] = 123.456789
    data["ir"] = "  1700  "
    doc = ask(home, "set_publication", {"id": A1, "selected": False, "data": data})
    assert doc["result"]["data"]["hrms"]["found"] == 123.4568
    assert doc["result"]["data"]["ir"] == "1700"


def test_host_never_creates_a_registry_for_publications(tmp_path):
    nowhere = tmp_path / "nowhere"
    for op, params in (("publication", {"id": A1}),
                       ("set_publication", {"id": A1, "selected": True, "data": None}),
                       ("publications", {})):
        assert ask(nowhere, op, params)["error"]["code"] == "registry_missing"
    assert not nowhere.exists()


# --------------------------------------------------------------------------- CLI

def test_cli_publications(home, capsys):
    with RegistryService.open(home) as svc:
        svc.set_publication(A1, True, full_data())
        svc.set_publication(S1, True, None)
        svc.set_publication(A2, False, full_data())
    capsys.readouterr()
    assert main(["--home", str(home), "publications"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "2 batch(es) selected for publication, 1 complete"
    assert lines[1].split()[:4] == ["Full", "ID", "Experiment", "Selected"]
    assert A1 in lines[2] and "ABC-10" in lines[2] and lines[2].split()[-2:] == ["yes", "yes"]
    assert S1 in lines[3] and "HRMS method" in lines[3] and "Optical rotation value" in lines[3]
    assert A2 not in out

    assert main(["--home", str(home), "publications", "--all"]) == 0
    out = capsys.readouterr().out
    assert A2 in out and out.splitlines()[0].startswith("3 batch(es) with publication data")

    assert main(["--home", str(home), "publications", "abc-12"]) == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("1 batch(es)")

    assert main(["--home", str(home), "publications", "--json", "--all"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["total"] == 3 and doc["complete"] == 2 and doc["items"][0]["id"] == A2

    assert main(["--home", str(home), "publications", "zzz"]) == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("0 batch(es)")
    assert len(events(home)) == 3                         # read-only: nothing new
