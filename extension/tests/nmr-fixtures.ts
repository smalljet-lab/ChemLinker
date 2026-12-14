/** Invented raw NMR answers (invented codes and paths) for the NMR tests. */
import type { NmrExperiment, NmrIndexResult, NmrRow, NmrScan, NmrScanFolder, NmrSettings } from "../src/shared/protocol";

export function nmrExperiment(over: Partial<NmrExperiment> = {}): NmrExperiment {
  return { expno: 1, nucleus: "1H", dimensions: 1, pulse_program: "zg30", experiment: "PROTON", solvent: "CDCl3", acquired: "2026-12-10T09:05:33", title: "Nummer ABC-017-FC2-A1-8", ...over };
}

export function nmrRow(over: Partial<NmrRow> = {}): NmrRow {
  return {
    code: "ABC-017",
    folder: "N:\\nmr\\spectrometer\\data",
    dataset: "chem.048",
    path: "N:\\nmr\\spectrometer\\data\\chem.048",
    acquired: "2026-12-10T09:05:33",
    title: "Nummer ABC-017-FC2-A1-8",
    experiments: [
      nmrExperiment(),
      nmrExperiment({ expno: 2, nucleus: "13C", pulse_program: "zgpg30", experiment: "C13CPD" }),
      nmrExperiment({ expno: 3, nucleus: "1H", dimensions: 2, pulse_program: "cosygpqf", experiment: "COSY", solvent: "DMSO" }),
    ],
    batches: [{ full_id: "EX0001_01_001", core_stereo_id: "EX0001_01", name: "ethanol" }],
    ...over,
  };
}

export function nmrScanFolder(over: Partial<NmrScanFolder> = {}): NmrScanFolder {
  return { path: "N:\\nmr\\spectrometer\\data", reachable: true, datasets: 10, pending: null, checked_at: "2026-12-14T08:00:00", error: null, ...over };
}

export function nmrScan(over: Partial<NmrScan> = {}): NmrScan {
  return { state: "idle", started_now: false, started_at: null, finished_at: "2026-12-14T08:00:00", folders: [nmrScanFolder()], error: null, ...over };
}

export function nmrSettings(over: Partial<NmrSettings> = {}): NmrSettings {
  return { acronym: "ABC", suggested_acronym: "ABC", folders: ["N:\\nmr\\spectrometer\\data"], ...over };
}

export function nmrIndex(over: Partial<NmrIndexResult> = {}): NmrIndexResult {
  return {
    settings: nmrSettings(),
    scan: nmrScan(),
    rows: [
      nmrRow(),
      nmrRow({ code: "ABC-018", dataset: "chem.049", path: "N:\\nmr\\spectrometer\\data\\chem.049", title: "Nummer ABC-018-X", experiments: [nmrExperiment({ solvent: null })], batches: [] }),
    ],
    warnings: [],
    ...over,
  };
}
