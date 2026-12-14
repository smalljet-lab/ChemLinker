/**
 * The "SI" view of the compounds page: the experimental part of the
 * Supporting Information, one row per compound in the order the registry
 * gives (simplest first), with the label, the procedure and the NMR spectra
 * the user can correct, and the buttons that write the Word and LaTeX files.
 * Logic: si.ts. Text from the host only ever goes in as text nodes; experiment
 * links only through `experimentAnchor`.
 */

import { experimentAnchor, renderErrorBox } from "../content/ui/common";
import { copyButton, type CopyContext } from "../content/ui/details";
import type { Child, El } from "../content/ui/dom";
import { MAX_REACTION_LONG_TEXT, MAX_SI_LABEL, type SiEntry, type SiFileKind } from "../shared/protocol";
import {
  duplicateLabels,
  exportSummary,
  nmrChips,
  NO_SI_TEXT,
  siCountLine,
  SI_EXPORTING_TEXT,
  SI_FORMAT_BUTTONS,
  SI_KEPT_EXPLANATION,
  siStatusText,
  type SiController,
} from "./si";
import { yieldExperimentText } from "./state";

export interface SiViewDeps {
  el: El;
  controller: SiController;
  copyText(text: string): Promise<void>;
  announce(message: string): void;
  /** A compound ID was clicked: show it in the compound list. */
  showCompound(id: string): void;
  /**
   * Render the whole page again (the page keeps the focus across its renders).
   * Without it the view renders only itself.
   */
  requestRender?(): void;
}

export interface SiView {
  section: HTMLElement;
  render(): void;
}

const COLUMNS = ["#", "Label", "Compound", "Experiment", "Procedure", "NMR", "Data lines", "Status"] as const;
const FILE_KIND_TEXT: Readonly<Record<SiFileKind, string>> = {
  docx: "Word document",
  tex: "LaTeX document",
  labels: "LaTeX labels",
  scheme: "Scheme (ChemDraw)",
  pdf: "Scheme (PDF)",
};

export function buildSiView(deps: SiViewDeps): SiView {
  const { el, controller } = deps;
  const copyCtx: CopyContext = { copyText: deps.copyText, announce: deps.announce };

  // What the user is typing and has open; kept across renders.
  const labelDrafts = new Map<string, string>();
  const procedureDrafts = new Map<string, string>();
  const openLines = new Set<string>();
  let version = 0;

  const exportButtons = SI_FORMAT_BUTTONS.map(({ format, text }) => {
    const button = el("button", { class: "btn", key: `si-export-${format}`, attrs: { type: "button" }, text });
    button.addEventListener("click", () => void controller.exportSi(format));
    return button;
  });
  const exportStatus = el("p", { class: "small busy si-export-status" });
  exportStatus.hidden = true;
  const exportOutput = el("div", { class: "si-export-output" });
  const count = el("p", { class: "result-line si-count" });
  const messages = el("div", { class: "messages si-messages" });
  const body = el("tbody");
  const headRow = el("tr", null, ...COLUMNS.map((c) => el("th", { attrs: { scope: "col" }, text: c })));
  const table = el("table", { class: "si-table", attrs: { "aria-labelledby": "si-heading" } }, el("thead", null, headRow), body);

  const section = el(
    "section",
    { class: "results si-view", attrs: { id: "view-si", "aria-labelledby": "si-heading" } },
    el("h2", { attrs: { id: "si-heading" }, text: "Supporting information" }),
    el(
      "div",
      { class: "small si-help" },
      el("p", {
        text:
          "The experimental part of the SI, written from the compounds marked \"for_publi\". " +
          "The order is simplest first: a compound always comes after the compounds it is made from.",
      }),
      el(
        "ul",
        null,
        el("li", { text: "Labels (S1, S2, …) can be edited; they are used in the headings and under the drawn compounds." }),
        el("li", { text: "The procedure comes from the ELN; edit it here if the paper needs another text." }),
        el("li", { text: "The NMR spectra are chosen on the compound's page (Spectra and files); the default is the 13C and the spectra of its MestReNova document." }),
        el("li", { text: "A scheme (.cdxml) you edited in ChemDraw is kept as it is on the next export, and re-rendered for LaTeX." }),
      ),
    ),
    el("div", { class: "row si-export-row" }, ...exportButtons),
    exportStatus,
    exportOutput,
    count,
    messages,
    el("div", { class: "table-wrap" }, table),
  );
  section.hidden = true;

  // ------------------------------------------------------------------ rows

  function badge(text: string, kind: "ok" | "missing" | "info"): HTMLElement {
    return el("span", { class: `si-badge si-badge-${kind}`, text });
  }

  function labelCell(entry: SiEntry, duplicate: boolean): HTMLElement {
    const id = entry.core_stereo_id;
    const input = el("input", {
      class: "si-label-input",
      key: `si-label:${id}`,
      attrs: {
        type: "text",
        maxlength: String(MAX_SI_LABEL),
        autocomplete: "off",
        spellcheck: "false",
        placeholder: entry.auto_label,
        "aria-label": `Label of ${id}`,
      },
    });
    input.value = labelDrafts.get(id) ?? (entry.label_custom ? entry.label : "");
    input.addEventListener("input", () => labelDrafts.set(id, input.value));
    input.addEventListener("change", () => {
      const text = input.value.trim();
      const current = entry.label_custom ? entry.label : "";
      if (text === current || (text === entry.auto_label && !entry.label_custom)) {
        labelDrafts.delete(id);
        input.value = current;
        return;
      }
      labelDrafts.set(id, input.value);
      // Saved one tick later: "change" comes with the blur of Tab / a click, and
      // the save re-renders the table; done at once, it would replace the field
      // before the browser moved the focus on, and the focus would be lost.
      setTimeout(() => {
        void controller.save(id, { label: text === "" ? null : text }).then(() => {
          labelDrafts.delete(id);
          bump();
        });
      }, 0);
    });
    const reset = entry.label_custom
      ? el("button", {
          class: "btn small-btn",
          key: `si-label-reset:${id}`,
          attrs: { type: "button", "aria-label": `Reset the label of ${id} to ${entry.auto_label}`, title: `Back to ${entry.auto_label}` },
          text: "Reset",
        })
      : null;
    reset?.addEventListener("click", () => {
      labelDrafts.delete(id);
      void controller.save(id, { label: null });
    });
    const hasWarning = entry.warnings.some((w) => /label/i.test(w));
    return el(
      "td",
      { class: "si-label" },
      el("div", { class: "row inline" }, input, reset),
      el("div", { class: "small si-shown-label" }, "In the SI: ", el("strong", { text: entry.label })),
      duplicate && !hasWarning ? el("div", { class: "small si-warn", text: "Another entry has the same label." }) : null,
    );
  }

  function procedureCell(entry: SiEntry): HTMLElement {
    const id = entry.core_stereo_id;
    const status =
      entry.procedure === null || entry.procedure.trim() === ""
        ? badge("missing", "missing")
        : entry.procedure_source === "custom"
          ? badge("custom", "info")
          : badge("ELN", "ok");
    const edit = el("button", {
      class: "btn small-btn",
      key: `si-procedure-edit:${id}`,
      attrs: { type: "button", "aria-label": `Edit the procedure of ${entry.label}`, "aria-expanded": String(procedureDrafts.has(id)) },
      text: "Edit",
    });
    edit.addEventListener("click", () => {
      if (!procedureDrafts.has(id)) procedureDrafts.set(id, entry.procedure ?? "");
      bump();
    });
    return el("td", { class: "si-procedure" }, status, " ", edit);
  }

  function nmrCell(entry: SiEntry): HTMLElement {
    const id = entry.core_stereo_id;
    const chips = nmrChips(entry);
    const kind = entry.spectra_custom ? "custom" : "default";
    const reset = entry.spectra_custom
      ? el("button", {
          class: "btn small-btn",
          key: `si-spectra-reset:${id}`,
          attrs: { type: "button", "aria-label": `Back to the default NMR choice of ${entry.label}` },
          text: "Reset to default",
        })
      : null;
    reset?.addEventListener("click", () => void controller.save(id, { spectra: null }));
    return el(
      "td",
      { class: "si-nmr" },
      chips.length > 0
        ? el("span", { class: "si-chips", attrs: { "aria-label": "Spectra used" } }, ...chips.map((c) => el("span", { class: "si-chip", text: c })))
        : el("span", { class: "si-none", text: "none" }),
      " ",
      badge(kind, kind === "custom" ? "info" : "ok"),
      reset ? el("div", null, reset) : null,
    );
  }

  function linesCell(entry: SiEntry): HTMLElement {
    const id = entry.core_stereo_id;
    if (entry.lines.length === 0) return el("td", { class: "si-lines" }, el("span", { class: "si-none", text: "none" }));
    const details = el(
      "details",
      { class: "si-lines-details" },
      el("summary", { text: `Preview (${entry.lines.length})` }),
      el("div", { class: "si-lines-text", attrs: { tabindex: "0", "aria-label": `Data lines of ${entry.label}` } }, ...entry.lines.map((l) => el("p", { text: l.text }))),
    );
    details.open = openLines.has(id);
    details.addEventListener("toggle", () => {
      if (details.open) openLines.add(id);
      else openLines.delete(id);
    });
    return el("td", { class: "si-lines" }, details);
  }

  function statusCell(entry: SiEntry): HTMLElement {
    if (entry.missing.length === 0) {
      return el("td", { class: "si-cell si-ok" }, el("span", { class: "pub-mark", attrs: { "aria-hidden": "true" }, text: "✓ " }), el("span", { text: siStatusText(entry) }));
    }
    return el(
      "td",
      { class: "si-cell si-missing" },
      el("span", { class: "pub-mark", attrs: { "aria-hidden": "true" }, text: "✗ " }),
      el("span", { text: siStatusText(entry) }),
      el("ul", { class: "si-missing-list" }, ...entry.missing.map((m) => el("li", { text: m.label }))),
    );
  }

  function procedureEditor(entry: SiEntry): HTMLElement {
    const id = entry.core_stereo_id;
    const area = el("textarea", {
      class: "si-procedure-text",
      key: `si-procedure-text:${id}`,
      attrs: { id: `si-procedure-${id}`, rows: "10", maxlength: String(MAX_REACTION_LONG_TEXT), spellcheck: "true" },
    });
    area.value = procedureDrafts.get(id) ?? "";
    area.addEventListener("input", () => procedureDrafts.set(id, area.value));
    const saving = controller.state.saving.has(id);
    const save = el("button", { class: "btn", key: `si-procedure-save:${id}`, attrs: { type: "button" }, text: "Save" });
    const cancel = el("button", { class: "btn", key: `si-procedure-cancel:${id}`, attrs: { type: "button" }, text: "Cancel" });
    const useEln = el("button", {
      class: "btn",
      key: `si-procedure-eln:${id}`,
      attrs: { type: "button", title: "Throw the edited text away and use the ELN field" },
      text: "Use ELN text",
    });
    save.disabled = saving;
    useEln.disabled = saving;
    useEln.hidden = entry.procedure_source !== "custom";
    save.addEventListener("click", () => {
      void controller.save(id, { procedure: area.value }).then((ok) => {
        if (ok) procedureDrafts.delete(id);
        bump();
      });
    });
    useEln.addEventListener("click", () => {
      void controller.save(id, { procedure: null }).then((ok) => {
        if (ok) procedureDrafts.delete(id);
        bump();
      });
    });
    cancel.addEventListener("click", () => {
      procedureDrafts.delete(id);
      bump();
    });
    return el(
      "div",
      { class: "si-procedure-editor" },
      el("label", { class: "field", attrs: { for: `si-procedure-${id}` }, text: `Procedure of ${entry.label}` }),
      area,
      el("div", { class: "row" }, save, useEln, cancel, saving ? el("span", { class: "small busy", text: "Saving…" }) : null),
      entry.eln_procedure === null ? el("p", { class: "small", text: "The ELN has no procedure text for this experiment." }) : null,
    );
  }

  function rowsFor(entry: SiEntry, duplicate: boolean): HTMLElement[] {
    const id = entry.core_stereo_id;
    const state = controller.state;
    const compound = el("button", {
      class: "link-btn mono",
      key: `si-compound:${id}`,
      attrs: { type: "button", title: `Show ${id} in the compound list` },
      text: id,
    });
    compound.addEventListener("click", () => deps.showCompound(id));
    const main = el(
      "tr",
      { class: "si-row", attrs: { "data-id": id } },
      el("td", { class: "si-position", text: String(entry.position) }),
      labelCell(entry, duplicate),
      el("td", { class: "si-compound" }, compound, entry.name ? el("div", { class: "small si-name", text: entry.name }) : null),
      el("td", { class: "exp" }, experimentAnchor(el, yieldExperimentText(entry), entry.experiment_url)),
      procedureCell(entry),
      nmrCell(entry),
      linesCell(entry),
      statusCell(entry),
    );
    const extra: Child[] = [];
    const error = state.saveErrors.get(id);
    if (error) extra.push(renderErrorBox(el, error, "set_si_entry"));
    if (entry.warnings.length > 0) extra.push(el("ul", { class: "small si-warn si-entry-warnings" }, ...entry.warnings.map((w) => el("li", { text: w }))));
    if (procedureDrafts.has(id)) extra.push(procedureEditor(entry));
    if (extra.length === 0) return [main];
    const detail = el("tr", { class: "si-detail", attrs: { "data-id": id } }, el("td", { attrs: { colspan: String(COLUMNS.length) } }, ...extra));
    return [main, detail];
  }

  // ------------------------------------------------------------------ export

  function exportOutputNodes(): Child[] {
    const { export: exp } = controller.state;
    const out: Child[] = [];
    if (exp.error) out.push(renderErrorBox(el, exp.error, "export_si"));
    const r = exp.result;
    if (!r) return out;
    out.push(
      el(
        "div",
        { class: "si-export-result" },
        el("p", { class: "small si-export-folder" }, "Written to ", el("span", { class: "mono", text: r.folder }), " ", copyButton(el, copyCtx, r.folder, "the SI folder", "si-copy-folder")),
        el("p", { class: "small si-export-counts", text: exportSummary(r) }),
        el("p", { class: "small si-export-note", text: `Schemes: ${SI_KEPT_EXPLANATION}.` }),
        r.files.length > 0
          ? el(
              "ul",
              { class: "list si-export-files", attrs: { "aria-label": "Files written" } },
              ...r.files.map((f) =>
                el("li", null, el("span", { class: "small", text: `${FILE_KIND_TEXT[f.kind] ?? f.kind}: ` }), el("span", { class: "mono", text: f.path })),
              ),
            )
          : null,
        !r.office.chemdraw
          ? el("p", { class: "banner warn si-office", attrs: { role: "note" }, text: "ChemDraw could not be used: the schemes of the Word document are written as lines naming their .cdxml files, and no PDF was made for LaTeX." })
          : null,
        !r.office.word
          ? el("p", { class: "banner warn si-office", attrs: { role: "note" }, text: "Word could not be used: the Word document has no embedded schemes." })
          : null,
        r.warnings.length > 0
          ? el(
              "div",
              { class: "banner warn", attrs: { role: "note" } },
              el("strong", { text: "Warnings" }),
              el("ul", null, ...r.warnings.map((w) => el("li", { text: w }))),
            )
          : null,
      ),
    );
    return out;
  }

  // ------------------------------------------------------------------ render

  function bump(): void {
    version++;
    if (deps.requestRender) deps.requestRender();
    else render();
  }

  let shownState: unknown = null;
  let shownVersion = -1;

  function render(): void {
    const s = controller.state;
    if (s === shownState && version === shownVersion) return;
    shownState = s;
    shownVersion = version;

    const running = s.export.running !== null;
    for (const b of exportButtons) b.disabled = running || s.entries === null || s.entries.length === 0;
    exportStatus.hidden = !running;
    exportStatus.textContent = running ? SI_EXPORTING_TEXT : "";
    section.setAttribute("aria-busy", String(running || s.loading));
    exportOutput.replaceChildren(...exportOutputNodes().filter((c): c is HTMLElement => c instanceof HTMLElement));

    const entries = s.entries ?? [];
    count.textContent = s.loading && s.entries === null ? "Loading the SI…" : s.entries === null ? "" : siCountLine(entries);

    const msg: Child[] = [];
    if (s.error) {
      msg.push(renderErrorBox(el, s.error, "si_overview"));
      const retry = el("button", { class: "btn", key: "si-retry", attrs: { type: "button" }, text: "Retry" });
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
    if (s.entries !== null && entries.length === 0 && !s.loading) msg.push(el("p", { class: "empty-note", text: NO_SI_TEXT }));
    if (s.folder !== "") {
      msg.push(el("p", { class: "small si-folder" }, "SI folder: ", el("span", { class: "mono", text: s.folder }), " ", copyButton(el, copyCtx, s.folder, "the SI folder", "si-copy-folder-top")));
    }
    messages.replaceChildren(...msg.filter((c): c is HTMLElement => c instanceof HTMLElement));

    const dup = duplicateLabels(entries);
    body.replaceChildren(...entries.flatMap((e) => rowsFor(e, dup.has(e.label.trim().toLowerCase()))));
    table.hidden = entries.length === 0;
    table.setAttribute("aria-busy", String(s.loading));
  }

  return { section, render };
}
