import { describe, expect, it } from "vitest";
import {
  appearanceLine,
  computeIon,
  eluentText,
  emptyPublicationData,
  formatMz,
  formatPpm,
  hillFormula,
  hrmsLine,
  meltingPointLine,
  parseFormula,
  ppmError,
  rfLine,
  rotationLine,
} from "../src/shared/publication";
import { HRMS_ION_KEYS, HRMS_IONS, type NeutralMass, type PublicationData } from "../src/shared/protocol";
import { isResultOf } from "../src/content/validate";
import { completePublicationState, publicationRow, publicationState } from "./publication-fixtures";

// Reference values from RDKit (ExactMolWt includes the electron mass of ions).
const AMINE: NeutralMass = { formula: "C8H11N", monoisotopic_mass: 121.0891, charge: 0, fragments: 1 };
const AMINE_EXACT: NeutralMass = { ...AMINE, monoisotopic_mass: 121.089149 };

function data(patch: Partial<PublicationData>): PublicationData {
  return { ...emptyPublicationData(), ...patch };
}

describe("formula helpers", () => {
  it("parses and rebuilds Hill formulas", () => {
    expect(parseFormula("C8H11N")).toEqual({ C: 8, H: 11, N: 1 });
    expect(parseFormula("C2H6O")).toEqual({ C: 2, H: 6, O: 1 });
    expect(parseFormula("ClNa")).toEqual({ Cl: 1, Na: 1 });
    expect(parseFormula("C2H7N.ClH")).toBeNull();
    expect(parseFormula("C8H12N+")).toBeNull();
    expect(parseFormula("")).toBeNull();
    expect(hillFormula({ H: 12, N: 1, C: 8 })).toBe("C8H12N");
    expect(hillFormula({ Na: 1, Cl: 1, H: 0 })).toBe("ClNa");
    expect(hillFormula({ C: 1, O: 2, H: 1, Br: 1 })).toBe("CHBrO2");
  });
});

describe("computeIon", () => {
  it("[M+H]+ matches RDKit's protonated mass", () => {
    const ion = computeIon(AMINE_EXACT, "M+H")!;
    expect(ion.formula).toBe("C8H12N");
    expect(ion.charge).toBe(1);
    expect(ion.mz).toBeCloseTo(122.096426, 5);
    expect(formatMz(ion.mz)).toBe("122.0964");
  });

  it("[M+Na]+ matches RDKit (Na+ = 22.98922070)", () => {
    expect(computeIon(AMINE_EXACT, "M+Na")!.mz).toBeCloseTo(121.089149 + 22.9892207, 6);
  });

  it("radical ions only remove or add an electron", () => {
    expect(computeIon(AMINE, "M+.")!.mz).toBeCloseTo(121.0891 - 0.000548579909, 9);
    expect(computeIon(AMINE, "M-.")!.mz).toBeCloseTo(121.0891 + 0.000548579909, 9);
    expect(computeIon(AMINE, "M+.")!.formula).toBe("C8H11N");
  });

  it("negative ions", () => {
    const deprot = computeIon(AMINE, "M-H")!;
    expect(deprot.formula).toBe("C8H10N");
    expect(deprot.charge).toBe(-1);
    expect(deprot.mz).toBeCloseTo(121.0891 - 1.00782503223 + 0.000548579909, 9);
    expect(computeIon(AMINE, "M+HCOO")!.formula).toBe("C9H12NO2");
    expect(computeIon(AMINE, "M+CH3COO")!.formula).toBe("C10H14NO2");
    expect(computeIon(AMINE, "M+Cl")!.formula).toBe("C8H11ClN");
  });

  it("every ion of the contract can be computed", () => {
    for (const key of HRMS_ION_KEYS) expect(computeIon(AMINE, key), key).not.toBeNull();
    expect(HRMS_ION_KEYS.filter((k) => HRMS_IONS[k].charge === 1)).toHaveLength(5);
    expect(HRMS_ION_KEYS.filter((k) => HRMS_IONS[k].charge === -1)).toHaveLength(5);
  });

  it("refuses what it cannot compute", () => {
    expect(computeIon(null, "M+H")).toBeNull();
    expect(computeIon(AMINE, null)).toBeNull();
    expect(computeIon({ ...AMINE, charge: 1 }, "M+H")).toBeNull();
    expect(computeIon({ ...AMINE, formula: "CCl4", monoisotopic_mass: 151.875 }, "M-H")).toBeNull();
    expect(computeIon({ ...AMINE, formula: "C2H7N.ClH" }, "M+H")).toBeNull();
  });
});

describe("ppm", () => {
  it("computes and formats the deviation", () => {
    const ppm = ppmError(122.0964, 122.0965);
    expect(ppm).toBeCloseTo(0.819, 3);
    expect(formatPpm(ppm)).toBe("+0.8 ppm");
    expect(formatPpm(-1.24)).toBe("\u22121.2 ppm");
  });
});

describe("summary lines", () => {
  it("HRMS", () => {
    const d = data({ hrms: { method: "ESI", ion: "M+H", found: 122.0965 } });
    expect(hrmsLine(d, AMINE_EXACT)).toBe("HRMS (ESI) m/z: [M+H]+ calcd for C8H12N+ 122.0964; found 122.0965.");
    expect(hrmsLine(emptyPublicationData(), AMINE)).toBe("");
    expect(hrmsLine(null, AMINE)).toBe("");
    expect(hrmsLine(data({ hrms: { method: "EI", ion: null, found: null } }), AMINE)).toBe("HRMS (EI) m/z:");
  });

  it("Rf and eluent", () => {
    expect(eluentText([{ solvent: "hexane", ratio: 4 }, { solvent: "EtOAc", ratio: 1 }])).toBe("hexane/EtOAc 4:1");
    expect(eluentText([{ solvent: "EtOAc", ratio: null }])).toBe("EtOAc");
    expect(eluentText([{ solvent: "hexane", ratio: 4 }, { solvent: "EtOAc", ratio: null }])).toBe("hexane/EtOAc");
    expect(eluentText([{ solvent: " ", ratio: 1 }])).toBe("");
    expect(rfLine(data({ rf: { value: 0.35, eluent: [{ solvent: "pentane", ratio: 10 }, { solvent: "Et2O", ratio: 1 }] } })))
      .toBe("Rf = 0.35 (pentane/Et2O 10:1)");
    expect(rfLine(data({ rf: { value: 0.2, eluent: [] } }))).toBe("Rf = 0.2");
    expect(rfLine(emptyPublicationData())).toBe("");
  });

  it("rotation", () => {
    const d = data({ rotation: { value: -12.3, temperature: 20, concentration: 1, solvent: "CHCl3" } });
    expect(rotationLine(d)).toBe("[\u03b1]D20 = \u221212.3 (c 1.00, CHCl3)");
    expect(rotationLine(data({ rotation: { value: 5, temperature: null, concentration: null, solvent: null } })))
      .toBe("[\u03b1]D = +5");
    expect(rotationLine(emptyPublicationData())).toBe("");
  });

  it("appearance and melting point", () => {
    expect(appearanceLine(data({ appearance: { state: "oil", color: "colorless" } }))).toBe("colorless oil");
    expect(meltingPointLine(data({ melting_point: { from: 123, to: 125, decomposes: false } }))).toBe("mp 123\u2013125 \u00b0C");
    expect(meltingPointLine(data({ melting_point: { from: 88, to: null, decomposes: true } }))).toBe("mp 88 \u00b0C (dec.)");
    expect(meltingPointLine(emptyPublicationData())).toBe("");
  });
});


describe("result checks of the publication ops", () => {
  it("accepts well-formed answers of all three ops", () => {
    expect(isResultOf("publication", publicationState(), 1)).toBe(true);
    expect(isResultOf("set_publication", { ...completePublicationState(), changed: true }, 1)).toBe(true);
    const rows = [publicationRow(completePublicationState(), "a name"), publicationRow(publicationState())];
    expect(isResultOf("publications", { total: 2, complete: 1, offset: 0, limit: 1000, items: rows, warnings: [] }, 1)).toBe(true);
    expect(isResultOf("publications", { total: 0, complete: 0, offset: 0, limit: 1000, items: [], warnings: [] }, 1)).toBe(true);
  });

  it("refuses malformed answers", () => {
    const row = publicationRow(publicationState());
    const base = { total: 1, complete: 0, offset: 0, limit: 1000, warnings: [] };
    expect(isResultOf("publications", { ...base, items: [{ ...row, name: 5 }] }, 1)).toBe(false);
    expect(isResultOf("publications", { ...base, items: [{ ...row, holder: null }] }, 1)).toBe(false);
    expect(isResultOf("publications", { ...base, items: [{ ...row, optical: { status: "odd", label: "x" } }] }, 1)).toBe(false);
    expect(isResultOf("publications", { ...base, complete: "0", items: [] }, 1)).toBe(false);
    expect(isResultOf("set_publication", publicationState(), 1)).toBe(false);
  });
});
