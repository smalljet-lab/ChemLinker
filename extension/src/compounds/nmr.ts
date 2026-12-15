/**
 * The "NMR" view of the compounds page, logic only: which Bruker dataset
 * belongs to which ELN experiment (`nmr_index`), the settings (`set_nmr_settings`)
 * and the polling while the host's scan runs. The scan, the code rule and the
 * order of the rows are the host's (protocol.py, "Raw NMR data (Bruker)");
 * nothing here re-reads or re-sorts them. Rendering: nmr-view.ts.
 */

import type { HostClient } from "../content/host-client";
import {
  MAX_NMR_FOLDERS,
  MAX_NMR_FOLDER_TEXT,
  NMR_ACRONYM_PATTERN,
  NMR_POLL_MS,
  type HostError,
  type NmrExperiment,
  type NmrIndexResult,
  type NmrRow,
  type NmrScan,
  type NmrSettings,
  type SetNmrSettingsParams,
} from "../shared/protocol";

export const NMR_FIRST_SCAN_TEXT = "Reading the NMR folders… (the first time takes long)";
export const NMR_NEEDS_SETTINGS_TEXT = "Save your ELN acronym and add the NMR folders to check above: the datasets are found from them.";
export const NMR_NO_MATCH_TEXT = "No dataset matches the search.";

/** "No dataset with a ABC-… code found yet." */
export function noRowsText(acronym: string | null): string {
  return `No dataset with a ${acronym ?? "…"}-… code found yet.`;
}

// ------------------------------------------------------------------ texts

/** "2026-12-14T09:05:33" (ISO local text from the host) -> "2026-12-14 09:05"; other text is returned as it is. */
export function formatLocalTime(iso: string | null): string {
  if (iso === null) return "";
  const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(iso);
  return m ? `${m[1]} ${m[2]}` : iso;
}

/** "1H", "13C", "2D cosygpqf": what one experiment is, from nucleus / dimensions / pulse program. */
export function experimentLabel(e: NmrExperiment): string {
  if (e.dimensions === 2) {
    const name = e.pulse_program?.trim() || e.experiment?.trim() || "";
    return name === "" ? "2D" : `2D ${name}`;
  }
  return e.nucleus?.trim() || e.pulse_program?.trim() || e.experiment?.trim() || "?";
}

/** "1: 1H · 2: 13C · 3: 2D cosygpqf". */
export function experimentsText(row: Pick<NmrRow, "experiments">): string {
  return row.experiments.map((e) => `${e.expno}: ${experimentLabel(e)}`).join(" · ");
}

/** The different solvents of a dataset's experiments, in order of appearance. */
export function solventsOf(row: Pick<NmrRow, "experiments">): string[] {
  const out: string[] = [];
  for (const e of row.experiments) {
    const s = e.solvent?.trim() ?? "";
    if (s !== "" && !out.includes(s)) out.push(s);
  }
  return out;
}

/** The last `count` segments of a path ("N:\\nmr\\400\\data" -> "400\\data"); the full path goes in a title attribute. */
export function folderLabel(path: string, count = 2): string {
  const parts = path.split(/[\\/]+/).filter((p) => p !== "");
  if (parts.length <= count) return parts.join("\\") || path;
  return `…\\${parts.slice(-count).join("\\")}`;
}

/** Case-insensitive search over code, dataset, title, folder, path and the batches' IDs and names. */
export function filterRows(rows: readonly NmrRow[], text: string): NmrRow[] {
  const terms = text.toLowerCase().split(/\s+/).filter((t) => t !== "");
  if (terms.length === 0) return [...rows];
  return rows.filter((row) => {
    const hay = [row.code, row.dataset, row.title, row.folder, row.path, ...row.batches.flatMap((b) => [b.full_id, b.core_stereo_id, b.name ?? ""])]
      .join("\n")
      .toLowerCase();
    return terms.every((t) => hay.includes(t));
  });
}

export interface NmrStatus {
  /** One line: what the scan does or did. */
  text: string;
  /** Unreachable folders and why the last scan stopped. */
  problems: string[];
  running: boolean;
}

/** The progress / state line from the scan. `hasFolders`: false when nothing is set (nothing is scanned). */
export function scanStatus(scan: NmrScan, hasFolders = true): NmrStatus {
  const problems: string[] = [];
  for (const f of scan.folders) {
    if (f.error) problems.push(`${f.path}: ${f.error}`);
    else if (f.reachable === false) problems.push(`${f.path}: not reachable`);
  }
  if (scan.error) problems.push(`The last scan stopped early: ${scan.error}`);
  if (scan.state === "running") {
    const parts = scan.folders
      .filter((f) => f.reachable !== false && !f.error)
      .map((f) => `${folderLabel(f.path)}: ${f.datasets} read${f.pending === null ? "" : `, ${f.pending} left`}`);
    return { text: `Reading the NMR folders… ${parts.join(" · ")}`.trim(), problems, running: true };
  }
  if (!hasFolders) return { text: "", problems, running: false };
  const checked = scan.finished_at ?? latest(scan.folders.map((f) => f.checked_at));
  return { text: checked === null ? "Not scanned yet." : `Last checked ${formatLocalTime(checked)}`, problems, running: false };
}

function latest(values: (string | null)[]): string | null {
  const present = values.filter((v): v is string => v !== null).sort();
  return present.length > 0 ? present[present.length - 1]! : null;
}

// ------------------------------------------------------------------ settings form

export function settingsComplete(settings: NmrSettings): boolean {
  return settings.acronym !== null && settings.acronym !== "" && settings.folders.length > 0;
}

/** A drive or UNC path (Windows), or a path from "/" (macOS, Linux); the registry program checks it again for its own system. */
const ABSOLUTE_PATH = /^(?:[A-Za-z]:[\\/]|\\\\|\/)/;

/** The acronym field -> the acronym to store: trimmed and upper-cased; blank is null (unset). */
export function parseAcronym(text: string): { ok: true; acronym: string | null } | { ok: false; error: string } {
  const trimmed = text.trim();
  if (trimmed === "") return { ok: true, acronym: null };
  if (!NMR_ACRONYM_PATTERN.test(trimmed)) return { ok: false, error: "The acronym is 1 to 10 letters or digits and starts with a letter (like ABC)." };
  return { ok: true, acronym: trimmed.toUpperCase() };
}

function sameFolder(a: string, b: string): boolean {
  const norm = (p: string) => p.replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase();
  return norm(a) === norm(b);
}

/**
 * "Add folder": the typed path (trimmed, surrounding quotes dropped, as Explorer's
 * "Copy as path" gives it) added to `current` -> the new folder list.
 */
export function parseNewFolder(text: string, current: readonly string[]): { ok: true; folders: string[] } | { ok: false; error: string } {
  const path = text.trim().replace(/^"(.*)"$/, "$1").trim();
  if (path === "") return { ok: false, error: "Type or paste the path of a folder first." };
  if (path.length > MAX_NMR_FOLDER_TEXT) return { ok: false, error: `A folder path is at most ${MAX_NMR_FOLDER_TEXT} characters.` };
  if (!ABSOLUTE_PATH.test(path)) return { ok: false, error: `"${path}" is not an absolute folder path (like N:\\data\\nmr or \\\\server\\share\\nmr, or /Volumes/nmr on a Mac).` };
  if (current.some((f) => sameFolder(f, path))) return { ok: false, error: "This folder is already in the list." };
  if (current.length >= MAX_NMR_FOLDERS) return { ok: false, error: `At most ${MAX_NMR_FOLDERS} folders.` };
  return { ok: true, folders: [...current, path] };
}

// ------------------------------------------------------------------ controller

export interface NmrState {
  /** null until the first answer. */
  result: NmrIndexResult | null;
  loading: boolean;
  error: HostError | null;
  saving: boolean;
  saveError: HostError | null;
}

export interface NmrHooks {
  onChange(): void;
  announce?(message: string): void;
}

/** Runs `fn` after `ms`; returns the cancel function. */
export type NmrSchedule = (fn: () => void, ms: number) => () => void;

/**
 * Asks the host for the index and, while its scan runs, again every
 * NMR_POLL_MS (without starting a scan). Never two index requests at once;
 * `dispose` stops the polling.
 */
export class NmrController {
  private s: NmrState = { result: null, loading: false, error: null, saving: false, saveError: null };
  private seq = 0;
  private applied = 0;
  private inFlight = false;
  private wantScan = false;
  private cancelPoll: (() => void) | null = null;
  private disposed = false;

  constructor(
    private readonly client: HostClient,
    private readonly hooks: NmrHooks,
    private readonly schedule: NmrSchedule,
  ) {}

  get state(): Readonly<NmrState> {
    return this.s;
  }

  private update(patch: Partial<NmrState>): void {
    this.s = { ...this.s, ...patch };
    this.hooks.onChange();
  }

  /** The page opened: read the index and start a scan (the host starts none when nothing is set or one runs). */
  start(): void {
    void this.pull(true);
  }

  /** Shows what the host has now, without a scan; ignored while a request is out. */
  refresh(): void {
    void this.pull(false);
  }

  dispose(): void {
    this.disposed = true;
    this.stopPoll();
  }

  private stopPoll(): void {
    this.cancelPoll?.();
    this.cancelPoll = null;
  }

  private schedulePoll(): void {
    this.stopPoll();
    if (this.disposed || this.s.result?.scan.state !== "running") return;
    this.cancelPoll = this.schedule(() => {
      this.cancelPoll = null;
      void this.pull(false);
    }, NMR_POLL_MS);
  }

  private async pull(scan: boolean): Promise<void> {
    if (this.disposed) return;
    if (this.inFlight) {
      if (scan) this.wantScan = true;
      return;
    }
    this.inFlight = true;
    this.stopPoll();
    const seq = ++this.seq;
    this.update({ loading: true });
    const before = this.s.result?.scan.state;
    const reply = await this.client.request("nmr_index", scan ? { scan: true } : {});
    this.inFlight = false;
    if (this.disposed) return;
    if (!reply.ok) {
      this.update({ loading: false, error: reply.error });
      this.hooks.announce?.(`The NMR datasets could not be loaded: ${reply.error.message}`);
    } else {
      // A settings save that finished meanwhile is newer than this answer.
      if (seq > this.applied) {
        this.applied = seq;
        this.update({ loading: false, error: null, result: reply.result });
        if (before === "running" && reply.result.scan.state === "idle") this.hooks.announce?.("The NMR scan finished.");
      } else {
        this.update({ loading: false });
      }
      this.schedulePoll();
    }
    if (this.wantScan) {
      this.wantScan = false;
      void this.pull(true);
    }
  }

  /** Stores the settings. A changed folder list starts a scan at once (a changed acronym needs none). */
  async save(params: SetNmrSettingsParams): Promise<boolean> {
    if (this.s.saving || this.disposed) return false;
    const folderBefore = JSON.stringify(this.s.result?.settings.folders ?? []);
    this.update({ saving: true, saveError: null });
    const reply = await this.client.request("set_nmr_settings", params);
    if (this.disposed) return false;
    if (!reply.ok) {
      this.update({ saving: false, saveError: reply.error });
      this.hooks.announce?.(`The NMR settings could not be saved: ${reply.error.message}`);
      return false;
    }
    this.applied = ++this.seq;
    this.update({ saving: false, saveError: null, error: null, result: reply.result });
    this.hooks.announce?.("NMR settings saved.");
    this.schedulePoll();
    if (JSON.stringify(reply.result.settings.folders) !== folderBefore && settingsComplete(reply.result.settings)) void this.pull(true);
    return true;
  }
}
