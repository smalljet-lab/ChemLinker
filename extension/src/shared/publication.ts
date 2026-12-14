/**
 * Display helpers for "for_publi" (contract: protocol.py, "Publication data"):
 * the HRMS ion's formula and calculated m/z, the ppm deviation, and one-line
 * summaries of each group, shared by the panel's card and the catalogue page.
 * Completeness is decided by the host only (`PublicationState.status`).
 */

import {
  ELECTRON_MASS,
  HRMS_IONS,
  ION_ELEMENT_MASSES,
  type HrmsIonKey,
  type HrmsMethod,
  type NeutralMass,
  type PublicationData,
  type EluentRow,
} from "./protocol";

/** The ion usually measured with each method (preselected when a method is chosen). */
export const DEFAULT_ION_BY_METHOD: Readonly<Record<HrmsMethod, HrmsIonKey>> = {
  ESI: "M+H",
  APCI: "M+H",
  EI: "M+.",
};

/** Suggestions for the Rf eluent (free text stays allowed). */
export const ELUENT_SUGGESTIONS: readonly string[] = [
  "pentane", "hexane", "heptane", "cyclohexane", "petroleum ether", "EtOAc", "Et2O", "MTBE", "CH2Cl2",
  "CHCl3", "toluene", "acetone", "MeOH", "EtOH", "iPrOH", "MeCN", "THF", "Et3N", "AcOH", "NH3 (aq)",
];

/** Suggestions for the solvent of the optical rotation (free text stays allowed). */
export const ROTATION_SOLVENT_SUGGESTIONS: readonly string[] = [
  "CHCl3", "CH2Cl2", "MeOH", "EtOH", "acetone", "MeCN", "EtOAc", "THF", "toluene", "benzene", "DMSO", "H2O",
];

/** A PublicationData with nothing filled in. */
export function emptyPublicationData(): PublicationData {
  return {
    hrms: { method: null, ion: null, found: null },
    rf: { value: null, eluent: [] },
    ir: null,
    rotation: { value: null, temperature: null, concentration: null, solvent: null },
    appearance: { state: null, color: null },
    melting_point: { from: null, to: null, decomposes: false },
  };
}

const ELEMENT_RE = /([A-Z][a-z]?)(\d*)/g;

/** Element counts of a Hill formula such as "C8H11N"; null for anything else (charges, dots, brackets). */
export function parseFormula(formula: string): Record<string, number> | null {
  if (!/^(?:[A-Z][a-z]?\d*)+$/.test(formula)) return null;
  const counts: Record<string, number> = {};
  for (const m of formula.matchAll(ELEMENT_RE)) {
    const element = m[1] as string;
    const n = m[2] ? Number(m[2]) : 1;
    counts[element] = (counts[element] ?? 0) + n;
  }
  return counts;
}

/** Hill order: C, then H, then the rest alphabetically; without carbon all alphabetically. */
export function hillFormula(counts: Readonly<Record<string, number>>): string {
  const present = Object.keys(counts).filter((e) => (counts[e] ?? 0) > 0);
  const order = present.includes("C")
    ? ["C", ...(present.includes("H") ? ["H"] : []), ...present.filter((e) => e !== "C" && e !== "H").sort()]
    : [...present].sort();
  return order.map((e) => (counts[e] === 1 ? e : `${e}${counts[e]}`)).join("");
}

export interface IonResult {
  /** Hill formula of the ion, without the charge sign, e.g. "C8H12N". */
  formula: string;
  charge: 1 | -1;
  /** Calculated m/z (full precision; show with formatMz). */
  mz: number;
}

/**
 * The ion of M for HRMS, or null when it cannot be computed: no neutral
 * mass, a charged M, a formula that is not a plain Hill formula, or an ion
 * that removes an atom M does not have.
 */
export function computeIon(neutral: NeutralMass | null, ion: HrmsIonKey | null): IonResult | null {
  if (!neutral || !ion || neutral.charge !== 0) return null;
  const def = HRMS_IONS[ion];
  const counts = parseFormula(neutral.formula);
  if (!def || !counts) return null;
  let mass = neutral.monoisotopic_mass;
  for (const [element, n] of Object.entries(def.delta)) {
    const m = ION_ELEMENT_MASSES[element];
    if (m === undefined) return null;
    counts[element] = (counts[element] ?? 0) + n;
    if (counts[element] < 0) return null;
    mass += n * m;
  }
  mass -= def.charge * ELECTRON_MASS;
  return { formula: hillFormula(counts), charge: def.charge, mz: mass };
}

/** "+" or "−" (U+2212). */
export function chargeSign(charge: number): string {
  return charge > 0 ? "+" : "−";
}

/** m/z with 4 decimals. */
export function formatMz(mz: number): string {
  return mz.toFixed(4);
}

/** Deviation of found from calculated, in ppm. */
export function ppmError(calculated: number, found: number): number {
  return ((found - calculated) / calculated) * 1e6;
}

/** "+0.6 ppm" / "−1.2 ppm". */
export function formatPpm(ppm: number): string {
  const text = Math.abs(ppm).toFixed(1);
  return `${ppm < 0 ? "−" : "+"}${text} ppm`;
}

/** Number as typed by a chemist: no trailing zeros beyond what was stored. */
function num(n: number): string {
  return String(n);
}

/** "hexane/EtOAc 4:1"; one solvent: "EtOAc"; ratios missing: "hexane/EtOAc". */
export function eluentText(rows: readonly EluentRow[]): string {
  const named = rows.filter((r) => r.solvent.trim() !== "");
  if (named.length === 0) return "";
  const names = named.map((r) => r.solvent.trim()).join("/");
  if (named.length === 1 || named.some((r) => r.ratio === null)) return names;
  return `${names} ${named.map((r) => num(r.ratio as number)).join(":")}`;
}

/** "HRMS (ESI) m/z: [M+H]+ calcd for C8H12N+ 122.0964; found 122.0965." Parts that are missing are left out. */
export function hrmsLine(data: PublicationData | null, neutral: NeutralMass | null): string {
  if (!data) return "";
  const { method, ion, found } = data.hrms;
  if (!method && !ion && found === null) return "";
  const parts: string[] = [method ? `HRMS (${method}) m/z:` : "HRMS m/z:"];
  if (ion) parts.push(HRMS_IONS[ion].label);
  const calc = computeIon(neutral, ion);
  if (calc) parts.push(`calcd for ${calc.formula}${chargeSign(calc.charge)} ${formatMz(calc.mz)};`);
  if (found !== null) parts.push(`found ${formatMz(found)}.`);
  return parts.join(" ");
}

/** "Rf = 0.35 (hexane/EtOAc 4:1)". */
export function rfLine(data: PublicationData | null): string {
  if (!data || data.rf.value === null) return "";
  const eluent = eluentText(data.rf.eluent);
  return eluent ? `Rf = ${num(data.rf.value)} (${eluent})` : `Rf = ${num(data.rf.value)}`;
}

/** "[α]D20 = +12.3 (c 1.00, CHCl3)". */
export function rotationLine(data: PublicationData | null): string {
  if (!data || data.rotation.value === null) return "";
  const { value, temperature, concentration, solvent } = data.rotation;
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  const t = temperature !== null ? num(temperature) : "";
  const inside = [concentration !== null ? `c ${concentration.toFixed(2)}` : "", solvent ?? ""].filter(Boolean).join(", ");
  return `[α]D${t} = ${sign}${num(Math.abs(value))}${inside ? ` (${inside})` : ""}`;
}

/** "white crystalline solid" / "colorless oil". */
export function appearanceLine(data: PublicationData | null): string {
  if (!data) return "";
  return [data.appearance.color, data.appearance.state].filter(Boolean).join(" ");
}

/** "mp 123–125 °C (dec.)" / "mp 88 °C". */
export function meltingPointLine(data: PublicationData | null): string {
  if (!data || data.melting_point.from === null) return "";
  const { from, to, decomposes } = data.melting_point;
  const range = to !== null && to !== from ? `${num(from)}–${num(to)}` : num(from);
  return `mp ${range} °C${decomposes ? " (dec.)" : ""}`;
}

/** "IR (ATR) ..." is not assumed: the text is shown as typed. */
export function irLine(data: PublicationData | null): string {
  return data?.ir ? `IR: ${data.ir}` : "";
}
