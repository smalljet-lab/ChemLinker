/**
 * The "Publication" view of the compounds page, logic only: loading the
 * batches marked "for_publi" (`publications`), cell texts, sorting, filtering,
 * counts and the CSV / TSV export. Rendering is in publication-view.ts.
 *
 * Completeness is decided by the host (`status.groups`, `status.missing`);
 * nothing here recomputes it. All rows are loaded (every page, one request per
 * MAX_PUBLICATION_PAGE_SIZE rows) because sorting and filtering are client-side.
 */

import type { HostClient } from "../content/host-client";
import {
  MAX_PUBLICATION_PAGE_SIZE,
  type GroupStatus,
  type HostError,
  type MissingItem,
  type PublicationGroup,
  type PublicationRow,
} from "../shared/protocol";
import { appearanceLine, hrmsLine, meltingPointLine, rfLine, rotationLine } from "../shared/publication";
import { csvText, guardText, tsvText, yieldExperimentText } from "./state";

export const NO_PUBLICATION_TEXT =
  "No compound is marked for publication yet. Tick \"for_publi\" on a product's card in the ELN panel and it appears here.";
export const PUBLICATION_CSV_NAME = "publication.csv";

export type DataColumn = PublicationGroup;
export type PublicationColumn = "id" | "name" | "experiment" | "status" | DataColumn;
export const PUBLICATION_COLUMNS: readonly { key: PublicationColumn; title: string }[] = [
  { key: "id", title: "Compound ID" },
  { key: "name", title: "Name" },
  { key: "experiment", title: "Experiment" },
  { key: "status", title: "Status" },
  { key: "hrms", title: "HRMS" },
  { key: "rf", title: "Rf" },
  { key: "ir", title: "IR" },
  { key: "rotation", title: "[α]D" },
  { key: "appearance", title: "Appearance" },
  { key: "melting_point", title: "Mp" },
];

export interface CellInfo {
  status: GroupStatus;
  /** What is shown as the value: the summary, or the "n/a" text; "" when nothing is entered. */
  text: string;
  /** Labels of what is missing in this group (status "missing" only). */
  missing: string[];
}

function groupText(row: PublicationRow, group: PublicationGroup): string {
  const { data, neutral } = row;
  switch (group) {
    case "hrms":
      return hrmsLine(data, neutral);
    case "rf":
      return rfLine(data);
    case "ir":
      // The column is headed "IR": the peak list as typed.
      return data?.ir ?? "";
    case "rotation":
      return rotationLine(data);
    case "appearance":
      return appearanceLine(data);
    case "melting_point":
      return meltingPointLine(data);
  }
}

/** Within a column already headed by the group, its name is not repeated: "Optical rotation value" -> "value". */
const GROUP_PREFIX: Partial<Record<PublicationGroup, string>> = { hrms: "HRMS ", rf: "Rf ", rotation: "Optical rotation " };

export function shortMissingLabel(item: MissingItem): string {
  const prefix = GROUP_PREFIX[item.group];
  return prefix && item.label.startsWith(prefix) && item.label.length > prefix.length ? item.label.slice(prefix.length) : item.label;
}

export function cellInfo(row: PublicationRow, group: PublicationGroup): CellInfo {
  const status = row.status.groups[group];
  const missing = status === "missing" ? row.status.missing.filter((m) => m.group === group).map(shortMissingLabel) : [];
  let text = groupText(row, group);
  if (status === "not_required" && text === "") {
    if (group === "rotation") text = row.optical.label;
    else if (group === "melting_point") {
      const state = row.data?.appearance.state;
      text = state ? `n/a (${state})` : "n/a";
    }
  } else if (status === "not_required" && group === "rotation") {
    text = row.optical.label;
  }
  return { status, text, missing };
}

/** The compound's missing items, in the host's order. */
export function missingItems(row: PublicationRow): readonly MissingItem[] {
  return row.status.missing;
}

export function statusText(row: PublicationRow): string {
  return row.status.complete ? "Complete" : `Missing ${row.status.missing.length}`;
}

/** Digit runs compare as numbers: "EX2_01" < "EX10_01". */
export function naturalCompare(a: string, b: string): number {
  const pa = a.match(/\d+|\D+/g) ?? [];
  const pb = b.match(/\d+|\D+/g) ?? [];
  for (let i = 0; i < Math.min(pa.length, pb.length); i++) {
    const x = pa[i]!;
    const y = pb[i]!;
    if (x === y) continue;
    if (/^\d/.test(x) && /^\d/.test(y)) {
      const d = Number(x) - Number(y);
      if (d !== 0 && Number.isFinite(d)) return d;
      if (x.length !== y.length) return x.length - y.length;
    }
    const c = x.localeCompare(y, "en");
    if (c !== 0) return c;
  }
  return pa.length - pb.length;
}

const GROUP_RANK: Record<GroupStatus, number> = { missing: 0, not_required: 1, ok: 2 };

export type SortDirection = "asc" | "desc";
export interface PublicationSort {
  column: PublicationColumn;
  direction: SortDirection;
}
export const DEFAULT_SORT: PublicationSort = { column: "id", direction: "asc" };

/** Clicking a header: a new column sorts ascending, the same column reverses. */
export function nextSort(current: PublicationSort, column: PublicationColumn): PublicationSort {
  if (current.column === column) return { column, direction: current.direction === "asc" ? "desc" : "asc" };
  return { column, direction: "asc" };
}

/**
 * Ascending order: id, name, experiment: natural text. status: incomplete
 * first, the one with most missing items first, complete last. Data columns:
 * missing, then not required, then ok, then the text.
 */
function compareColumn(a: PublicationRow, b: PublicationRow, column: PublicationColumn): number {
  switch (column) {
    case "id":
      return naturalCompare(a.id, b.id);
    case "name":
      return naturalCompare(a.name ?? "", b.name ?? "");
    case "experiment":
      return naturalCompare(yieldExperimentText(a), yieldExperimentText(b));
    case "status": {
      const ma = a.status.complete ? Infinity : a.status.missing.length;
      const mb = b.status.complete ? Infinity : b.status.missing.length;
      if (ma === mb) return 0;
      return ma === Infinity ? 1 : mb === Infinity ? -1 : mb - ma;
    }
    default: {
      const ca = cellInfo(a, column);
      const cb = cellInfo(b, column);
      return GROUP_RANK[ca.status] - GROUP_RANK[cb.status] || naturalCompare(ca.text, cb.text);
    }
  }
}

/** A sorted copy (stable; ties keep ID order, also when reversed). */
export function sortRows(rows: readonly PublicationRow[], sort: PublicationSort): PublicationRow[] {
  const sign = sort.direction === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => sign * compareColumn(a, b, sort.column) || naturalCompare(a.id, b.id));
}

export interface PublicationFilter {
  text: string;
  onlyIncomplete: boolean;
}
export const NO_PUBLICATION_FILTER: PublicationFilter = { text: "", onlyIncomplete: false };

export function filterRows(rows: readonly PublicationRow[], filter: PublicationFilter): PublicationRow[] {
  const needle = filter.text.trim().toLowerCase();
  return rows.filter((r) => {
    if (filter.onlyIncomplete && r.status.complete) return false;
    if (needle === "") return true;
    return [r.id, r.name ?? "", yieldExperimentText(r), r.experiment_ref].some((t) => t.toLowerCase().includes(needle));
  });
}

/** "12 compounds for publication · 9 complete · 3 incomplete" (+ " · 4 shown" when a filter hides some). */
export function publicationCountLine(all: readonly PublicationRow[], shown: number): string {
  const complete = all.filter((r) => r.status.complete).length;
  const noun = all.length === 1 ? "compound" : "compounds";
  const base = `${all.length} ${noun} for publication · ${complete} complete · ${all.length - complete} incomplete`;
  return shown === all.length ? base : `${base} · ${shown} shown`;
}

export const PUBLICATION_EXPORT_HEADER = [
  "Compound ID",
  "Name",
  "Experiment",
  "Complete",
  "Missing",
  "HRMS",
  "Rf",
  "IR",
  "Optical rotation",
  "Appearance",
  "Melting point",
] as const;

export function publicationExportCells(row: PublicationRow): string[] {
  const t = (g: PublicationGroup): string => guardText(cellInfo(row, g).text);
  return [
    guardText(row.id + (row.retired ? " (retired)" : "")),
    guardText(row.name ?? ""),
    guardText(yieldExperimentText(row)),
    row.status.complete ? "yes" : "no",
    guardText(row.status.missing.map((m) => m.label).join("; ")),
    t("hrms"),
    t("rf"),
    t("ir"),
    t("rotation"),
    t("appearance"),
    t("melting_point"),
  ];
}

export function publicationTsv(rows: readonly PublicationRow[]): string {
  return tsvText([PUBLICATION_EXPORT_HEADER, ...rows.map(publicationExportCells)]);
}

/** Without the byte order mark. */
export function publicationCsv(rows: readonly PublicationRow[]): string {
  return csvText([PUBLICATION_EXPORT_HEADER, ...rows.map(publicationExportCells)]);
}

export interface PublicationListState {
  loading: boolean;
  /** null until the first answer. */
  rows: PublicationRow[] | null;
  warnings: string[];
  error: HostError | null;
}

export interface PublicationHooks {
  onChange(): void;
  announce?(message: string): void;
}

export class PublicationController {
  private s: PublicationListState = { loading: false, rows: null, warnings: [], error: null };
  private generation = 0;

  constructor(
    private readonly client: HostClient,
    private readonly hooks: PublicationHooks,
    private readonly pageSize: number = MAX_PUBLICATION_PAGE_SIZE,
  ) {}

  get state(): Readonly<PublicationListState> {
    return this.s;
  }

  private update(patch: Partial<PublicationListState>): void {
    this.s = { ...this.s, ...patch };
    this.hooks.onChange();
  }

  /** Loads every marked batch (all pages). A newer load drops the answers of an older one. */
  load(): void {
    void this.run();
  }

  private async run(): Promise<void> {
    const generation = ++this.generation;
    this.update({ loading: true, rows: null, warnings: [], error: null });
    const rows: PublicationRow[] = [];
    const warnings: string[] = [];
    for (;;) {
      const reply = await this.client.request("publications", { selected_only: true, offset: rows.length, limit: this.pageSize });
      if (generation !== this.generation) return;
      if (!reply.ok) {
        this.update({ loading: false, error: reply.error });
        this.hooks.announce?.(`The publication list could not be loaded: ${reply.error.message}`);
        return;
      }
      const known = new Set(rows.map((r) => r.id));
      const fresh = reply.result.items.filter((r) => !known.has(r.id));
      rows.push(...fresh);
      for (const w of reply.result.warnings) if (!warnings.includes(w)) warnings.push(w);
      if (fresh.length === 0 || rows.length >= reply.result.total) break;
    }
    this.update({ loading: false, rows, warnings });
    this.hooks.announce?.(publicationCountLine(rows, rows.length));
  }
}
