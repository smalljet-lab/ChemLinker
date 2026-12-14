"""What the host adds to a reaction before storing it (protocol.py,
"Reactions"): the SMILES of every reactant, reagent and product, and the
reaction SMILES.

``with_smiles(data)`` takes the ``reaction`` of ``set_reaction`` as
:func:`service.clean_reaction` returns it and gives a copy with

* ``"smiles"`` on every Component and Product: the canonical isomeric SMILES
  of its molfile, without the CXSMILES extension (the SMILES the rest of the
  program shows), or None when it has no readable molfile;
* ``"reaction_smiles"`` on the reaction: ``reactants>reagents>products`` from
  those SMILES; a reagent without SMILES is left out; None when a reactant or
  product has none, or there is neither.

Deterministic: the same input gives the same output, so storing the same
page twice still reports ``changed`` false. No I/O.
"""

from __future__ import annotations

import copy
from typing import Any

from . import protocol
from .recognition import _mol_from_molfile, _smiles_of, reaction_smiles

__all__ = ["with_smiles", "smiles_of_molfile"]

_SMILES = protocol.DERIVED_SMILES_KEY
_REACTION_SMILES = protocol.DERIVED_REACTION_SMILES_KEY


def smiles_of_molfile(molfile: object) -> str | None:
    """Canonical isomeric SMILES of one structure, or None when it cannot be
    read (none, unreadable, more than one record, too large). Never raises."""
    try:
        mol = _mol_from_molfile(molfile)
        if mol is None:
            return None
        smiles = _smiles_of(mol)
    except Exception:  # noqa: BLE001 - a structure that cannot be read has no SMILES
        return None
    return smiles or None


def with_smiles(data: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``data`` with the derived SMILES added (see the module text)."""
    out = copy.deepcopy(data)
    for key in ("reactants", "reagents", "products"):
        for item in out.get(key) or []:
            item[_SMILES] = smiles_of_molfile(item.get("molfile"))
    out[_REACTION_SMILES] = reaction_smiles(
        [c[_SMILES] for c in out.get("reactants") or []],
        [c[_SMILES] for c in out.get("reagents") or []],
        [c[_SMILES] for c in out.get("products") or []],
    )
    return out
