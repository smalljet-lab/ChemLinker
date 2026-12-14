/**
 * The "SI" view of the compounds page and the spectrum choice on the compound
 * page, logic only: loading the entries of the Supporting Information
 * (`si_overview`, `si_entry`), saving what the user corrects (`set_si_entry`)
 * and writing the documents (`export_si`). The order of the entries, the
 * labels, the missing items and the choice of spectra are the host's; nothing
 * here recomputes them. Rendering: si-view.ts.
 */

import type { HostClient } from "../content/host-client";
import type {
  ExportSiResult,
  HostError,
  SetSiEntryParams,
  SiEntry,
  SiFormat,
  SpectrumChoice,
  SpectrumRef,
} from "../shared/protocol";

export const NO_SI_TEXT =
  "No compound is in the SI yet. Tick \"for_publi\" on a product's card in the ELN panel and it appears here.";
export const SI_EXPORTING_TEXT = "Writing the SI… (ChemDraw and Word run in the background, this can take a minute)";
export const SI_KEPT_EXPLANATION = "kept = edited by you in ChemDraw, left as they are";

export const SI_FORMAT_BUTTONS: readonly { format: SiFormat; text: string }[] = [
  { format: "docx", text: "Export Word" },
  { format: "latex", text: "Export LaTeX" },
  { format: "both", text: "Export both" },
];

export interface SiHooks {
  onChange(): void;
  announce?(message: string): void;
}

// ------------------------------------------------------------------ texts

/** "1H · 13C" for the spectra used now (a repeated nucleus is written once per spectrum). */
export function nmrChips(entry: SiEntry): string[] {
  return entry.spectra.filter((s) => s.selected).map(spectrumChipText);
}

export function spectrumChipText(s: SpectrumChoice): string {
  const nucleus = s.nucleus?.trim() ?? "";
  if (nucleus !== "") return nucleus;
  return s.title?.trim() || s.spectrum_key;
}

export function selectedRefs(entry: SiEntry): SpectrumRef[] {
  return entry.spectra.filter((s) => s.selected).map((s) => ({ full_id: s.full_id, spectrum_key: s.spectrum_key }));
}

/** The full list of selected spectra after one box was changed (the host's order, newest first). */
export function refsWith(entry: SiEntry, target: SpectrumRef, on: boolean): SpectrumRef[] {
  const same = (s: SpectrumRef) => s.full_id === target.full_id && s.spectrum_key === target.spectrum_key;
  return entry.spectra
    .filter((s) => (same(s) ? on : s.selected))
    .map((s) => ({ full_id: s.full_id, spectrum_key: s.spectrum_key }));
}

export function siStatusText(entry: SiEntry): string {
  return entry.missing.length === 0 ? "Complete" : `Missing ${entry.missing.length}`;
}

/** "12 entries · 9 complete · 3 incomplete". */
export function siCountLine(entries: readonly SiEntry[]): string {
  const incomplete = entries.filter((e) => e.missing.length > 0).length;
  return `${entries.length} ${entries.length === 1 ? "entry" : "entries"} · ${entries.length - incomplete} complete · ${incomplete} incomplete`;
}

/** Labels used by more than one entry (the host warns; this finds them for the marks in the table). */
export function duplicateLabels(entries: readonly SiEntry[]): Set<string> {
  const seen = new Set<string>();
  const dup = new Set<string>();
  for (const e of entries) {
    const key = e.label.trim().toLowerCase();
    if (seen.has(key)) dup.add(key);
    seen.add(key);
  }
  return dup;
}

export function exportSummary(result: ExportSiResult): string {
  const { schemes } = result;
  return (
    `${result.entries} ${result.entries === 1 ? "entry" : "entries"}, ${result.incomplete} incomplete · ` +
    `schemes: ${schemes.written} written, ${schemes.kept} kept, ${schemes.rendered} rendered`
  );
}

// ------------------------------------------------------------------ the SI view

export interface SiExportState {
  running: SiFormat | null;
  result: ExportSiResult | null;
  error: HostError | null;
}

export interface SiListState {
  loading: boolean;
  /** null until the first answer. */
  entries: SiEntry[] | null;
  folder: string;
  warnings: string[];
  error: HostError | null;
  /** Errors of saving, by CORE_STEREO. */
  saveErrors: ReadonlyMap<string, HostError>;
  /** Entries being saved. */
  saving: ReadonlySet<string>;
  export: SiExportState;
}

export class SiController {
  private s: SiListState = {
    loading: false,
    entries: null,
    folder: "",
    warnings: [],
    error: null,
    saveErrors: new Map(),
    saving: new Set(),
    export: { running: null, result: null, error: null },
  };
  private generation = 0;

  constructor(
    private readonly client: HostClient,
    private readonly hooks: SiHooks,
  ) {}

  get state(): Readonly<SiListState> {
    return this.s;
  }

  private update(patch: Partial<SiListState>): void {
    this.s = { ...this.s, ...patch };
    this.hooks.onChange();
  }

  /** Loads the entries. `keep`: the rows stay shown meanwhile (a refresh). A newer load drops older answers. */
  load(keep = false): void {
    void this.run(keep);
  }

  private async run(keep: boolean): Promise<void> {
    const generation = ++this.generation;
    this.update(keep ? { loading: true, error: null } : { loading: true, entries: null, warnings: [], error: null });
    const reply = await this.client.request("si_overview", {});
    if (generation !== this.generation) return;
    if (!reply.ok) {
      this.update({ loading: false, error: reply.error });
      this.hooks.announce?.(`The SI could not be loaded: ${reply.error.message}`);
      return;
    }
    this.update({ loading: false, entries: reply.result.entries, folder: reply.result.folder, warnings: reply.result.warnings });
    this.hooks.announce?.(siCountLine(reply.result.entries));
  }

  /**
   * Stores label, procedure or spectra of one entry (null resets). Resolves to
   * true when the host accepted it. A label change reloads the list, because
   * the duplicate-label warnings of the other entries change with it.
   */
  async save(coreStereoId: string, change: Pick<SetSiEntryParams, "label" | "procedure" | "spectra">): Promise<boolean> {
    this.update({ saving: new Set(this.s.saving).add(coreStereoId), saveErrors: without(this.s.saveErrors, coreStereoId) });
    const reply = await this.client.request("set_si_entry", { core_stereo_id: coreStereoId, ...change });
    const saving = new Set(this.s.saving);
    saving.delete(coreStereoId);
    if (!reply.ok) {
      this.update({ saving, saveErrors: new Map(this.s.saveErrors).set(coreStereoId, reply.error) });
      this.hooks.announce?.(`The change could not be saved: ${reply.error.message}`);
      return false;
    }
    const entry = reply.result.entry;
    const entries = this.s.entries;
    if (entries !== null) {
      const next = entry === null ? entries.filter((e) => e.core_stereo_id !== coreStereoId) : entries.map((e) => (e.core_stereo_id === coreStereoId ? entry : e));
      this.update({ saving, entries: next });
    } else {
      this.update({ saving });
    }
    if (entry === null || change.label !== undefined) this.load(true);
    this.hooks.announce?.(reply.result.changed ? "Saved." : "Nothing changed.");
    return true;
  }

  async exportSi(format: SiFormat): Promise<void> {
    if (this.s.export.running !== null) return;
    this.update({ export: { running: format, result: null, error: null } });
    this.hooks.announce?.(SI_EXPORTING_TEXT);
    const reply = await this.client.request("export_si", { format, open: false });
    if (!reply.ok) {
      this.update({ export: { running: null, result: null, error: reply.error } });
      this.hooks.announce?.(`The SI could not be written: ${reply.error.message}`);
      return;
    }
    this.update({ export: { running: null, result: reply.result, error: null } });
    this.hooks.announce?.(`The SI was written to ${reply.result.folder}.`);
  }
}

function without<K, V>(map: ReadonlyMap<K, V>, key: K): Map<K, V> {
  const next = new Map(map);
  next.delete(key);
  return next;
}

// ------------------------------------------------------------------ the spectrum choice on the compound page

export interface SiVariantState {
  loading: boolean;
  /** null: not in the SI (or not loaded). */
  entry: SiEntry | null;
  saving: boolean;
  error: HostError | null;
}

/** `si_entry` of the variants whose spectra are shown, and the changes of their spectrum choice. */
export class SiVariantController {
  private entries = new Map<string, SiVariantState>();
  private seq = new Map<string, number>();
  private counter = 0;

  constructor(
    private readonly client: HostClient,
    private readonly hooks: SiHooks,
  ) {}

  get(coreStereoId: string): SiVariantState | undefined {
    return this.entries.get(coreStereoId);
  }

  load(ids: readonly string[]): void {
    for (const id of ids) {
      const seq = ++this.counter;
      this.seq.set(id, seq);
      this.set(id, { loading: true, entry: this.entries.get(id)?.entry ?? null, saving: false, error: null }, false);
      void this.request(id, seq);
    }
    if (ids.length > 0) this.hooks.onChange();
  }

  private set(id: string, state: SiVariantState, notify = true): void {
    const next = new Map(this.entries);
    next.set(id, state);
    this.entries = next;
    if (notify) this.hooks.onChange();
  }

  private async request(id: string, seq: number): Promise<void> {
    const reply = await this.client.request("si_entry", { core_stereo_id: id });
    if (this.seq.get(id) !== seq) return;
    if (reply.ok && (reply.result.entry === null || reply.result.entry.core_stereo_id === id)) {
      this.set(id, { loading: false, entry: reply.result.entry, saving: false, error: null });
    } else {
      // The choice is an extra: a failure leaves the spectra as they are and says so.
      const error: HostError = reply.ok ? { code: "host_bad_response", message: `The answer was about another compound than ${id}.` } : reply.error;
      this.set(id, { loading: false, entry: null, saving: false, error });
    }
  }

  /** `spectra` null: back to the default choice. */
  async setSpectra(id: string, spectra: SpectrumRef[] | null): Promise<void> {
    const seq = ++this.counter;
    this.seq.set(id, seq);
    const before = this.entries.get(id);
    this.set(id, { loading: false, entry: before?.entry ?? null, saving: true, error: null });
    const reply = await this.client.request("set_si_entry", { core_stereo_id: id, spectra });
    if (this.seq.get(id) !== seq) return;
    if (reply.ok) {
      this.set(id, { loading: false, entry: reply.result.entry, saving: false, error: null });
      this.hooks.announce?.("The choice of spectra was saved.");
    } else {
      this.set(id, { loading: false, entry: before?.entry ?? null, saving: false, error: reply.error });
      this.hooks.announce?.(`The choice of spectra could not be saved: ${reply.error.message}`);
    }
  }

  retain(ids: ReadonlySet<string>): void {
    for (const id of [...this.entries.keys()]) {
      if (ids.has(id)) continue;
      this.entries.delete(id);
      this.seq.delete(id);
    }
    this.entries = new Map(this.entries);
  }
}
