/**
 * Shape checks for the "for_publi" answers (`publication`, `set_publication`)
 * and the `holder` of a `publication_taken` error. Shared by the background
 * (which must keep `holder` when it forwards an error) and the content script.
 */

import {
  APPEARANCE_COLORS,
  APPEARANCE_STATES,
  HRMS_ION_KEYS,
  HRMS_METHODS,
  OPTICAL_STATUSES,
  PUBLICATION_GROUPS,
  type PublicationData,
  type PublicationHolder,
  type PublicationRow,
  type PublicationsResult,
  type PublicationState,
  type SetPublicationResult,
} from "./protocol";

type Rec = Record<string, unknown>;

const isRec = (v: unknown): v is Rec => typeof v === "object" && v !== null && !Array.isArray(v);
const isStr = (v: unknown): v is string => typeof v === "string";
const isNullStr = (v: unknown): v is string | null => v === null || typeof v === "string";
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isNullNum = (v: unknown): v is number | null => v === null || isNum(v);
const oneOf = (list: readonly string[], v: unknown): boolean => typeof v === "string" && list.includes(v);
const nullOneOf = (list: readonly string[], v: unknown): boolean => v === null || oneOf(list, v);

/** The `holder` of a `publication_taken` error, or null when malformed. */
export function readPublicationHolder(value: unknown): PublicationHolder | null {
  if (!isRec(value) || !isStr(value.id) || !value.id || !isStr(value.experiment_ref)) return null;
  const code = isNullStr(value.experiment_code) ? value.experiment_code : null;
  const url = isNullStr(value.experiment_url) ? value.experiment_url : null;
  return { id: value.id, experiment_ref: value.experiment_ref, experiment_code: code ?? null, experiment_url: url ?? null };
}

export function isPublicationData(v: unknown): v is PublicationData {
  if (!isRec(v)) return false;
  const { hrms, rf, rotation, appearance, melting_point: mp } = v;
  if (!isRec(hrms) || !nullOneOf(HRMS_METHODS, hrms.method) || !nullOneOf(HRMS_ION_KEYS, hrms.ion) || !isNullNum(hrms.found)) return false;
  if (!isRec(rf) || !isNullNum(rf.value) || !Array.isArray(rf.eluent)) return false;
  if (!rf.eluent.every((r) => isRec(r) && isStr(r.solvent) && isNullNum(r.ratio))) return false;
  if (!isNullStr(v.ir)) return false;
  if (!isRec(rotation) || !isNullNum(rotation.value) || !isNullNum(rotation.temperature) || !isNullNum(rotation.concentration) || !isNullStr(rotation.solvent)) return false;
  if (!isRec(appearance) || !nullOneOf(APPEARANCE_STATES, appearance.state) || !nullOneOf(APPEARANCE_COLORS, appearance.color)) return false;
  return isRec(mp) && isNullNum(mp.from) && isNullNum(mp.to) && typeof mp.decomposes === "boolean";
}

export function isPublicationState(v: unknown): v is PublicationState {
  if (!isRec(v)) return false;
  if (!isStr(v.id) || !v.id || !isStr(v.core_stereo_id) || !isStr(v.experiment_ref)) return false;
  if (!isNullStr(v.experiment_code) || !isNullStr(v.experiment_url) || !isNum(v.product_index)) return false;
  if (typeof v.retired !== "boolean" || typeof v.selected !== "boolean" || !isNullStr(v.updated_at)) return false;
  if (v.data !== null && !isPublicationData(v.data)) return false;
  const status = v.status;
  if (!isRec(status) || typeof status.complete !== "boolean" || !isRec(status.groups)) return false;
  for (const g of PUBLICATION_GROUPS) if (!oneOf(["ok", "missing", "not_required"], status.groups[g])) return false;
  if (!Array.isArray(status.missing) || !status.missing.every((m) => isRec(m) && isStr(m.key) && isStr(m.group) && isStr(m.label))) return false;
  if (!isRec(v.optical) || !oneOf(OPTICAL_STATUSES, v.optical.status) || !isStr(v.optical.label)) return false;
  const n = v.neutral;
  if (n !== null && !(isRec(n) && isStr(n.formula) && isNum(n.monoisotopic_mass) && isNum(n.charge) && isNum(n.fragments))) return false;
  if (v.holder !== null && readPublicationHolder(v.holder) === null) return false;
  return Array.isArray(v.warnings) && v.warnings.every(isStr);
}

export function isSetPublicationResult(v: unknown): v is SetPublicationResult {
  return isPublicationState(v) && typeof (v as unknown as Rec).changed === "boolean";
}

/** One row of `publications`: a PublicationState without `holder`, plus `name`. */
export function isPublicationRow(v: unknown): v is PublicationRow {
  if (!isRec(v) || "holder" in v || !isNullStr(v.name)) return false;
  return isPublicationState({ ...v, holder: null });
}

export function isPublicationsResult(v: unknown): v is PublicationsResult {
  if (!isRec(v)) return false;
  if (!isNum(v.total) || !isNum(v.complete) || !isNum(v.offset) || !isNum(v.limit)) return false;
  if (!Array.isArray(v.items) || !v.items.every(isPublicationRow)) return false;
  return Array.isArray(v.warnings) && v.warnings.every(isStr);
}
