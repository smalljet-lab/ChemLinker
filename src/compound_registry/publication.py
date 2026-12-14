"""Characterisation data of the "for_publi" batch of a stereo variant: validation,
completeness and the neutral mass M that HRMS is computed from.

Pure functions, no I/O. The contract (shapes, limits, rules) is protocol.py,
section "Publication data"; this module only applies it. ``RegistryService``
calls these functions and the storage keeps what :func:`clean_publication_data`
returns.
"""

from __future__ import annotations

import math
import re
from typing import Any

from . import protocol

__all__ = ["clean_publication_data", "completeness", "neutral_mass", "ion_formula", "ion_mz"]

_PLACES_FOUND = 4
_PLACES_OTHER = 2
_NEUTRAL_PLACES = 6
_CHARGE_SUFFIX = re.compile(r"[+-]\d*$")
_LINE_BREAKS = "\n\r\t"


def _fail(where: str, message: str) -> ValueError:
    return ValueError(f"{where}: {message}")


def _object(value: object, where: str, keys: tuple[str, ...]) -> dict[str, Any]:
    """``value`` as a dict that has exactly ``keys``."""
    if not isinstance(value, dict):
        raise _fail(where, "must be an object.")
    missing = [k for k in keys if k not in value]
    if missing:
        raise _fail(where, f"is missing {', '.join(repr(k) for k in missing)}.")
    unknown = sorted(str(k) for k in value if k not in keys)
    if unknown:
        raise _fail(where, f"has unknown key(s) {', '.join(repr(k) for k in unknown)}.")
    return value


def _text(value: object, where: str, *, limit: int, multiline: bool = False) -> str | None:
    """Stripped text; blank text becomes None."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise _fail(where, "must be text or null.")
    for ch in value:
        code = ord(ch)
        if (code < 0x20 and not (multiline and ch in _LINE_BREAKS)) or code == 0x7F:
            raise _fail(where, "must not contain control characters"
                               + ("" if multiline else " or line breaks") + ".")
    text = value.strip()
    if multiline:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return None
    if len(text) > limit:
        raise _fail(where, f"is too long (limit {limit} characters).")
    return text


def _choice(value: object, where: str, allowed: tuple[str, ...]) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise _fail(where, f"must be one of {', '.join(allowed)} (or empty).")
    return value


def _number(value: object, where: str, *, places: int, low: float | None = None,
            high: float | None = None, low_open: bool = False) -> float | None:
    """A finite number rounded to ``places`` decimals, checked against its range
    AFTER rounding (so that a stored value is always valid again)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _fail(where, "must be a number or empty.")
    number = float(value)
    if not math.isfinite(number):
        raise _fail(where, "must be a finite number.")
    number = round(number, places) + 0.0          # + 0.0 turns -0.0 into 0.0
    too_low = low is not None and (number <= low if low_open else number < low)
    if too_low or (high is not None and number > high):
        if low is None:
            span = f"at most {high:g}"
        elif high is None:
            span = f"{'above' if low_open else 'at least'} {low:g}"
        else:
            span = f"{'above' if low_open else 'from'} {low:g} {'up to' if low_open else 'to'} {high:g}"
        raise _fail(where, f"must be {span}.")
    return number


def clean_publication_data(raw: object) -> dict[str, Any]:
    """A PublicationData object as it is stored (protocol.py, "Publication
    data"): every key present, no unknown keys, types and ranges checked,
    text stripped (blank text -> None), numbers rounded (``hrms.found`` to 4
    decimals, the others to 2). Cleaning cleaned data returns the same dict.

    Raises ``ValueError`` with a plain-English message that names the field.
    """
    data = _object(raw, "publication data", protocol.PUBLICATION_DATA_KEYS)

    h = _object(data["hrms"], "hrms", ("method", "ion", "found"))
    hrms = {
        "method": _choice(h["method"], "hrms.method", protocol.HRMS_METHODS),
        "ion": _choice(h["ion"], "hrms.ion", protocol.HRMS_ION_KEYS),
        "found": _number(h["found"], "hrms.found", places=_PLACES_FOUND, low=0,
                         high=protocol.MAX_MZ, low_open=True),
    }

    r = _object(data["rf"], "rf", ("value", "eluent"))
    rows = r["eluent"]
    if not isinstance(rows, list):
        raise _fail("rf.eluent", "must be a list.")
    if len(rows) > protocol.MAX_ELUENT_SOLVENTS:
        raise _fail("rf.eluent", f"may have at most {protocol.MAX_ELUENT_SOLVENTS} solvents.")
    eluent: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, 1):
        where = f"rf.eluent[{index}]"
        item = _object(row, where, ("solvent", "ratio"))
        solvent = _text(item["solvent"], f"{where}.solvent", limit=protocol.MAX_PUBLICATION_TEXT)
        if solvent is None:
            raise _fail(f"{where}.solvent", "must not be blank.")
        if solvent.casefold() in seen:
            raise _fail(f"{where}.solvent", f"{solvent!r} is listed twice.")
        seen.add(solvent.casefold())
        eluent.append({"solvent": solvent,
                       "ratio": _number(item["ratio"], f"{where}.ratio", places=_PLACES_OTHER,
                                        low=0, high=1000, low_open=True)})
    rf = {"value": _number(r["value"], "rf.value", places=_PLACES_OTHER, low=0, high=1,
                           low_open=True),
          "eluent": eluent}

    ir = _text(data["ir"], "ir", limit=protocol.MAX_IR_TEXT, multiline=True)

    o = _object(data["rotation"], "rotation", ("value", "temperature", "concentration", "solvent"))
    rotation = {
        "value": _number(o["value"], "rotation.value", places=_PLACES_OTHER,
                         low=-protocol.MAX_ROTATION, high=protocol.MAX_ROTATION),
        "temperature": _number(o["temperature"], "rotation.temperature", places=_PLACES_OTHER,
                               low=-100, high=200),
        "concentration": _number(o["concentration"], "rotation.concentration",
                                 places=_PLACES_OTHER, low=0, high=100, low_open=True),
        "solvent": _text(o["solvent"], "rotation.solvent", limit=protocol.MAX_PUBLICATION_TEXT),
    }

    a = _object(data["appearance"], "appearance", ("state", "color"))
    appearance = {
        "state": _choice(a["state"], "appearance.state", protocol.APPEARANCE_STATES),
        "color": _choice(a["color"], "appearance.color", protocol.APPEARANCE_COLORS),
    }

    m = _object(data["melting_point"], "melting_point", ("from", "to", "decomposes"))
    start = _number(m["from"], "melting_point.from", places=_PLACES_OTHER, low=-100, high=600)
    end = _number(m["to"], "melting_point.to", places=_PLACES_OTHER, low=-100, high=600)
    if start is not None and end is not None and end < start:
        raise _fail("melting_point.to", "must not be below melting_point.from.")
    if not isinstance(m["decomposes"], bool):
        raise _fail("melting_point.decomposes", "must be true or false.")
    melting_point = {"from": start, "to": end, "decomposes": m["decomposes"]}

    return {"hrms": hrms, "rf": rf, "ir": ir, "rotation": rotation, "appearance": appearance,
            "melting_point": melting_point}


def _missing_keys(data: dict[str, Any] | None, optical_status: str) -> dict[str, bool]:
    """Which keys of ``PUBLICATION_MISSING_LABELS`` are missing (True) and which
    are given or not required (False)."""
    chiral = optical_status == "chiral"
    if data is None:
        missing = {key: True for key in protocol.PUBLICATION_MISSING_LABELS if key != "rf.ratio"}
        missing["rf.ratio"] = False
        for key in protocol.PUBLICATION_MISSING_LABELS:
            if key.startswith("rotation.") and not chiral:
                missing[key] = False
        return missing
    hrms, rf, rotation = data["hrms"], data["rf"], data["rotation"]
    appearance, mp = data["appearance"], data["melting_point"]
    solvents = len(rf["eluent"])
    missing = {
        "hrms.method": hrms["method"] is None,
        "hrms.ion": hrms["ion"] is None,
        "hrms.found": hrms["found"] is None,
        "rf.value": rf["value"] is None,
        "rf.eluent": solvents == 0,
        "rf.ratio": solvents >= 2 and any(row["ratio"] is None for row in rf["eluent"]),
        "ir": data["ir"] is None,
        "appearance.state": appearance["state"] is None,
        "appearance.color": appearance["color"] is None,
        "melting_point": (appearance["state"] is None
                          or appearance["state"] in protocol.MP_REQUIRED_STATES)
                         and mp["from"] is None,
    }
    for key in ("value", "temperature", "concentration", "solvent"):
        missing[f"rotation.{key}"] = chiral and rotation[key] is None
    return missing


def completeness(data: dict[str, Any] | None, optical_status: str) -> dict[str, Any]:
    """``{"complete", "groups", "missing"}`` of stored (cleaned) data, or of no
    data (None), by the rules of protocol.py, "Publication data".
    ``optical_status`` is ``chem.optical_activity``'s answer: only ``"chiral"``
    asks for an optical rotation."""
    missing = _missing_keys(data, optical_status)
    required = {
        "rotation": optical_status == "chiral",
        "melting_point": data is None or data["appearance"]["state"] is None
                         or data["appearance"]["state"] in protocol.MP_REQUIRED_STATES,
    }
    groups: dict[str, str] = {}
    for group in protocol.PUBLICATION_GROUPS:
        if not required.get(group, True):
            groups[group] = "not_required"
        elif any(flag for key, flag in missing.items() if key.split(".")[0] == group):
            groups[group] = "missing"
        else:
            groups[group] = "ok"
    items = [{"key": key, "group": key.split(".")[0], "label": label}
             for key, label in protocol.PUBLICATION_MISSING_LABELS.items() if missing[key]]
    return {"complete": not items, "groups": groups, "missing": items}


def neutral_mass(molfile: str) -> dict[str, Any] | None:
    """M for HRMS: the largest fragment of the drawing (most heavy atoms; on a
    tie the heavier one, then the first), as ``{"formula", "monoisotopic_mass",
    "charge", "fragments"}``; None when the molfile cannot be read.

    ``formula`` is RDKit's Hill formula of the fragment without its charge
    sign. ``monoisotopic_mass`` is RDKit's exact mass of the fragment as it is
    drawn (hydrogens implied by the valences included), rounded to 5
    decimals. For a CHARGED fragment this is what RDKit reports, i.e. with the
    mass of the electrons that the charge removes or adds already taken into
    account, and ``charge`` is the fragment's formal charge; for the usual
    neutral fragment (``charge`` 0) nothing needs correcting. ``fragments``
    counts every fragment of the drawing, so a salt says 2 and its counter
    ion is left out.
    """
    if not isinstance(molfile, str) or not molfile.strip():
        return None
    try:
        from rdkit import Chem
        from rdkit.Chem import rdMolDescriptors

        mol = Chem.MolFromMolBlock(molfile)
        if mol is None or mol.GetNumAtoms() == 0:
            return None
        parts = Chem.GetMolFrags(mol, asMols=True)
        best = max(range(len(parts)),
                   key=lambda i: (parts[i].GetNumHeavyAtoms(),
                                  rdMolDescriptors.CalcExactMolWt(parts[i]), -i))
        main = parts[best]
        formula = _CHARGE_SUFFIX.sub("", rdMolDescriptors.CalcMolFormula(main))
        return {
            "formula": formula,
            "monoisotopic_mass": round(rdMolDescriptors.CalcExactMolWt(main), _NEUTRAL_PLACES),
            "charge": sum(atom.GetFormalCharge() for atom in main.GetAtoms()),
            "fragments": len(parts),
        }
    except Exception:       # RDKit raises plain exceptions for broken input
        return None


_FORMULA = re.compile(r"(?:[A-Z][a-z]?[0-9]*)+")
_ELEMENT_COUNT = re.compile(r"([A-Z][a-z]?)([0-9]*)")


def _ion_counts(neutral_formula: object, ion_key: object) -> dict[str, int] | None:
    """Element counts of the ion of M, or None (see :func:`ion_formula`)."""
    if not isinstance(neutral_formula, str) or not isinstance(ion_key, str):
        return None
    ion = protocol.HRMS_IONS.get(ion_key)
    if ion is None or _FORMULA.fullmatch(neutral_formula) is None:
        return None
    counts: dict[str, int] = {}
    for element, number in _ELEMENT_COUNT.findall(neutral_formula):
        counts[element] = counts.get(element, 0) + (int(number) if number else 1)
    for element, delta in ion[2].items():
        if element not in protocol.ION_ELEMENT_MASSES:
            return None
        counts[element] = counts.get(element, 0) + delta
        if counts[element] < 0:
            return None
    return counts


def ion_formula(neutral_formula: str, ion_key: str) -> str | None:
    """The Hill formula of the ion of M named by ``ion_key`` (a key of
    ``protocol.HRMS_IONS``): the neutral formula plus the element delta of the
    ion, without the charge sign ("C8H11N" + "M+H" -> "C8H12N"). Hill order:
    C, then H, then the other elements alphabetically (all alphabetically
    without carbon). None when the formula is not a plain Hill formula
    (charges, dots, brackets), the key is unknown or the ion would remove an
    atom M does not have. Same rules as ``computeIon`` of the extension."""
    counts = _ion_counts(neutral_formula, ion_key)
    if counts is None:
        return None
    present = [e for e, n in counts.items() if n > 0]
    if "C" in present:
        order = ["C"] + (["H"] if "H" in present else []) \
            + sorted(e for e in present if e not in ("C", "H"))
    else:
        order = sorted(present)
    return "".join(e if counts[e] == 1 else f"{e}{counts[e]}" for e in order)


def ion_mz(neutral: dict[str, Any] | None, ion_key: str) -> float | None:
    """The calculated m/z of the ion of M named by ``ion_key``: M's
    monoisotopic mass + the mass of every element the ion adds (or minus every
    one it removes) - charge x the electron mass (the charge is 1 or -1, so
    that is also m/z). ``neutral`` is :func:`neutral_mass`'s answer. Full
    precision (shown with 4 decimals). None without a neutral mass, for a
    charged M, or when :func:`ion_formula` says the ion cannot be formed."""
    if not isinstance(neutral, dict) or neutral.get("charge") != 0:
        return None
    mass = neutral.get("monoisotopic_mass")
    if isinstance(mass, bool) or not isinstance(mass, (int, float)):
        return None
    if ion_formula(neutral.get("formula"), ion_key) is None:      # type: ignore[arg-type]
        return None
    _label, charge, delta = protocol.HRMS_IONS[ion_key]
    total = float(mass)
    for element, count in delta.items():
        total += count * protocol.ION_ELEMENT_MASSES[element]
    return total - charge * protocol.ELECTRON_MASS
