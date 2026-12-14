/**
 * The "NMR" view of the compounds page: which Bruker dataset belongs to which
 * ELN experiment, the settings (acronym, folders) and the progress of the
 * host's scan. Logic: nmr.ts. Text from the host only ever goes in as text nodes.
 */

import { renderErrorBox } from "../content/ui/common";
import type { Child, El } from "../content/ui/dom";
import { MAX_NMR_FOLDER_TEXT, type NmrRow } from "../shared/protocol";
import {
  experimentsText,
  filterRows,
  folderLabel,
  formatLocalTime,
  NMR_FIRST_SCAN_TEXT,
  NMR_NEEDS_SETTINGS_TEXT,
  NMR_NO_MATCH_TEXT,
  noRowsText,
  parseSettingsForm,
  scanStatus,
  settingsComplete,
  solventsOf,
  type NmrController,
} from "./nmr";

export interface NmrViewDeps {
  el: El;
  controller: NmrController;
  copyText(text: string): Promise<void>;
  announce(message: string): void;
  /** A compound ID was clicked: show it in the compound list. */
  showCompound(id: string): void;
}

export interface NmrView {
  section: HTMLElement;
  render(): void;
}

const COLUMNS = ["ELN experiment", "Dataset", "Spectra", "Folder", "Solvent", "Measured", "Title", "Compounds", ""] as const;

export function buildNmrView(deps: NmrViewDeps): NmrView {
  const { el, controller } = deps;

  // ------------------------------------------------------------------ settings (built once: typing survives the renders)
  const acronymInput = el("input", {
    key: "nmr-acronym",
    attrs: { id: "nmr-acronym", type: "text", maxlength: "10", autocomplete: "off", spellcheck: "false", "aria-describedby": "nmr-acronym-hint nmr-acronym-error" },
  });
  const acronymHint = el("p", { class: "small nmr-hint", attrs: { id: "nmr-acronym-hint" } });
  const acronymError = el("p", { class: "small problem", attrs: { id: "nmr-acronym-error" } });
  const foldersInput = el("textarea", {
    key: "nmr-folders",
    attrs: {
      id: "nmr-folders",
      rows: "4",
      spellcheck: "false",
      wrap: "off",
      "aria-describedby": "nmr-folders-hint nmr-folders-error",
      placeholder: "N:\\nmr\\spectrometer\\data",
    },
  });
  const foldersError = el("p", { class: "small problem", attrs: { id: "nmr-folders-error" } });
  const saveButton = el("button", { class: "btn", key: "nmr-save", attrs: { type: "button" }, text: "Save" });
  const saveStatus = el("span", { class: "small busy" });
  const saveMessage = el("div", { class: "messages" });
  const settingsSummary = el("summary", { text: "Settings" });
  const settings = el(
    "details",
    { class: "nmr-settings" },
    settingsSummary,
    el(
      "div",
      { class: "nmr-settings-form" },
      el("label", { class: "field", attrs: { for: "nmr-acronym" }, text: "Your ELN acronym" }),
      acronymInput,
      acronymHint,
      acronymError,
      el("label", { class: "field", attrs: { for: "nmr-folders" }, text: "NMR folders (one absolute path per line)" }),
      foldersInput,
      el("p", {
        class: "small nmr-hint",
        attrs: { id: "nmr-folders-hint" },
        text: `The folders that hold the Bruker datasets, for example the spectrometer's data folder and your own. Each at most ${MAX_NMR_FOLDER_TEXT} characters. Only titles and acquisition parameters are read, never the spectra data.`,
      }),
      foldersError,
      el("div", { class: "row" }, saveButton, saveStatus),
      saveMessage,
    ),
  );

  let acronymSuggested = false;
  let settingsKey: string | null = null;

  function fillSettings(): void {
    const result = controller.state.result;
    if (!result) return;
    const s = result.settings;
    const key = JSON.stringify(s);
    if (key === settingsKey) return;
    const first = settingsKey === null;
    settingsKey = key;
    acronymSuggested = s.acronym === null && s.suggested_acronym !== null;
    acronymInput.value = s.acronym ?? s.suggested_acronym ?? "";
    foldersInput.value = s.folders.join("\n");
    acronymHint.textContent = acronymSuggested ? `Suggested from your experiment codes (${s.suggested_acronym}); not saved until you press Save.` : "";
    if (first || settingsComplete(s)) settings.open = !settingsComplete(s);
  }

  function save(): void {
    acronymError.textContent = "";
    foldersError.textContent = "";
    acronymInput.removeAttribute("aria-invalid");
    foldersInput.removeAttribute("aria-invalid");
    const parsed = parseSettingsForm(acronymInput.value, foldersInput.value);
    if (!parsed.ok) {
      if (parsed.errors.acronym) {
        acronymError.textContent = parsed.errors.acronym;
        acronymError.setAttribute("role", "alert");
        acronymInput.setAttribute("aria-invalid", "true");
      }
      if (parsed.errors.folders) {
        foldersError.textContent = parsed.errors.folders;
        foldersError.setAttribute("role", "alert");
        foldersInput.setAttribute("aria-invalid", "true");
      }
      deps.announce(parsed.errors.acronym ?? parsed.errors.folders ?? "");
      return;
    }
    void controller.save(parsed.params);
  }
  saveButton.addEventListener("click", save);
  acronymInput.addEventListener("input", () => {
    acronymHint.textContent = "";
  });

  // ------------------------------------------------------------------ list
  const filterInput = el("input", {
    key: "nmr-filter",
    attrs: { id: "nmr-filter", type: "search", autocomplete: "off", spellcheck: "false", placeholder: "Code, dataset, title, folder or compound" },
  });
  const filterRow = el("div", { class: "row nmr-filter-row" }, el("label", { class: "field", attrs: { for: "nmr-filter" }, text: "Search" }), filterInput);
  const statusText = el("p", { class: "small busy nmr-status" });
  const problems = el("div", { class: "messages nmr-problems" });
  const warningsBox = el("div", { class: "messages nmr-warnings" });
  const count = el("p", { class: "result-line nmr-count" });
  const messages = el("div", { class: "messages nmr-messages" });
  const body = el("tbody");
  const table = el(
    "table",
    { class: "nmr-table", attrs: { "aria-labelledby": "nmr-heading" } },
    el("thead", null, el("tr", null, ...COLUMNS.map((c) => el("th", { attrs: { scope: "col" }, text: c })))),
    body,
  );

  const section = el(
    "section",
    { class: "results nmr-view", attrs: { id: "view-nmr", "aria-labelledby": "nmr-heading" } },
    el("h2", { attrs: { id: "nmr-heading" }, text: "Raw NMR data" }),
    el("p", {
      class: "small",
      text:
        "The datasets measured on the Bruker spectrometers, matched to your ELN experiments by the text typed on the spectrometer (for example \"Nummer ABC-017-FC2-A1-8\" belongs to ABC-017). " +
        "The folders are read again each time this library opens; only new datasets are read.",
    }),
    settings,
    statusText,
    problems,
    warningsBox,
    filterRow,
    count,
    messages,
    el("div", { class: "table-wrap" }, table),
  );
  section.hidden = true;
  filterInput.addEventListener("input", () => {
    renderTable();
    renderEmpty();
  });

  // ------------------------------------------------------------------ rows
  function rowNode(row: NmrRow): HTMLElement {
    const solvents = solventsOf(row);
    const copy = el("button", {
      class: "btn small-btn",
      key: `nmr-copy:${row.path}`,
      attrs: { type: "button", "aria-label": `Copy the path of ${row.dataset}`, title: row.path },
      text: "Copy path",
    });
    const feedback = el("span", { class: "small copy-feedback", attrs: { "aria-live": "polite" } });
    copy.addEventListener("click", () => {
      deps.copyText(row.path).then(
        () => {
          feedback.textContent = "Copied.";
          deps.announce(`Path of ${row.dataset} copied.`);
        },
        () => {
          feedback.textContent = "Copying failed: select the text and press Ctrl+C.";
        },
      );
    });
    const compounds: Child[] = row.batches.map((b) => {
      const link = el("button", {
        class: "link-btn mono",
        key: `nmr-compound:${row.path}:${b.full_id}`,
        attrs: { type: "button", title: `Show ${b.core_stereo_id} in the compound list` },
        text: b.full_id,
      });
      link.addEventListener("click", () => deps.showCompound(b.core_stereo_id));
      return el("div", { class: "nmr-compound" }, link, b.name ? el("span", { class: "small nmr-name", text: ` ${b.name}` }) : null);
    });
    return el(
      "tr",
      { class: "nmr-row", attrs: { "data-path": row.path } },
      el("td", { class: "nmr-code mono", text: row.code }),
      el("td", { class: "nmr-dataset mono", text: row.dataset }),
      el("td", { class: "nmr-spectra", text: experimentsText(row) }),
      el("td", { class: "nmr-folder", attrs: { title: row.path } }, el("span", { class: "mono", text: folderLabel(row.folder) })),
      el("td", { class: "nmr-solvent", text: solvents.join(", ") }),
      el("td", { class: "nmr-acquired", text: formatLocalTime(row.acquired) }),
      el("td", { class: "nmr-title", attrs: { title: row.title }, text: row.title }),
      el("td", { class: "nmr-compounds" }, ...(compounds.length > 0 ? compounds : [el("span", { class: "si-none", text: "none" })])),
      el("td", { class: "nmr-actions" }, copy, feedback),
    );
  }

  let shownRows: readonly NmrRow[] | null = null;
  let shownFilter: string | null = null;
  let shownSignature = "";
  let shownCount = 0;

  /** Rebuilt only when the rows or the filter changed (a poll that brings nothing new keeps the DOM and the focus). */
  function renderTable(): void {
    const rows = controller.state.result?.rows ?? [];
    const filter = filterInput.value.trim();
    let signature = shownSignature;
    if (shownRows !== null && filter === shownFilter) {
      if (rows === shownRows) return;
      signature = JSON.stringify(rows);
      if (signature === shownSignature) {
        shownRows = rows;
        return;
      }
    } else {
      signature = JSON.stringify(rows);
    }
    shownRows = rows;
    shownFilter = filter;
    shownSignature = signature;
    const shown = filterRows(rows, filter);
    shownCount = shown.length;
    body.replaceChildren(...shown.map(rowNode));
    table.hidden = shown.length === 0;
    count.textContent = rows.length === 0 ? "" : filter === "" ? `${rows.length} ${rows.length === 1 ? "dataset" : "datasets"}` : `${shown.length} of ${rows.length} datasets`;
  }

  function renderEmpty(): void {
    const s = controller.state;
    const result = s.result;
    const msg: Child[] = [];
    if (s.error) {
      msg.push(renderErrorBox(el, s.error, "nmr_index"));
      const retry = el("button", { class: "btn", key: "nmr-retry", attrs: { type: "button" }, text: "Retry" });
      retry.addEventListener("click", () => controller.refresh());
      msg.push(el("div", { class: "row" }, retry));
    }
    if (result === null) {
      if (s.loading) msg.push(el("p", { class: "empty-note", text: "Loading the NMR datasets…" }));
    } else if (!settingsComplete(result.settings)) {
      msg.push(el("p", { class: "empty-note", text: NMR_NEEDS_SETTINGS_TEXT }));
    } else if (result.rows.length === 0) {
      const first = result.scan.state === "running" && result.scan.finished_at === null;
      msg.push(el("p", { class: "empty-note", text: first ? NMR_FIRST_SCAN_TEXT : noRowsText(result.settings.acronym) }));
    } else if (shownCount === 0) {
      msg.push(el("p", { class: "empty-note", text: NMR_NO_MATCH_TEXT }));
    }
    messages.replaceChildren(...msg.filter((c): c is HTMLElement => c instanceof HTMLElement));
  }

  // ------------------------------------------------------------------ render
  let shownState: unknown = null;

  function render(): void {
    const s = controller.state;
    if (s === shownState) return;
    shownState = s;
    const result = s.result;
    fillSettings();
    const running = result?.scan.state === "running";
    section.setAttribute("aria-busy", String(s.loading && result === null));

    saveButton.disabled = s.saving;
    saveStatus.textContent = s.saving ? "Saving…" : "";
    saveMessage.replaceChildren(...(s.saveError ? [renderErrorBox(el, s.saveError, "set_nmr_settings")] : []));
    settingsSummary.textContent = result && settingsComplete(result.settings) ? `Settings: ${result.settings.acronym}, ${result.settings.folders.length} ${result.settings.folders.length === 1 ? "folder" : "folders"}` : "Settings";

    if (result) {
      const status = scanStatus(result.scan, result.settings.folders.length > 0);
      statusText.textContent = status.text;
      statusText.classList.toggle("busy", running);
      problems.replaceChildren(
        ...(status.problems.length > 0
          ? [el("div", { class: "banner warn", attrs: { role: "note" } }, el("strong", { text: "Folders" }), el("ul", null, ...status.problems.map((p) => el("li", { text: p }))))]
          : []),
      );
      warningsBox.replaceChildren(
        ...(result.warnings.length > 0
          ? [el("div", { class: "banner warn", attrs: { role: "note" } }, el("strong", { text: "Warnings" }), el("ul", null, ...result.warnings.map((w) => el("li", { text: w }))))]
          : []),
      );
    } else {
      statusText.textContent = "";
    }
    // The empty-state messages depend on the state too, even when the rows are the same.
    renderTable();
    renderEmpty();
  }

  return { section, render };
}
