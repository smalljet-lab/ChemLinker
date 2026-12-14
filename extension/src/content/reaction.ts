/**
 * Pure helpers about the reaction an experiment page shows: checking the page
 * bridge's `reaction` answer (untrusted text from the page), turning it into
 * the `reaction` object of `set_reaction`, and the signature that tells
 * whether the page shows something else than what was sent. No DOM.
 *
 * Conversion rules (`toReactionData`):
 * - an amount is a number only when its text is a plain number ("2313",
 *   "0,915", "1.000"); anything else (empty, "~5", "1e3") is null;
 * - the units of both the actual and the planned amounts are the units the
 *   grid header shows (`page.units`);
 * - a row's structure is the molfile read for its handle, or null (none
 *   drawn, or it could not be read);
 * - texts are one line, at most MAX_REACTION_TEXT characters; lists at most
 *   MAX_REACTION_ROWS items (the host refuses more);
 * - long texts (procedure, observation, theoretical background, special
 *   risks, how to quench, notes) keep line breaks ("\n") and tabs, other
 *   control characters are removed, at most MAX_REACTION_LONG_TEXT characters;
 * - the products' structures come from the same molfiles (by handle), their
 *   units from the products grid header (`page.productUnits`); a row's
 *   concentration unit is the reactants grid's (`page.concentrationUnit`);
 * - `details.created` is passed only in the form "2026-11-18T18:48:23+01:00";
 *   `details` is null when the page shows none of its fields, `safety` likewise.
 */

import type { PageAmounts, PageComponent, PageDetails, PageProduct, PageReaction } from "../shared/bridge";
import {
  MAX_PRODUCT_INDEX,
  MAX_REACTION_LONG_TEXT,
  MAX_REACTION_NUMBER,
  MAX_REACTION_ROWS,
  MAX_REACTION_TEXT,
  MAX_STRUCTURE_CHARS,
  type ReactionAmounts,
  type ReactionComponent,
  type ReactionData,
  type ReactionDetails,
  type ReactionProduct,
  type ReactionSafety,
  type ReactionSolvent,
} from "../shared/protocol";

/** Rows and texts larger than this in a bridge answer make it unreadable (the bridge itself clips below). */
const MAX_BRIDGE_ROWS = 500;
const MAX_BRIDGE_TEXT = 5000;
const MAX_BRIDGE_LONG_TEXT = 2 * MAX_REACTION_LONG_TEXT;

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

const isText = (v: unknown): v is string | null => v === null || (typeof v === "string" && v.length <= MAX_BRIDGE_TEXT);
const isLongText = (v: unknown): v is string | null => v === null || (typeof v === "string" && v.length <= MAX_BRIDGE_LONG_TEXT);
const isFlag = (v: unknown): v is boolean | null => v === null || typeof v === "boolean";
const isRow = (v: unknown): v is number => typeof v === "number" && Number.isSafeInteger(v) && v >= 1;
const allText = (v: Record<string, unknown>, keys: readonly string[]): boolean => keys.every((k) => isText(v[k]));

function isPageAmounts(v: unknown): v is PageAmounts {
  return isRecord(v) && isText(v.eq) && isText(v.n) && isText(v.m) && isText(v.v);
}

const COMPONENT_TEXTS = [
  "handle", "name", "formula", "cas", "sourceRef", "sourceCode", "mw", "concentration", "density", "comment",
  "remaining", "hazardCodes", "hStatements", "pStatements", "container", "containerCode", "chemicalRef",
] as const;

function isPageComponent(v: unknown): v is PageComponent {
  return (
    isRecord(v) &&
    isRow(v.row) &&
    allText(v, COMPONENT_TEXTS) &&
    isLongText(v.smiles) &&
    isPageAmounts(v.actual) &&
    isPageAmounts(v.planned)
  );
}

const PRODUCT_TEXTS = [
  "handle", "name", "formula", "cas", "mw", "eq", "n", "grade", "m", "yieldAnalytical", "yieldIsolated",
  "comment", "lotNo", "hazardCodes", "hStatements", "pStatements",
] as const;

function isPageProduct(v: unknown): v is PageProduct {
  return isRecord(v) && isRow(v.row) && allText(v, PRODUCT_TEXTS) && isLongText(v.smiles);
}

const DETAILS_TEXTS = [
  "title", "carriedOutBy", "created", "labJournal", "project", "reactionType", "reactionStatus", "documentStatus",
  "duration", "pressure", "pressureUnit", "pressureAtTemperature", "pressureAtTemperatureUnit", "gas",
] as const;
const DETAILS_LONG_TEXTS = ["procedure", "observation", "theoreticalBackground"] as const;
const SAFETY_FLAGS = ["overnight", "reflux", "heatingStirring", "vacuumPump", "cryostat"] as const;
const SAFETY_TEXTS = ["gasPressure", "gasPressureUnit", "room", "hood", "electricalOther"] as const;
const SAFETY_LONG_TEXTS = ["specialRisks", "howToQuench", "notes"] as const;

function isPageDetails(v: unknown): v is PageDetails {
  if (!isRecord(v) || !allText(v, DETAILS_TEXTS) || !DETAILS_LONG_TEXTS.every((k) => isLongText(v[k])) || !isFlag(v.productRetained)) {
    return false;
  }
  const s = v.safety;
  return (
    isRecord(s) &&
    SAFETY_FLAGS.every((k) => isFlag(s[k])) &&
    allText(s, SAFETY_TEXTS) &&
    SAFETY_LONG_TEXTS.every((k) => isLongText(s[k]))
  );
}

function isSolvent(v: unknown): v is PageReaction["solvents"][number] {
  return isRecord(v) && typeof v.name === "string" && v.name.length <= MAX_BRIDGE_TEXT && isText(v.volume) && isText(v.unit);
}

function isList<T>(v: unknown, item: (x: unknown) => x is T): v is T[] {
  return Array.isArray(v) && v.length <= MAX_BRIDGE_ROWS && v.every(item);
}

/** The bridge's `reaction` answer when it has the documented shape; null otherwise. */
export function readPageReaction(v: unknown): PageReaction | null {
  if (!isRecord(v)) return null;
  const units = v.units;
  const ref = v.referenceAmount;
  const productUnits = v.productUnits;
  const ok =
    typeof v.readOnly === "boolean" &&
    (v.amountsShown === null || v.amountsShown === "actual" || v.amountsShown === "planned") &&
    isRecord(units) &&
    isText(units.n) &&
    isText(units.m) &&
    isText(units.v) &&
    isList(v.reactants, isPageComponent) &&
    isList(v.reagents, isPageComponent) &&
    isList(v.solvents, isSolvent) &&
    isText(v.temperature) &&
    (ref === null || (isRecord(ref) && typeof ref.value === "string" && ref.value.length <= MAX_BRIDGE_TEXT && isText(ref.unit))) &&
    isText(v.concentrationUnit) &&
    isRecord(productUnits) &&
    isText(productUnits.n) &&
    isText(productUnits.m) &&
    isList(v.products, isPageProduct) &&
    isPageDetails(v.details);
  return ok ? (v as unknown as PageReaction) : null;
}

// ------------------------------------------------------------------ conversion

const NUMBER = /^\d+(?:[.,]\d+)?$/;

/** A plain number as the grid shows it ("2313", "0,915"); anything else null. */
export function parseAmount(text: string | null | undefined): number | null {
  if (typeof text !== "string") return null;
  const value = text.trim();
  if (!NUMBER.test(value)) return null;
  const number = Number(value.replace(",", "."));
  return Number.isFinite(number) && number >= 0 && number <= MAX_REACTION_NUMBER ? number : null;
}

/** One line (control characters become spaces), trimmed, at most MAX_REACTION_TEXT characters; empty -> null. */
export function reactionText(text: string | null | undefined): string | null {
  if (typeof text !== "string") return null;
  // eslint-disable-next-line no-control-regex
  const line = text.replace(/[\u0000-\u001f\u007f]+/g, " ").trim().slice(0, MAX_REACTION_TEXT).trim();
  return line === "" ? null : line;
}

/**
 * A long text: line breaks ("\n"; CR LF and CR become "\n") and tabs kept,
 * other control characters removed, trimmed, at most MAX_REACTION_LONG_TEXT
 * characters; empty -> null.
 */
export function reactionLongText(text: string | null | undefined): string | null {
  if (typeof text !== "string") return null;
  const value = text
    .replace(/\r\n?/g, "\n")
    // eslint-disable-next-line no-control-regex
    .replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, "")
    .trim()
    .slice(0, MAX_REACTION_LONG_TEXT)
    .trim();
  return value === "" ? null : value;
}

/** The SMILES the page states, whole (one line, at most MAX_REACTION_LONG_TEXT characters: never clipped); else null. */
function elnSmiles(text: string | null | undefined): string | null {
  if (typeof text !== "string") return null;
  const value = text.trim();
  // eslint-disable-next-line no-control-regex
  if (value === "" || value.length > MAX_REACTION_LONG_TEXT || /[\u0000-\u001f\u007f]/.test(value)) return null;
  return value;
}

const CREATED = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})[+-](\d{2}):(\d{2})$/;

/** "2026-11-18T18:48:23+01:00" when it is that form and a real date and time (the host refuses others); else null. */
export function createdText(text: string | null | undefined): string | null {
  if (typeof text !== "string") return null;
  const m = CREATED.exec(text);
  if (!m) return null;
  const [year, month, day, hours, minutes, seconds, offsetHours, offsetMinutes] = m.slice(1).map(Number) as [
    number, number, number, number, number, number, number, number,
  ];
  const last = new Date(0);
  last.setUTCFullYear(year, month, 0); // day 0 of the next month: the last day of this one
  const daysInMonth = last.getUTCDate();
  const ok =
    year >= 1 &&
    month >= 1 &&
    month <= 12 &&
    day >= 1 &&
    day <= daysInMonth &&
    hours <= 23 &&
    minutes <= 59 &&
    seconds <= 59 &&
    offsetHours <= 23 &&
    offsetMinutes <= 59;
  return ok ? text : null;
}

/** A molfile the host accepts (newlines and tabs only), else null. */
function usableMolfile(molfile: string | null | undefined): string | null {
  if (typeof molfile !== "string" || molfile.trim() === "" || molfile.length > MAX_STRUCTURE_CHARS) return null;
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(molfile)) return null;
  return molfile;
}

export type MolfilesByHandle = ReadonlyMap<string, string | null> | Readonly<Record<string, string | null>>;

function molfileOf(molfiles: MolfilesByHandle, handle: string | null): string | null {
  if (handle === null) return null;
  if (molfiles instanceof Map) return usableMolfile(molfiles.get(handle));
  const record = molfiles as Readonly<Record<string, string | null>>;
  return Object.prototype.hasOwnProperty.call(record, handle) ? usableMolfile(record[handle]) : null;
}

function amounts(page: PageAmounts, units: PageReaction["units"]): ReactionAmounts {
  return {
    eq: parseAmount(page.eq),
    n: parseAmount(page.n),
    n_unit: reactionText(units.n),
    m: parseAmount(page.m),
    m_unit: reactionText(units.m),
    v: parseAmount(page.v),
    v_unit: reactionText(units.v),
  };
}

function components(rows: readonly PageComponent[], page: PageReaction, molfiles: MolfilesByHandle): ReactionComponent[] {
  const out: ReactionComponent[] = [];
  for (const row of rows) {
    if (out.length >= MAX_REACTION_ROWS) break;
    if (!Number.isSafeInteger(row.row) || row.row < 1 || row.row > MAX_PRODUCT_INDEX) continue;
    out.push({
      row: row.row,
      name: reactionText(row.name),
      formula: reactionText(row.formula),
      cas: reactionText(row.cas),
      source_experiment_ref: reactionText(row.sourceRef),
      source_experiment_code: reactionText(row.sourceCode),
      molfile: molfileOf(molfiles, row.handle),
      actual: amounts(row.actual, page.units),
      planned: amounts(row.planned, page.units),
      eln_smiles: elnSmiles(row.smiles),
      mw: parseAmount(row.mw),
      concentration: parseAmount(row.concentration),
      concentration_unit: reactionText(page.concentrationUnit),
      density: parseAmount(row.density),
      comment: reactionText(row.comment),
      remaining_percent: parseAmount(row.remaining),
      container: reactionText(row.container),
      container_code: reactionText(row.containerCode),
      chemical_ref: reactionText(row.chemicalRef),
      hazard_codes: reactionText(row.hazardCodes),
      h_statements: reactionText(row.hStatements),
      p_statements: reactionText(row.pStatements),
    });
  }
  return out;
}

function products(page: PageReaction, molfiles: MolfilesByHandle): ReactionProduct[] {
  const out: ReactionProduct[] = [];
  for (const row of page.products) {
    if (out.length >= MAX_REACTION_ROWS) break;
    if (!Number.isSafeInteger(row.row) || row.row < 1 || row.row > MAX_PRODUCT_INDEX) continue;
    out.push({
      row: row.row,
      name: reactionText(row.name),
      formula: reactionText(row.formula),
      cas: reactionText(row.cas),
      molfile: molfileOf(molfiles, row.handle),
      eln_smiles: elnSmiles(row.smiles),
      mw: parseAmount(row.mw),
      eq: parseAmount(row.eq),
      n: parseAmount(row.n),
      n_unit: reactionText(page.productUnits.n),
      m: parseAmount(row.m),
      m_unit: reactionText(page.productUnits.m),
      grade: parseAmount(row.grade),
      yield_analytical: parseAmount(row.yieldAnalytical),
      yield_isolated: parseAmount(row.yieldIsolated),
      comment: reactionText(row.comment),
      lot_no: reactionText(row.lotNo),
      hazard_codes: reactionText(row.hazardCodes),
      h_statements: reactionText(row.hStatements),
      p_statements: reactionText(row.pStatements),
    });
  }
  return out;
}

const allNull = (record: object): boolean => Object.values(record).every((v) => v === null);
const flagOf = (v: boolean | null): boolean | null => (v === true || v === false ? v : null);

/** The experiment's other fields; null when the page shows none of them. */
function details(page: PageDetails): ReactionDetails | null {
  const s = page.safety;
  const safety: ReactionSafety = {
    overnight: flagOf(s.overnight),
    reflux: flagOf(s.reflux),
    heating_stirring: flagOf(s.heatingStirring),
    vacuum_pump: flagOf(s.vacuumPump),
    cryostat: flagOf(s.cryostat),
    gas_pressure: reactionText(s.gasPressure),
    gas_pressure_unit: reactionText(s.gasPressureUnit),
    room: reactionText(s.room),
    hood: reactionText(s.hood),
    electrical_other: reactionText(s.electricalOther),
    special_risks: reactionLongText(s.specialRisks),
    how_to_quench: reactionLongText(s.howToQuench),
    notes: reactionLongText(s.notes),
  };
  const out: ReactionDetails = {
    title: reactionText(page.title),
    carried_out_by: reactionText(page.carriedOutBy),
    created: createdText(page.created),
    lab_journal: reactionText(page.labJournal),
    project: reactionText(page.project),
    reaction_type: reactionText(page.reactionType),
    reaction_status: reactionText(page.reactionStatus),
    document_status: reactionText(page.documentStatus),
    duration: reactionText(page.duration),
    pressure: reactionText(page.pressure),
    pressure_unit: reactionText(page.pressureUnit),
    pressure_at_temperature: reactionText(page.pressureAtTemperature),
    pressure_at_temperature_unit: reactionText(page.pressureAtTemperatureUnit),
    gas: reactionText(page.gas),
    product_retained: flagOf(page.productRetained),
    procedure: reactionLongText(page.procedure),
    observation: reactionLongText(page.observation),
    theoretical_background: reactionLongText(page.theoreticalBackground),
    safety: allNull(safety) ? null : safety,
  };
  return allNull(out) ? null : out;
}

/** The `reaction` of `set_reaction` for what the page shows (see the module rules). */
export function toReactionData(page: PageReaction, molfiles: MolfilesByHandle): ReactionData {
  const solvents: ReactionSolvent[] = [];
  for (const s of page.solvents) {
    if (solvents.length >= MAX_REACTION_ROWS) break;
    const name = reactionText(s.name);
    if (name === null) continue;
    solvents.push({ name, volume: parseAmount(s.volume), unit: reactionText(s.unit) });
  }
  const refValue = page.referenceAmount ? parseAmount(page.referenceAmount.value) : null;
  return {
    reactants: components(page.reactants, page, molfiles),
    reagents: components(page.reagents, page, molfiles),
    products: products(page, molfiles),
    solvents,
    temperature: reactionText(page.temperature),
    reference_amount: refValue === null ? null : { value: refValue, unit: reactionText(page.referenceAmount!.unit) },
    amounts_shown: page.amountsShown,
    details: details(page.details),
  };
}

/**
 * Changes whenever what the page shows about the reaction changes: the
 * answer without the row handles (reactants, reagents and products) (ZK gives rows new DOM ids when it renders
 * them again; that alone changes nothing). The `smiles` attributes stay in:
 * they change with the drawn structures.
 */
export function reactionSignature(page: PageReaction): string {
  const strip = <T extends { handle: string | null }>(rows: readonly T[]) => rows.map(({ handle: _handle, ...rest }) => rest);
  return JSON.stringify({
    ...page,
    reactants: strip(page.reactants),
    reagents: strip(page.reagents),
    products: strip(page.products),
  });
}

/** The handles of the rows whose structure is to be read, in page order (reactants, reagents, then products), without repeats. */
export function rowHandles(page: PageReaction): string[] {
  const out: string[] = [];
  for (const row of [
    ...page.reactants.slice(0, MAX_REACTION_ROWS),
    ...page.reagents.slice(0, MAX_REACTION_ROWS),
    ...page.products.slice(0, MAX_REACTION_ROWS),
  ]) {
    if (row.handle !== null && row.handle !== "" && !out.includes(row.handle)) out.push(row.handle);
  }
  return out;
}

/**
 * The largest `set_reaction` params this side sends, in bytes of JSON. The
 * host refuses a request frame over 1 MiB (MAX_REQUEST_BYTES in
 * protocol.py) and stops, which fails every other request waiting on it;
 * 16 KiB stay free for the request envelope (id, version, op).
 */
export const MAX_SET_REACTION_BYTES = 1024 * 1024 - 16 * 1024;

/** The size of `value` as UTF-8 JSON, in bytes (what goes over native messaging). */
export function jsonBytes(value: unknown): number {
  return new TextEncoder().encode(JSON.stringify(value)).length;
}

/**
 * `params` made small enough to send: while its JSON is over `maxBytes`,
 * the largest structure (molfile) left, of a reactant, reagent or product,
 * is replaced by null. Gives the params
 * to send (a copy when something was dropped) and how many structures were
 * dropped; null when even without any structure it is too large.
 */
export function fitSetReaction<T extends { reaction: ReactionData }>(
  params: T,
  maxBytes: number = MAX_SET_REACTION_BYTES,
): { params: T; dropped: number } | null {
  if (jsonBytes(params) <= maxBytes) return { params, dropped: 0 };
  const reaction: ReactionData = {
    ...params.reaction,
    reactants: params.reaction.reactants.map((c) => ({ ...c })),
    reagents: params.reaction.reagents.map((c) => ({ ...c })),
    products: (params.reaction.products ?? []).map((p) => ({ ...p })),
  };
  const fitted: T = { ...params, reaction };
  const withStructure = [...reaction.reactants, ...reaction.reagents, ...reaction.products]
    .filter((c: { molfile: string | null }) => typeof c.molfile === "string")
    .sort((a, b) => b.molfile!.length - a.molfile!.length);
  let dropped = 0;
  for (const component of withStructure) {
    component.molfile = null;
    dropped += 1;
    if (jsonBytes(fitted) <= maxBytes) return { params: fitted, dropped };
  }
  return null;
}
