/**
 * The "for_publi" part of a product card: the tick and, when ticked, the form
 * for HRMS, Rf, IR, optical rotation, appearance and melting point.
 *
 * Rendered with the card, as a whole, on every change. Every control has a
 * stable `data-key` ("pub-<field>") so the panel can put the focus (and the
 * caret) back; the values shown always come from the controller's draft.
 * Numbers are typed in text boxes so that "0,35" and a half-typed "1." survive.
 */

import {
  APPEARANCE_COLORS,
  APPEARANCE_STATES,
  HRMS_ION_KEYS,
  HRMS_IONS,
  HRMS_METHODS,
  MAX_ELUENT_SOLVENTS,
  MP_REQUIRED_STATES,
  type AppearanceState,
  type EluentRow,
  type GroupStatus,
  type HrmsIonKey,
  type PublicationGroup,
  type PublicationHolder,
  type PublicationState,
} from "../../shared/protocol";
import {
  ELUENT_SUGGESTIONS,
  ROTATION_SOLVENT_SUGGESTIONS,
  chargeSign,
  computeIon,
  eluentText,
  formatMz,
  formatPpm,
  ppmError,
} from "../../shared/publication";
import { parseNumberText } from "../publication-draft";
import type { PublicationController } from "../publication-state";
import { experimentAnchor, renderErrorBox } from "./common";
import type { Child, El } from "./dom";

let listCounter = 0;

const MARKS: Record<GroupStatus, { text: string; label: string }> = {
  ok: { text: "✓", label: "complete" },
  missing: { text: "✗", label: "missing" },
  not_required: { text: "n/a", label: "not required" },
};

function holderNote(el: El, holder: PublicationHolder): HTMLElement {
  return el(
    "p",
    { class: "small pub-note pub-holder", attrs: { role: "note" } },
    "Already for publication: ",
    el("span", { class: "mono", text: holder.id }),
    " (",
    experimentAnchor(el, holder.experiment_code || holder.experiment_ref, holder.experiment_url),
    ")",
  );
}

/** The tick row and the form, or null when the card has no batch. */
export function renderPublication(el: El, controller: PublicationController): HTMLElement | null {
  const ui = controller.ui;
  if (ui.id === null) return null;
  const server = ui.server;
  const blocked = controller.tickBlocked;

  const tick = el("input", { key: "pub-tick", attrs: { type: "checkbox" } });
  tick.checked = controller.ticked;
  tick.disabled = blocked !== null;
  tick.addEventListener("change", () => controller.tick(tick.checked));

  const head = el(
    "div",
    { class: blocked === "holder" || blocked === "retired" ? "pub-tickrow pub-grey" : "pub-tickrow" },
    el("label", { class: "check pub-tick" }, tick, el("span", { text: "for_publi" })),
    ui.load === "loading" ? el("span", { class: "small busy", text: "Loading…" }) : null,
    server && !controller.ticked && server.data !== null && !blocked
      ? el("span", { class: "small pub-kept", text: "Data kept" })
      : null,
  );

  const holder = server && !server.selected ? (ui.taken ?? server.holder) : (ui.taken ?? null);
  const children: Child[] = [
    head,
    ui.load === "error" && ui.loadError
      ? el("div", null, renderErrorBox(el, ui.loadError, "publication"), retryButton(el, controller))
      : null,
    ui.load === "ready" && ui.loadError ? renderErrorBox(el, ui.loadError, "publication") : null,
    server?.retired ? el("p", { class: "small pub-note", text: "This batch is retired and cannot be marked for publication." }) : null,
    holder ? holderNote(el, holder) : null,
    ui.tickError ? renderErrorBox(el, ui.tickError, "set_publication") : null,
    server && ui.draft && controller.ticked && !server.retired ? renderForm(el, controller, server) : null,
  ];
  return el("div", { class: "pub", attrs: { role: "group", "aria-label": "Data for publication" } }, ...children);
}

function retryButton(el: El, controller: PublicationController): HTMLElement {
  const button = el("button", { class: "btn small-btn", key: "pub-retry", attrs: { type: "button" }, text: "Retry" });
  button.addEventListener("click", () => controller.reload());
  return button;
}

// ------------------------------------------------------------------ form

function renderForm(el: El, controller: PublicationController, server: PublicationState): HTMLElement {
  const draft = controller.ui.draft!;
  const parsed = controller.parsed()!;
  const errors = parsed.errors;
  const groups = server.status.groups;
  const guard = (): boolean => !controller.rendering;
  /**
   * Leaving a text field (change, then blur) saves one tick later: the save
   * re-renders the card, and doing that inside the event would replace the
   * field the user is moving to before it gets focus, losing what they type
   * next. After the tick the panel finds that field focused and restores it.
   */
  const flushSoon = (): void => {
    setTimeout(() => controller.flush(), 0);
  };

  function textField(key: string, label: string, value: string, opts: { list?: string; disabled?: boolean; placeholder?: string } = {}): HTMLElement {
    const input = el("input", {
      key: `pub-${key}`,
      class: errors[key] ? "invalid" : "",
      attrs: {
        type: "text",
        autocomplete: "off",
        spellcheck: "false",
        "aria-label": label,
        ...(opts.list ? { list: opts.list } : {}),
        ...(opts.placeholder ? { placeholder: opts.placeholder } : {}),
        ...(errors[key] ? { "aria-invalid": "true" } : {}),
      },
    });
    input.value = value;
    input.disabled = opts.disabled === true;
    input.addEventListener("input", () => controller.edit(key, input.value));
    input.addEventListener("change", () => {
      if (guard()) flushSoon();
    });
    input.addEventListener("blur", () => {
      if (guard()) flushSoon();
    });
    return fieldBox(label, input, key);
  }

  function numberField(key: string, label: string, value: string, opts: { disabled?: boolean; list?: string } = {}): HTMLElement {
    const box = textField(key, label, value, opts);
    box.querySelector("input")!.setAttribute("inputmode", "decimal");
    return box;
  }

  function fieldBox(label: string, control: HTMLElement, key: string): HTMLElement {
    const message = errors[key];
    return el(
      "label",
      { class: errors[key] ? "pub-field has-error" : "pub-field" },
      el("span", { class: "pub-label", text: label }),
      control,
      message ? el("span", { class: "pub-error", attrs: { role: "alert" }, text: message }) : null,
    );
  }

  function selectField(key: string, label: string, value: string, fill: (select: HTMLSelectElement) => void, disabled = false): HTMLElement {
    const select = el("select", { key: `pub-${key}`, attrs: { "aria-label": label } });
    fill(select);
    select.value = value;
    select.disabled = disabled;
    select.addEventListener("change", () => {
      controller.edit(key, select.value);
      controller.flush();
    });
    return fieldBox(label, select, key);
  }

  const option = (value: string, text: string): HTMLOptionElement => el("option", { attrs: { value }, text });
  const blank = (): HTMLOptionElement => option("", "—");

  function heading(text: string, group: PublicationGroup): HTMLElement {
    const status = groups[group];
    const mark = status && MARKS[status];
    return el(
      "h4",
      { class: "pub-h" },
      text,
      mark
        ? el("span", {
            class: `pub-mark ${status}`,
            attrs: { role: "img", "aria-label": `${text}: ${mark.label}` },
            text: mark.text,
          })
        : null,
    );
  }

  // ---- HRMS
  const methodField = selectField("hrms-method", "HRMS method", draft.method, (s) => {
    s.append(blank(), ...HRMS_METHODS.map((m) => option(m, m)));
  });
  const ionField = selectField("hrms-ion", "Ion", draft.ion, (s) => {
    const positive = el("optgroup", { attrs: { label: "Positive" } });
    const negative = el("optgroup", { attrs: { label: "Negative" } });
    for (const key of HRMS_ION_KEYS) (HRMS_IONS[key].charge > 0 ? positive : negative).append(option(key, HRMS_IONS[key].label));
    s.append(blank(), positive, negative);
  });
  const foundField = numberField("hrms-found", "found m/z", draft.found);
  const hrms = el(
    "div",
    { class: "pub-group pub-hrms" },
    heading("HRMS", "hrms"),
    el("div", { class: "pub-hrms-grid" }, el("div", { class: "pub-col" }, methodField, ionField, foundField), massBox(el, server, draft.ion, draft.found)),
  );

  // ---- Rf
  const listId = `crm-pub-eluent-${++listCounter}`;
  const datalist = el("datalist", { attrs: { id: listId } }, ...ELUENT_SUGGESTIONS.map((s) => option(s, "")));
  const rows = draft.eluent.map((row, i) => {
    const remove = el("button", {
      class: "btn small-btn pub-remove",
      key: `pub-rf-remove-${i}`,
      attrs: { type: "button", "aria-label": `Remove solvent ${i + 1}`, title: "Remove" },
      text: "×",
    });
    remove.addEventListener("click", () => controller.removeSolvent(i));
    return el(
      "div",
      { class: "pub-eluent-row" },
      textField(`rf-solvent-${i}`, `Solvent ${i + 1}`, row.solvent, { list: listId }),
      numberField(`rf-ratio-${i}`, "parts", row.ratio),
      remove,
    );
  });
  const add = el("button", { class: "btn small-btn", key: "pub-rf-add", attrs: { type: "button" }, text: "Add solvent" });
  add.addEventListener("click", () => controller.addSolvent());
  add.hidden = draft.eluent.length >= MAX_ELUENT_SOLVENTS;
  const eluentRows: EluentRow[] = draft.eluent.map((r) => ({ solvent: r.solvent, ratio: parseNumberText(r.ratio) }));
  const preview = eluentText(eluentRows);
  const rf = el(
    "div",
    { class: "pub-group pub-rf" },
    heading("Rf", "rf"),
    numberField("rf-value", "Rf", draft.rfValue),
    el("p", { class: "small pub-label", text: "Eluent" }),
    datalist,
    ...rows,
    draft.eluent.length < MAX_ELUENT_SOLVENTS ? add : null,
    preview ? el("p", { class: "small pub-eluent-preview", text: `Eluent: ${preview}` }) : null,
  );

  // ---- IR
  const ir = el("textarea", {
    key: "pub-ir",
    class: errors.ir ? "invalid" : "",
    attrs: { "aria-label": "IR peaks", placeholder: "e.g. 2957, 1601, 1462, 1363 cm⁻¹", rows: "2" },
  });
  ir.value = draft.ir;
  ir.addEventListener("input", () => controller.edit("ir", ir.value));
  ir.addEventListener("change", () => {
    if (guard()) flushSoon();
  });
  ir.addEventListener("blur", () => {
    if (guard()) flushSoon();
  });
  const irGroup = el("div", { class: "pub-group pub-ir" }, heading("IR", "ir"), fieldBox("Peaks", ir, "ir"));

  // ---- optical rotation
  const chiral = server.optical.status === "chiral";
  const rotation = el(
    "div",
    { class: chiral ? "pub-group pub-rotation" : "pub-group pub-rotation pub-grey" },
    heading("Specific optical rotation [α]D", "rotation"),
    chiral ? null : el("p", { class: "small pub-optical", text: server.optical.label }),
    el(
      "div",
      { class: "pub-grid2" },
      numberField("rot-value", "value (deg)", draft.rotValue, { disabled: !chiral }),
      numberField("rot-temp", "temperature (°C)", draft.rotTemp, { disabled: !chiral }),
      numberField("rot-conc", "c (g/100 mL)", draft.rotConc, { disabled: !chiral }),
      textField("rot-solvent", "solvent", draft.rotSolvent, { list: `${listId}-rot`, disabled: !chiral }),
    ),
    el("datalist", { attrs: { id: `${listId}-rot` } }, ...ROTATION_SOLVENT_SUGGESTIONS.map((s) => option(s, ""))),
  );

  // ---- appearance
  const appearance = el(
    "div",
    { class: "pub-group pub-appearance" },
    heading("Appearance", "appearance"),
    el(
      "div",
      { class: "pub-grid2" },
      selectField("app-state", "physical state", draft.state, (s) => s.append(blank(), ...APPEARANCE_STATES.map((v) => option(v, v)))),
      selectField("app-color", "color", draft.color, (s) => s.append(blank(), ...APPEARANCE_COLORS.map((v) => option(v, v)))),
    ),
  );

  // ---- melting point
  const dec = el("input", { key: "pub-mp-dec", attrs: { type: "checkbox" } });
  dec.checked = draft.decomposes;
  dec.addEventListener("change", () => {
    controller.edit("mp-dec", dec.checked);
    controller.flush();
  });
  const notRequired =
    draft.state !== "" && !(MP_REQUIRED_STATES as readonly string[]).includes(draft.state)
      ? `not required for ${draft.state as AppearanceState}`
      : null;
  const melting = el(
    "div",
    { class: "pub-group pub-mp" },
    heading("Melting point", "melting_point"),
    notRequired ? el("p", { class: "small pub-mp-hint", text: notRequired }) : null,
    el(
      "div",
      { class: "pub-grid2" },
      numberField("mp-from", "from (°C)", draft.mpFrom),
      numberField("mp-to", "to (°C)", draft.mpTo),
    ),
    el("label", { class: "check" }, dec, el("span", { text: "decomposes" })),
  );

  return el("div", { class: "pub-form" }, hrms, rf, irGroup, rotation, appearance, melting, statusBlock(el, controller, server, Object.keys(errors).length > 0));
}

/** "M: formula", the ion with its calculated m/z and the deviation of the found value. */
function massBox(el: El, server: PublicationState, ionKey: string, foundText: string): HTMLElement {
  const neutral = server.neutral;
  const ion = (HRMS_ION_KEYS as readonly string[]).includes(ionKey) ? (ionKey as HrmsIonKey) : null;
  const calc = computeIon(neutral, ion);
  const lines: Child[] = [];
  if (neutral) lines.push(el("p", { class: "pub-m", text: `M: ${neutral.formula}` }));
  if (calc) {
    lines.push(el("p", { class: "pub-ion", text: `${calc.formula}${chargeSign(calc.charge)} · calcd ${formatMz(calc.mz)}` }));
    const found = foundText.trim() === "" ? null : parseNumberText(foundText);
    if (found !== null && found > 0) lines.push(el("p", { class: "pub-ppm", text: `Δ ${formatPpm(ppmError(calc.mz, found))}` }));
  } else if (!neutral || ion !== null) {
    lines.push(
      el("p", { class: "small pub-nocalc", text: "Calculated mass not available" + (neutral && neutral.charge !== 0 ? " (charged structure)" : "") }),
    );
  }
  if (neutral && neutral.fragments > 1) lines.push(el("p", { class: "small pub-salt", text: "largest fragment only (salt)" }));
  return el("div", { class: "pub-side", attrs: { "aria-label": "Calculated mass" } }, ...lines);
}

/** "Complete for publication" / "Missing: ...", and how the data is saved. */
function statusBlock(el: El, controller: PublicationController, server: PublicationState, invalid: boolean): HTMLElement {
  const ui = controller.ui;
  const status = server.selected
    ? server.status.complete
      ? el("p", { class: "pub-status complete", text: "Complete for publication" })
      : el("p", { class: "pub-status incomplete", text: `Missing: ${server.status.missing.map((m) => m.label).join(", ")}` })
    : null;
  let save: string | null = null;
  if (ui.saving) save = "Saving…";
  else if (ui.dirty && invalid) save = "Not saved: fix the marked fields";
  else if (ui.dirty && !ui.saveError) save = "Not saved yet";
  else if (ui.saved) save = "Saved";
  return el(
    "div",
    { class: "pub-foot" },
    status,
    save ? el("p", { class: "small pub-save", attrs: { "aria-live": "polite" }, text: save }) : null,
    ui.saveError ? renderErrorBox(el, ui.saveError, "set_publication") : null,
    ...server.warnings.map((w) => el("p", { class: "small pub-warning", text: w })),
  );
}
