"""chem.optical_activity: when a stereo variant needs a specific rotation."""

import pytest

from compound_registry import chem
from compound_registry.errors import ChemistryError

from chem_helpers import molblock


def _status(smiles: str, mode: str | None = None) -> str:
    mb = molblock(smiles)
    norm = chem.normalize(mb, mode)
    return chem.optical_activity(mb, norm.stereo_mode)


@pytest.mark.parametrize("smiles", ["C[C@H](N)c1ccccc1", "C[C@@H](O)CC", "O=C(O)[C@@H](N)Cc1ccccc1"])
def test_single_enantiomer_is_chiral(smiles):
    assert _status(smiles) == "chiral"


@pytest.mark.parametrize("smiles", ["CCO", "c1ccccc1", "CC(=O)OCC"])
def test_no_stereo_is_achiral(smiles):
    assert _status(smiles) == "achiral"


def test_meso_compound_is_achiral():
    # meso-2,3-butanediol, drawn with wedges
    assert _status("C[C@@H](O)[C@H](C)O") == "achiral"


def test_chiral_diol_is_chiral():
    assert _status("C[C@@H](O)[C@@H](C)O") == "chiral"


def test_double_bond_geometry_only_is_achiral():
    assert _status("C/C=C/C") == "achiral"


def test_flat_stereocentre_is_undefined():
    assert _status("CC(N)c1ccccc1") == "undefined"


def test_racemic_override():
    assert _status("C[C@H](N)c1ccccc1", "rac") == "racemic"


def test_relative_override_is_one_enantiomer():
    assert _status("C[C@H](N)c1ccccc1", "rel") == "chiral"


def test_undefined_override():
    assert _status("C[C@H](N)c1ccccc1", "undefined") == "undefined"


def test_mode_alone_decides_without_reading_molfile():
    for mode, expected in (("rac", "racemic"), ("undefined", "undefined"),
                           ("mixed", "mixture"), ("none", "achiral")):
        assert chem.optical_activity("not a molfile", mode) == expected


def test_unreadable_molfile_raises_when_needed():
    with pytest.raises(ChemistryError):
        chem.optical_activity("not a molfile", "abs")


def test_statuses_constant():
    assert chem.OPTICAL_STATUSES == ("chiral", "achiral", "racemic", "undefined", "mixture")
