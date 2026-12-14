/**
 * The "Publication" view of the compounds page: a sortable table of the
 * batches marked "for_publi", green where the data is entered, red where it
 * is missing, grey where it is not required. Logic: publication.ts. Text from
 * the host only ever goes in as text nodes; experiment links only through
 * `experimentAnchor`.
 */

import { experimentAnchor, renderErrorBox } from "../content/ui/common";
import type { Child, El } from "../content/ui/dom";
import type { PublicationRow } from "../shared/protocol";
import {
  cellInfo,
  DEFAULT_SORT,
  filterRows,
  nextSort,
  NO_PUBLICATION_FILTER,
  NO_PUBLICATION_TEXT,
  PUBLICATION_COLUMNS,
  PUBLICATION_CSV_NAME,
  publicationCountLine,
  publicationCsv,
  publicationTsv,
  sortRows,
  statusText,
  type DataColumn,
  type PublicationController,
  type PublicationFilter,
  type PublicationSort,
} from "./publication";
import { BOM, yieldExperimentText } from "./state";

export interface PublicationViewDeps {
  el: El;
  controller: PublicationController;
  copyText(text: string): Promise<void>;
  downloadText(fileName: string, text: string, mimeType: string): void;
  announce(message: string): void;
  /** A compound ID was clicked: show it in the compound list. */
  showCompound(id: string): void;
}

export interface PublicationView {
  section: HTMLElement;
  render(): void;
}

const MARK = { ok: "✓", missing: "✗", not_required: "–" } as const;

export function buildPublicationView(deps: PublicationViewDeps): PublicationView {
  const { el, controller } = deps;
  let sort: PublicationSort = DEFAULT_SORT;
  let filter: PublicationFilter = NO_PUBLICATION_FILTER;

  const filterInput = el("input", {
    key: "publication-filter",
    attrs: { id: "publication-filter", type: "text", autocomplete: "off", placeholder: "ID, name or experiment" },
  });
  const onlyIncomplete = el("input", { key: "publication-only", attrs: { id: "publication-only", type: "checkbox" } });
  const copyTable = el("button", { class: "btn", key: "publication-copy", attrs: { type: "button" }, text: "Copy table" });
  const downloadCsv = el("button", { class: "btn", key: "publication-csv", attrs: { type: "button" }, text: "Download CSV" });
  const feedback = el("span", { class: "small export-feedback", attrs: { "aria-live": "polite" } });
  const count = el("p", { class: "result-line publication-count" });
  const messages = el("div", { class: "messages publication-messages" });
  const body = el("tbody");
  const headers = new Map<string, HTMLTableCellElement>();
  const headRow = el("tr");
  for (const col of PUBLICATION_COLUMNS) {
    const button = el("button", {
      class: "sort-btn",
      key: `publication-sort-${col.key}`,
      attrs: { type: "button", title: `Sort by ${col.title}` },
    });
    button.addEventListener("click", () => {
      sort = nextSort(sort, col.key);
      render();
      deps.announce(`Sorted by ${col.title}, ${sort.direction === "asc" ? "ascending" : "descending"}.`);
    });
    const th = el("th", { attrs: { scope: "col" } }, button);
    headers.set(col.key, th);
    headRow.append(th);
  }
  const table = el(
    "table",
    { class: "publication-table", attrs: { "aria-labelledby": "publication-heading" } },
    el("thead", null, headRow),
    body,
  );
  const section = el(
    "section",
    { class: "results publication-view", attrs: { id: "view-publication", "aria-labelledby": "publication-heading" } },
    el("h2", { attrs: { id: "publication-heading" }, text: "Publication" }),
    el("p", {
      class: "small",
      text:
        "Compounds marked \"for_publi\" in the ELN panel, with the data for the experimental section. " +
        "✓ green: entered. ✗ red: missing. – grey: not required.",
    }),
    el(
      "div",
      { class: "yields-controls" },
      el(
        "div",
        { class: "yields-filter" },
        el("label", { class: "field", attrs: { for: "publication-filter" }, text: "Filter" }),
        filterInput,
      ),
      el("label", { class: "check", attrs: { for: "publication-only" } }, onlyIncomplete, el("span", { text: "Only incomplete" })),
    ),
    el("div", { class: "row" }, copyTable, downloadCsv, feedback),
    count,
    messages,
    el("div", { class: "table-wrap" }, table),
  );
  section.hidden = true;

  /** The rows as shown now: filtered, then sorted. */
  function shownRows(): PublicationRow[] {
    return sortRows(filterRows(controller.state.rows ?? [], filter), sort);
  }

  function readFilter(): void {
    filter = { text: filterInput.value, onlyIncomplete: onlyIncomplete.checked };
    render();
  }
  filterInput.addEventListener("input", readFilter);
  onlyIncomplete.addEventListener("change", readFilter);

  function dataCell(row: PublicationRow, group: DataColumn): HTMLElement {
    const info = cellInfo(row, group);
    const cls = `pub-cell pub-${info.status === "not_required" ? "na" : info.status}`;
    const mark = el("span", { class: "pub-mark", attrs: { "aria-hidden": "true" }, text: `${MARK[info.status]} ` });
    if (info.status === "missing") {
      return el(
        "td",
        { class: cls },
        mark,
        el("span", { class: "pub-text", text: `Missing: ${info.missing.join(", ")}` }),
        info.text !== "" ? el("div", { class: "pub-partial", text: info.text }) : null,
      );
    }
    return el("td", { class: cls }, mark, el("span", { class: "pub-text", text: info.text }));
  }

  function statusCell(row: PublicationRow): HTMLElement {
    if (row.status.complete) {
      return el("td", { class: "pub-cell pub-ok pub-status" }, el("span", { class: "pub-mark", attrs: { "aria-hidden": "true" }, text: "✓ " }), el("span", { class: "pub-text", text: statusText(row) }));
    }
    // The data cells say what is missing; the full list is the tooltip (and in the export).
    return el(
      "td",
      { class: "pub-cell pub-missing pub-status", attrs: { title: row.status.missing.map((m) => m.label).join(", ") } },
      el("span", { class: "pub-mark", attrs: { "aria-hidden": "true" }, text: "✗ " }),
      el("span", { class: "pub-text", text: statusText(row) }),
    );
  }

  function rowElement(row: PublicationRow): HTMLElement {
    const idButton = el("button", {
      class: "link-btn mono",
      key: `publication-id:${row.id}`,
      attrs: { type: "button", title: `Show ${row.id} in the compound list` },
      text: row.id,
    });
    idButton.addEventListener("click", () => deps.showCompound(row.id));
    return el(
      "tr",
      { class: row.retired ? "publication-row retired-batch" : "publication-row", attrs: { "data-id": row.id } },
      el("td", { class: "id" }, idButton, row.retired ? el("span", { class: "retired", text: " (retired)" }) : null),
      el("td", { class: "name", text: row.name ?? "" }),
      el("td", { class: "exp" }, experimentAnchor(el, yieldExperimentText(row), row.experiment_url)),
      statusCell(row),
      dataCell(row, "hrms"),
      dataCell(row, "rf"),
      dataCell(row, "ir"),
      dataCell(row, "rotation"),
      dataCell(row, "appearance"),
      dataCell(row, "melting_point"),
    );
  }

  let exporting = false;
  async function exportRows(kind: "copy" | "csv"): Promise<void> {
    if (exporting) return;
    exporting = true;
    const rows = shownRows();
    const n = `${rows.length} ${rows.length === 1 ? "row" : "rows"}`;
    try {
      if (kind === "copy") {
        await deps.copyText(publicationTsv(rows));
        feedback.textContent = `${n} copied. Paste them into a spreadsheet.`;
      } else {
        deps.downloadText(PUBLICATION_CSV_NAME, BOM + publicationCsv(rows), "text/csv;charset=utf-8");
        feedback.textContent = `${n} saved as ${PUBLICATION_CSV_NAME}.`;
      }
    } catch (error) {
      feedback.textContent = kind === "copy" ? "Copying failed. Use Download CSV instead." : `The file could not be saved: ${String(error)}`;
    }
    exporting = false;
    deps.announce(feedback.textContent ?? "");
  }
  copyTable.addEventListener("click", () => void exportRows("copy"));
  downloadCsv.addEventListener("click", () => void exportRows("csv"));

  let shownState: unknown = null;
  let shownSort: PublicationSort | null = null;
  let shownFilter: PublicationFilter | null = null;

  function render(): void {
    const s = controller.state;
    copyTable.disabled = s.loading || s.rows === null || s.rows.length === 0;
    downloadCsv.disabled = copyTable.disabled;
    if (s === shownState && sort === shownSort && filter === shownFilter) return;
    shownState = s;
    shownSort = sort;
    shownFilter = filter;

    for (const col of PUBLICATION_COLUMNS) {
      const th = headers.get(col.key)!;
      const active = sort.column === col.key;
      if (active) th.setAttribute("aria-sort", sort.direction === "asc" ? "ascending" : "descending");
      else th.removeAttribute("aria-sort");
      const button = th.querySelector("button")!;
      button.textContent = col.title + (active ? (sort.direction === "asc" ? " ▲" : " ▼") : "");
    }
    table.setAttribute("aria-busy", String(s.loading));

    const all = s.rows ?? [];
    const shown = shownRows();
    count.textContent = s.loading ? "Loading compounds…" : s.rows === null ? "" : publicationCountLine(all, shown.length);

    const msg: Child[] = [];
    if (s.error) {
      msg.push(renderErrorBox(el, s.error, "publications"));
      const retry = el("button", { class: "btn", key: "publication-retry", attrs: { type: "button" }, text: "Retry" });
      retry.addEventListener("click", () => controller.load());
      msg.push(el("div", { class: "row" }, retry));
    }
    if (s.warnings.length > 0) {
      msg.push(
        el(
          "div",
          { class: "banner warn", attrs: { role: "note" } },
          el("strong", { text: "Registry warnings" }),
          el("ul", null, ...s.warnings.map((w) => el("li", { text: w }))),
        ),
      );
    }
    if (!s.loading && s.rows !== null) {
      if (all.length === 0) msg.push(el("p", { class: "empty-note", text: NO_PUBLICATION_TEXT }));
      else if (shown.length === 0) msg.push(el("p", { class: "empty-note", text: "No compound matches this filter." }));
    }
    messages.replaceChildren(...msg.filter((c): c is HTMLElement => c instanceof HTMLElement));

    body.replaceChildren(...shown.map(rowElement));
    table.hidden = shown.length === 0;
  }

  return { section, render };
}
