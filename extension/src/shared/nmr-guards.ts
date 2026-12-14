/**
 * Shape check for the raw NMR answers (`nmr_index`, `set_nmr_settings`: the
 * same NmrIndex). Strict like the SI ones: an answer that does not fit is
 * refused as a whole.
 */

import { NMR_SCAN_STATES, type NmrBatchRef, type NmrExperiment, type NmrIndexResult, type NmrRow, type NmrScan, type NmrScanFolder, type NmrSettings } from "./protocol";

type Rec = Record<string, unknown>;

const isRec = (v: unknown): v is Rec => typeof v === "object" && v !== null && !Array.isArray(v);
const isStr = (v: unknown): v is string => typeof v === "string";
const isNullStr = (v: unknown): v is string | null => v === null || typeof v === "string";
const isCount = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0;
const strings = (v: unknown): v is string[] => Array.isArray(v) && v.every(isStr);

function isSettings(v: unknown): v is NmrSettings {
  return isRec(v) && isNullStr(v.acronym) && isNullStr(v.suggested_acronym) && strings(v.folders);
}

function isScanFolder(v: unknown): v is NmrScanFolder {
  return (
    isRec(v) &&
    isStr(v.path) &&
    (v.reachable === null || typeof v.reachable === "boolean") &&
    isCount(v.datasets) &&
    (v.pending === null || isCount(v.pending)) &&
    isNullStr(v.checked_at) &&
    isNullStr(v.error)
  );
}

function isScan(v: unknown): v is NmrScan {
  return (
    isRec(v) &&
    isStr(v.state) &&
    (NMR_SCAN_STATES as readonly string[]).includes(v.state) &&
    typeof v.started_now === "boolean" &&
    isNullStr(v.started_at) &&
    isNullStr(v.finished_at) &&
    Array.isArray(v.folders) &&
    v.folders.every(isScanFolder) &&
    isNullStr(v.error)
  );
}

function isExperiment(v: unknown): v is NmrExperiment {
  return (
    isRec(v) &&
    isCount(v.expno) &&
    isNullStr(v.nucleus) &&
    (v.dimensions === 1 || v.dimensions === 2) &&
    isNullStr(v.pulse_program) &&
    isNullStr(v.experiment) &&
    isNullStr(v.solvent) &&
    isNullStr(v.acquired) &&
    isNullStr(v.title)
  );
}

function isBatchRef(v: unknown): v is NmrBatchRef {
  return isRec(v) && isStr(v.full_id) && isStr(v.core_stereo_id) && isNullStr(v.name);
}

function isRow(v: unknown): v is NmrRow {
  return (
    isRec(v) &&
    isStr(v.code) &&
    isStr(v.folder) &&
    isStr(v.dataset) &&
    isStr(v.path) &&
    isNullStr(v.acquired) &&
    isStr(v.title) &&
    Array.isArray(v.experiments) &&
    v.experiments.every(isExperiment) &&
    Array.isArray(v.batches) &&
    v.batches.every(isBatchRef)
  );
}

export function isNmrIndexResult(v: unknown): v is NmrIndexResult {
  return isRec(v) && isSettings(v.settings) && isScan(v.scan) && Array.isArray(v.rows) && v.rows.every(isRow) && strings(v.warnings);
}
