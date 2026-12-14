/** Invented supporting-information answers (textbook molecules, invented codes) for the SI tests. */
import { SITE_ORIGIN, type ExportSiResult, type SiEntry, type SpectrumChoice } from "../src/shared/protocol";

export function spectrumChoice(over: Partial<SpectrumChoice> = {}): SpectrumChoice {
  return {
    full_id: "EX0001_01_001",
    spectrum_key: "h1",
    nucleus: "1H",
    title: "1H NMR",
    mnova_file: "C:\\NMR\\EX0001_01_001.mnova",
    updated_at: "2026-11-02T09:00:00+00:00",
    selected: true,
    default: true,
    ...over,
  };
}

export function siEntry(over: Partial<SiEntry> = {}): SiEntry {
  return {
    core_stereo_id: "EX0001_01",
    id: "EX0001_01_001",
    experiment_ref: "4180",
    experiment_code: "ABC-001",
    experiment_url: `${SITE_ORIGIN}/experiment/edit?id=4180`,
    name: "ethanol",
    position: 1,
    depth: 1,
    label: "S1",
    auto_label: "S1",
    label_custom: false,
    procedure: "Ethanol was prepared by hydration of ethene.",
    procedure_source: "eln",
    eln_procedure: "Ethanol was prepared by hydration of ethene.",
    spectra: [
      spectrumChoice(),
      spectrumChoice({ spectrum_key: "c13", nucleus: "13C", title: "13C NMR" }),
      spectrumChoice({ spectrum_key: "h1b", nucleus: "1H", title: "1H NMR repeat", selected: false, default: false }),
    ],
    spectra_custom: false,
    lines: [
      { key: "yield", text: "Yield: 85%" },
      { key: "nmr", text: "1H NMR (400 MHz, CDCl3) d 3.7 (q, 2H), 1.2 (t, 3H)." },
    ],
    scheme: true,
    missing: [],
    warnings: [],
    ...over,
  };
}

export function exportResult(over: Partial<ExportSiResult> = {}): ExportSiResult {
  return {
    folder: "C:\\Registry\\SI",
    files: [
      { kind: "docx", path: "C:\\Registry\\SI\\SI.docx" },
      { kind: "scheme", path: "C:\\Registry\\SI\\schemes\\S1.cdxml" },
    ],
    entries: 2,
    incomplete: 1,
    schemes: { written: 1, kept: 1, rendered: 2 },
    office: { chemdraw: true, word: true },
    opened: false,
    warnings: [],
    ...over,
  };
}
