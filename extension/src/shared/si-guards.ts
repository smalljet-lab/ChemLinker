/**
 * Shape checks for the supporting-information answers (`si_overview`,
 * `si_entry`, `set_si_entry`, `export_si`). Strict like the publication ones:
 * an answer that does not fit is refused as a whole.
 */

import {
  SI_FILE_KINDS,
  SI_LINE_KEYS,
  SI_PROCEDURE_SOURCES,
  type ExportSiResult,
  type SetSiEntryResult,
  type SiEntry,
  type SiEntryResult,
  type SiOverviewResult,
  type SpectrumChoice,
} from "./protocol";

type Rec = Record<string, unknown>;

const isRec = (v: unknown): v is Rec => typeof v === "object" && v !== null && !Array.isArray(v);
const isStr = (v: unknown): v is string => typeof v === "string";
const isNullStr = (v: unknown): v is string | null => v === null || typeof v === "string";
const isCount = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0;
const strings = (v: unknown): v is string[] => Array.isArray(v) && v.every(isStr);

export function isSpectrumChoice(v: unknown): v is SpectrumChoice {
  return (
    isRec(v) &&
    isStr(v.full_id) &&
    isStr(v.spectrum_key) &&
    isNullStr(v.nucleus) &&
    isNullStr(v.title) &&
    isNullStr(v.mnova_file) &&
    isStr(v.updated_at) &&
    typeof v.selected === "boolean" &&
    typeof v.default === "boolean"
  );
}

export function isSiEntry(v: unknown): v is SiEntry {
  if (!isRec(v)) return false;
  if (!isStr(v.core_stereo_id) || !v.core_stereo_id || !isStr(v.id) || !isStr(v.experiment_ref)) return false;
  if (!isNullStr(v.experiment_code) || !isNullStr(v.experiment_url) || !isNullStr(v.name)) return false;
  if (!isCount(v.position) || !isCount(v.depth) || !isStr(v.label) || !isStr(v.auto_label) || typeof v.label_custom !== "boolean") return false;
  if (!isNullStr(v.procedure) || !isNullStr(v.eln_procedure)) return false;
  if (v.procedure_source !== null && !(isStr(v.procedure_source) && (SI_PROCEDURE_SOURCES as readonly string[]).includes(v.procedure_source))) return false;
  if (!Array.isArray(v.spectra) || !v.spectra.every(isSpectrumChoice) || typeof v.spectra_custom !== "boolean") return false;
  if (!Array.isArray(v.lines) || !v.lines.every((l) => isRec(l) && isStr(l.key) && (SI_LINE_KEYS as readonly string[]).includes(l.key) && isStr(l.text))) return false;
  if (typeof v.scheme !== "boolean") return false;
  if (!Array.isArray(v.missing) || !v.missing.every((m) => isRec(m) && isStr(m.key) && isStr(m.label))) return false;
  return strings(v.warnings);
}

export function isSiOverviewResult(v: unknown): v is SiOverviewResult {
  return isRec(v) && Array.isArray(v.entries) && v.entries.every(isSiEntry) && isStr(v.folder) && strings(v.warnings);
}

export function isSiEntryResult(v: unknown): v is SiEntryResult {
  return isRec(v) && (v.entry === null || isSiEntry(v.entry)) && strings(v.warnings);
}

export function isSetSiEntryResult(v: unknown): v is SetSiEntryResult {
  return isRec(v) && (v.entry === null || isSiEntry(v.entry)) && typeof v.changed === "boolean";
}

export function isExportSiResult(v: unknown): v is ExportSiResult {
  if (!isRec(v) || !isStr(v.folder)) return false;
  if (!Array.isArray(v.files) || !v.files.every((f) => isRec(f) && isStr(f.kind) && (SI_FILE_KINDS as readonly string[]).includes(f.kind) && isStr(f.path))) return false;
  if (!isCount(v.entries) || !isCount(v.incomplete)) return false;
  const s = v.schemes;
  if (!isRec(s) || !isCount(s.written) || !isCount(s.kept) || !isCount(s.rendered)) return false;
  const o = v.office;
  if (!isRec(o) || typeof o.chemdraw !== "boolean" || typeof o.word !== "boolean") return false;
  return typeof v.opened === "boolean" && strings(v.warnings);
}
