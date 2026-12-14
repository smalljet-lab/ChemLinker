/**
 * Page bridge: runs in the PAGE's own world (manifest `"world": "MAIN"`),
 * where the ELN's ZK objects (`zk`, `zAu`) live. Implements
 * `shared/bridge.ts`: answers each request event exactly once.
 *
 * `molfile` asks the ZK widget of a product structure for its molfile the way
 * the ELN itself does: it fires `onGetMolfile` to the server, which answers
 * with a `download` command; a temporary hook on `zAu.cmd0.download` catches
 * that URL instead of letting the browser download a file, and the molfile is
 * then fetched from the same origin.
 *
 * `reaction` reads the experiment's reaction grids and fields (reactants,
 * reagents, solvents, temperature, reference amount, units) through the
 * ELN's own component ids (`zk.Widget.$('$id')`). Read-only: it only reads
 * texts and input values, sends nothing to the server.
 *
 * Safety rules:
 * - one molfile request at a time (the download hook is global);
 * - the hook only takes a same-origin URL under /zkau/ ending in
 *   /molfile.mol; any other download goes to the original function untouched;
 * - the original function is restored in every path (success, timeout, error);
 * - one time limit covers the whole read (the server's answer and the
 *   download), so a download that never ends cannot hold up the next request;
 * - never throws into the page, touches nothing else, and does nothing at all
 *   until a request arrives.
 *
 * This is the ONLY file under src/ allowed to call fetch (same origin only).
 */

import {
  BRIDGE_INSTALLED_FLAG,
  BRIDGE_MOLFILE_TIMEOUT_MS,
  BRIDGE_REQUEST_EVENT,
  BRIDGE_RESPONSE_EVENT,
  type BridgeErrorCode,
  type BridgeResponse,
  type PageAmounts,
  type PageComponent,
  type PageDetails,
  type PageProduct,
  type PageReaction,
} from "../shared/bridge";
import { MAX_REACTION_LONG_TEXT, MAX_STRUCTURE_CHARS } from "../shared/protocol";

/* eslint-disable @typescript-eslint/no-explicit-any */
type AnyFn = (...args: any[]) => any;

export interface BridgeWindow {
  document: Document;
  location: { href: string; origin: string };
  CustomEvent: typeof CustomEvent;
  fetch: (input: string, init?: RequestInit) => Promise<Response>;
  setTimeout: (fn: () => void, ms: number) => any;
  clearTimeout: (timer: any) => void;
  /** Used to give up a download that takes too long; without it the download is only no longer waited for. */
  AbortController?: typeof AbortController;
  zk?: any;
  zAu?: any;
}

export interface BridgeOptions {
  timeoutMs?: number;
}

const INSTALLED = BRIDGE_INSTALLED_FLAG;
const MAX_REQUEST_DETAIL = 10_000;

function errorMessage(error: unknown): string {
  try {
    if (error && typeof error === "object" && "message" in error && typeof (error as any).message === "string") {
      return (error as any).message.slice(0, 300);
    }
  } catch {
    // ignore
  }
  return "unexpected error";
}

/** The molfile download URL, or null when `url` is anything else. */
export function molfileDownloadUrl(url: unknown, location: { href: string; origin: string }): string | null {
  if (typeof url !== "string" || url === "") return null;
  let parsed: URL;
  try {
    parsed = new URL(url, location.href);
  } catch {
    return null;
  }
  if (parsed.origin !== location.origin) return null;
  if (!parsed.pathname.startsWith("/zkau/") || !parsed.pathname.endsWith("/molfile.mol")) return null;
  return parsed.href;
}

function hasZk(win: BridgeWindow): boolean {
  try {
    return (
      !!win.zk &&
      !!win.zk.Widget &&
      typeof win.zk.Widget.$ === "function" &&
      !!win.zAu &&
      !!win.zAu.cmd0 &&
      typeof win.zAu.cmd0.download === "function"
    );
  } catch {
    return false;
  }
}

// ------------------------------------------------------------------ reaction

/** At most this many rows are read from one grid, and this many characters from one text. */
export const MAX_PAGE_ROWS = 200;
export const MAX_PAGE_TEXT = 2000;

/** Whitespace collapsed (also no-break spaces), trimmed, clipped; empty -> null. */
function cleanText(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const text = value.replace(/\s+/g, " ").trim().slice(0, MAX_PAGE_TEXT);
  return text === "" ? null : text;
}

function isElement(value: unknown): value is Element {
  return (
    !!value &&
    typeof value === "object" &&
    (value as { nodeType?: unknown }).nodeType === 1 &&
    typeof (value as Element).querySelectorAll === "function"
  );
}

/**
 * A structure macro's `smiles` attribute: whitespace collapsed, trimmed; never
 * clipped (a clipped SMILES would be another molecule): null when empty or
 * longer than MAX_REACTION_LONG_TEXT.
 */
function smilesText(value: unknown): string | null {
  if (typeof value !== "string" || value.length > MAX_REACTION_LONG_TEXT * 2) return null;
  const text = value.replace(/\s+/g, " ").trim();
  return text === "" || text.length > MAX_REACTION_LONG_TEXT ? null : text;
}

/**
 * A long text as typed: line breaks kept as "\n" (CR LF and CR become "\n"),
 * trimmed, at most MAX_REACTION_LONG_TEXT characters; empty -> null.
 */
function cleanLongText(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const text = value.replace(/\r\n?/g, "\n").trim().slice(0, MAX_REACTION_LONG_TEXT).trim();
  return text === "" ? null : text;
}

/** Elements that start and end a line of their own in the ELN's rich texts. */
const BLOCK_ELEMENTS = new Set([
  "P", "DIV", "LI", "UL", "OL", "H1", "H2", "H3", "H4", "H5", "H6", "TABLE", "TR", "BLOCKQUOTE", "PRE", "HR",
]);
const SKIPPED_ELEMENTS = new Set(["SCRIPT", "STYLE", "TEMPLATE"]);

/**
 * The plain text of the ELN's rich-text HTML (a view-mode `.z-editarea`):
 * block elements and `<br>` become line breaks, spaces within a line are
 * collapsed, every line is trimmed; at most MAX_REACTION_LONG_TEXT
 * characters; empty -> null. Reads the DOM only (nothing is parsed or run).
 */
export function editAreaText(root: Element | null | undefined): string | null {
  if (!root) return null;
  let out = "";
  const limit = MAX_REACTION_LONG_TEXT * 2;
  const lineBreak = (): void => {
    if (out !== "" && !out.endsWith("\n")) out += "\n";
  };
  const walk = (node: Node, depth: number): void => {
    if (out.length > limit || depth > 100) return;
    if (node.nodeType === 3) {
      out += (node.nodeValue ?? "").replace(/\s+/g, " ");
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = (node as Element).tagName.toUpperCase();
    if (SKIPPED_ELEMENTS.has(tag)) return;
    if (tag === "BR") {
      out += "\n";
      return;
    }
    const block = BLOCK_ELEMENTS.has(tag);
    if (block) lineBreak();
    for (const child of Array.from(node.childNodes)) walk(child, depth + 1);
    if (block) lineBreak();
  };
  try {
    for (const child of Array.from(root.childNodes)) walk(child, 0);
  } catch {
    return null;
  }
  const text = out
    .split("\n")
    .map((line) => line.replace(/\s+/g, " ").trim())
    .join("\n")
    .trim()
    .slice(0, MAX_REACTION_LONG_TEXT)
    .trim();
  return text === "" ? null : text;
}

/**
 * A ZK datebox value (a Date, or ZK's own date class with the same getters)
 * as local time with its offset: "2026-11-18T18:48:23+01:00". Built from the
 * getters because the ELN's date class answers `toISOString()` with "".
 * Null for anything else.
 */
export function localDateTime(value: unknown): string | null {
  try {
    if (!value || typeof value !== "object") return null;
    const d = value as Date;
    const parts = [
      d.getFullYear(),
      d.getMonth(),
      d.getDate(),
      d.getHours(),
      d.getMinutes(),
      d.getSeconds(),
      d.getTimezoneOffset(),
    ];
    if (!parts.every((n) => typeof n === "number" && Number.isInteger(n))) return null;
    const [year, month, day, hours, minutes, seconds, offset] = parts as [number, number, number, number, number, number, number];
    if (year < 1 || year > 9999 || Math.abs(offset) >= 24 * 60) return null;
    const two = (n: number) => String(n).padStart(2, "0");
    // getTimezoneOffset() is UTC minus local time: -60 is one hour ahead of UTC ("+01:00").
    const sign = offset <= 0 ? "+" : "-";
    const abs = Math.abs(offset);
    return (
      `${String(year).padStart(4, "0")}-${two(month + 1)}-${two(day)}T${two(hours)}:${two(minutes)}:${two(seconds)}` +
      `${sign}${two(Math.floor(abs / 60))}:${two(abs % 60)}`
    );
  } catch {
    return null;
  }
}

function hasWidgetLookup(win: BridgeWindow): boolean {
  try {
    return !!win.zk && !!win.zk.Widget && typeof win.zk.Widget.$ === "function";
  } catch {
    return false;
  }
}

/**
 * Reads what the experiment in this frame shows about its reaction, through
 * the ELN's own component ids (see `PageReaction`). Never throws; a widget
 * that is missing gives an empty value. Null when the frame shows no
 * reactants grid (not an experiment page).
 */
export function readPageReaction(win: BridgeWindow): PageReaction | null {
  /** The ZK widget with this id, or null. */
  const widget = (zkId: string): any => {
    try {
      return win.zk.Widget.$(`$${zkId}`) ?? null;
    } catch {
      return null;
    }
  };
  /** The DOM node of the ZK component with this id, or null. */
  const node = (zkId: string): Element | null => {
    try {
      const w = widget(zkId);
      const n = w && typeof w.$n === "function" ? w.$n() : null;
      return isElement(n) ? n : null;
    } catch {
      return null;
    }
  };
  /**
   * Every input of the current reading (amounts, solvents, temperature,
   * reference amount); `readOnly` is true when all of them are read-only.
   * The other fields (`quietValue`) never count: some of them are writable
   * or only disabled even while the experiment is shown saved.
   */
  const inputsRead: HTMLInputElement[] = [];
  const inputValue = (input: Element | null | undefined): string | null => {
    if (!input) return null;
    const field = input as HTMLInputElement;
    inputsRead.push(field);
    try {
      return cleanText(field.value);
    } catch {
      return null;
    }
  };
  /** An input's (or textarea's) value as shown, one line; does not count for `readOnly`. */
  const quietValue = (input: Element | null | undefined): string | null => {
    if (!input) return null;
    try {
      return cleanText((input as HTMLInputElement).value);
    } catch {
      return null;
    }
  };
  /** The `nth` input with this placeholder in the row, else the `index`-th input of cell `cell`. */
  const rowInput = (cells: Element[], tr: Element, placeholder: string, cell: number, index = 0, nth = 0): Element | null => {
    try {
      const found = Array.from(tr.querySelectorAll("input")).filter((i) => i.getAttribute("placeholder") === placeholder);
      if (found.length > 0) return found[nth] ?? null;
      return cells[cell]?.querySelectorAll("input")[index] ?? null;
    } catch {
      return null;
    }
  };
  const selectedText = (select: Element | null | undefined): string | null => {
    if (!select) return null;
    try {
      const s = select as HTMLSelectElement;
      const option = s.selectedIndex >= 0 ? s.options[s.selectedIndex] : select.querySelector("option[selected]");
      return option ? cleanText(option.textContent) : null;
    } catch {
      return null;
    }
  };
  const unitOf = (zkId: string): string | null => {
    const n = node(zkId);
    if (!n) return null;
    return selectedText(n.matches("select") ? n : n.querySelector("select"));
  };
  const rowsOf = (grid: Element | null): Element[] => {
    if (!grid) return [];
    try {
      return Array.from(grid.querySelectorAll(":scope > .z-grid-body tbody.z-rows > tr.z-row")).slice(0, MAX_PAGE_ROWS);
    } catch {
      return [];
    }
  };
  /** Actual (first input) and Plan (second input) of one amount cell. */
  const pair = (cell: Element | undefined): [string | null, string | null] => {
    if (!cell) return [null, null];
    const inputs = cell.querySelectorAll("input");
    return [inputValue(inputs[0]), inputValue(inputs[1])];
  };
  const labelsOf = (cell: Element): string[] => {
    const out: string[] = [];
    for (const span of Array.from(cell.querySelectorAll("span.z-label"))) {
      const text = cleanText(span.textContent);
      if (text !== null) out.push(text);
    }
    return out;
  };

  /** The first label of a name cell, without a trailing comma. */
  const nameOf = (nameCell: Element | undefined): string | null => {
    if (!nameCell) return null;
    const first = labelsOf(nameCell)[0];
    return first === undefined ? null : cleanText(first.replace(/,\s*$/, ""));
  };
  const pkOf = (link: Element | null): string | null => {
    if (!link) return null;
    const m = /[?&]pk=(\d+)/.exec(link.getAttribute("href") ?? "");
    return m ? m[1]!.slice(0, 40) : null;
  };

  const component = (tr: Element, index: number): PageComponent => {
    const cells = Array.from(tr.children);
    const macro = cells[2]?.querySelector("div.z-macro[smiles]") ?? null;
    let sourceRef: string | null = null;
    let sourceCode: string | null = null;
    let container: string | null = null;
    let containerCode: string | null = null;
    let chemicalRef: string | null = null;
    const nameCell = cells[3];
    const name = nameOf(nameCell);
    if (nameCell) {
      const link = nameCell.querySelector('a[href*="table=ElnReaction"]');
      if (link) {
        sourceRef = pkOf(link);
        sourceCode = cleanText(link.textContent);
      }
      chemicalRef = pkOf(nameCell.querySelector('a[href*="table=CdbMolecule"]'));
      const containerLink = nameCell.querySelector('a[href*="table=CdbContainer"]');
      container = containerLink ? cleanText(containerLink.textContent) : null;
      // The small label at the end of the cell (font-size 6pt): the container's barcode.
      const small = Array.from(nameCell.querySelectorAll("span.z-label")).filter((s) =>
        /font-size/i.test(s.getAttribute("style") ?? ""),
      );
      containerCode = small.length > 0 ? cleanText(small[small.length - 1]!.textContent) : null;
    }
    const input = (placeholder: string, cell: number, i = 0) => quietValue(rowInput(cells, tr, placeholder, cell, i));
    const formulaInputs = cells[4]?.querySelectorAll("input");
    const [eqA, eqP] = pair(cells[1]);
    const [nA, nP] = pair(cells[6]);
    const [mA, mP] = pair(cells[8]);
    const [vA, vP] = pair(cells[10]);
    const actual: PageAmounts = { eq: eqA, n: nA, m: mA, v: vA };
    const planned: PageAmounts = { eq: eqP, n: nP, m: mP, v: vP };
    const handle = macro && macro.id ? macro.id.slice(0, 200) : null;
    return {
      row: index + 1,
      handle,
      smiles: macro ? smilesText(macro.getAttribute("smiles")) : null,
      name,
      formula: formulaInputs ? cleanText((formulaInputs[0] as HTMLInputElement | undefined)?.value) : null,
      cas: formulaInputs ? cleanText((formulaInputs[1] as HTMLInputElement | undefined)?.value) : null,
      sourceRef,
      sourceCode,
      actual,
      planned,
      mw: input("MW", 5),
      concentration: input("c", 7),
      density: input("ρ", 9),
      comment: input("Comment", 11),
      remaining: input("Rem. (%)", 11, 1),
      hazardCodes: input("Hazard codes (GHS)", 12),
      hStatements: input("Hazard statements", 13),
      pStatements: input("Precautionary statements", 13, 1),
      container,
      containerCode,
      chemicalRef,
    };
  };
  const grid = (zkId: string): PageComponent[] => {
    const out: PageComponent[] = [];
    rowsOf(node(zkId)).forEach((tr, i) => {
      try {
        out.push(component(tr, i));
      } catch {
        // an unreadable row is left out
      }
    });
    return out;
  };

  /** One row of the products grid. Inputs show rounded values (their `title` has more digits): the value is what counts. */
  const product = (tr: Element, index: number): PageProduct => {
    const cells = Array.from(tr.children);
    const macro = cells[2]?.querySelector("div.z-macro[smiles]") ?? null;
    const input = (placeholder: string, cell: number, i = 0) => quietValue(rowInput(cells, tr, placeholder, cell, i));
    return {
      row: index + 1,
      handle: macro && macro.id ? macro.id.slice(0, 200) : null,
      smiles: macro ? smilesText(macro.getAttribute("smiles")) : null,
      name: nameOf(cells[3]),
      formula: input("Chemical formula", 4),
      cas: input("CAS No.", 4, 1),
      mw: input("MW", 5),
      eq: input("eq", 1),
      n: input("n", 6),
      grade: input("Grade", 7),
      m: input("m", 8),
      yieldAnalytical: input("analytical", 9),
      yieldIsolated: input("isolated", 10),
      comment: input("Comment", 11),
      lotNo: input("Lot no.", 11, 1),
      hazardCodes: input("Hazard codes (GHS)", 12),
      hStatements: input("Hazard statements", 13),
      pStatements: input("Precautionary statements", 13, 1),
    };
  };

  const reactantsGrid = node("elnReactionReactants");
  if (!reactantsGrid) return null;
  const units = { n: unitOf("reactant_amount_unit"), m: unitOf("reactant_mass_unit"), v: unitOf("reactant_volume_unit") };
  const reactants = grid("elnReactionReactants");
  const reagents = grid("elnReactionReagents");
  const products: PageProduct[] = [];
  rowsOf(node("elnReactionProducts")).forEach((tr, i) => {
    try {
      products.push(product(tr, i));
    } catch {
      // an unreadable row is left out
    }
  });

  const solventUnit = unitOf("solvent_volume_unit");
  const solvents: PageReaction["solvents"] = [];
  for (const tr of rowsOf(node("elnReactionSolvents"))) {
    const cells = Array.from(tr.children);
    const label = cells[0]?.querySelector("span.z-label");
    const name = label ? cleanText(label.textContent) : null;
    const volume = inputValue(cells[1]?.querySelector("input"));
    if (name !== null) solvents.push({ name, volume, unit: solventUnit });
  }
  const fieldInput = (zkId: string): Element | null => {
    const n = node(zkId);
    if (!n) return null;
    return n.matches("input") ? n : n.querySelector("input");
  };
  const solventName = inputValue(fieldInput("solvent"));
  const solventAmount = inputValue(fieldInput("solventAmount"));
  if (solvents.length === 0 && solventName !== null) {
    solvents.push({ name: solventName, volume: solventAmount, unit: solventUnit });
  }
  const temperature = inputValue(fieldInput("temperature"));
  let referenceAmount: PageReaction["referenceAmount"] = null;
  const refNode = node("refAmount");
  if (refNode) {
    const value = inputValue(refNode.matches("input") ? refNode : refNode.querySelector("input"));
    if (value !== null) referenceAmount = { value, unit: selectedText(refNode.querySelector("select")) };
  }

  return {
    readOnly: inputsRead.every((input) => {
      try {
        return input.readOnly === true || input.disabled === true;
      } catch {
        return false;
      }
    }),
    amountsShown: amountsShown(node),
    units,
    reactants,
    reagents,
    solvents,
    temperature,
    referenceAmount,
    concentrationUnit: unitOf("reactant_concentration_unit"),
    productUnits: { n: unitOf("product_amount_unit"), m: unitOf("product_mass_unit") },
    products,
    details: readDetails(widget, node, selectedText),
  };
}

/**
 * The experiment's other fields (see `PageDetails`), by ZK id. None of them
 * counts for `readOnly`. Contact data the page shows next to them (person to
 * notify, phone numbers, building) is never read.
 */
function readDetails(
  widget: (zkId: string) => any,
  node: (zkId: string) => Element | null,
  selectedText: (select: Element | null | undefined) => string | null,
): PageDetails {
  /** The field itself when it is an input / textarea, else the first one inside it. */
  const field = (zkId: string): HTMLInputElement | HTMLTextAreaElement | null => {
    const n = node(zkId);
    if (!n) return null;
    try {
      return (n.matches("input, textarea") ? n : n.querySelector("input, textarea")) as HTMLInputElement | HTMLTextAreaElement | null;
    } catch {
      return null;
    }
  };
  const text = (zkId: string): string | null => {
    try {
      return cleanText(field(zkId)?.value);
    } catch {
      return null;
    }
  };
  const longText = (zkId: string): string | null => {
    try {
      return cleanLongText(field(zkId)?.value);
    } catch {
      return null;
    }
  };
  const select = (zkId: string): string | null => {
    const n = node(zkId);
    if (!n) return null;
    try {
      return selectedText(n.matches("select") ? n : n.querySelector("select"));
    } catch {
      return null;
    }
  };
  const flag = (zkId: string): boolean | null => {
    const n = node(zkId);
    if (!n) return null;
    try {
      const box = (n.matches('input[type="checkbox"]') ? n : n.querySelector('input[type="checkbox"]')) as HTMLInputElement | null;
      return box ? box.checked === true : null;
    } catch {
      return null;
    }
  };
  /** The view-mode rich text (`.z-editarea`) of an hbox, as plain text with line breaks. */
  const richText = (zkId: string): string | null => {
    const n = node(zkId);
    if (!n) return null;
    try {
      // Only the view-mode area: while the text is edited its editor holds HTML source, which is not read.
      return editAreaText(n.matches(".z-editarea") ? n : n.querySelector(".z-editarea"));
    } catch {
      return null;
    }
  };
  const created = (): string | null => {
    try {
      const w = widget("created");
      return w && typeof w.getValue === "function" ? localDateTime(w.getValue()) : null;
    } catch {
      return null;
    }
  };
  const project = (): string | null => {
    const n = node("project");
    if (!n) return null;
    try {
      const shown = n.querySelector("a") ?? n.querySelector("span.z-label");
      const value = cleanText(shown?.textContent);
      if (value === null || /^project:\s*none$/i.test(value)) return null;
      return cleanText(value.replace(/^project:\s*/i, ""));
    } catch {
      return null;
    }
  };
  return {
    title: text("title"),
    carriedOutBy: text("reactionCarriedOutBy"),
    created: created(),
    labJournal: select("lab_journal"),
    project: project(),
    reactionType: select("reaction_type"),
    reactionStatus: select("reaction_status"),
    documentStatus: select("document_status"),
    duration: text("duration"),
    pressure: text("press"),
    pressureUnit: select("press"),
    pressureAtTemperature: text("pressAtTemp"),
    pressureAtTemperatureUnit: select("pressAtTemp"),
    gas: text("gasExperiment"),
    productRetained: flag("retained_product"),
    procedure: richText("realization"),
    observation: richText("observation"),
    theoreticalBackground: richText("theorBackground"),
    safety: {
      overnight: flag("overnight"),
      reflux: flag("reflux"),
      heatingStirring: flag("heatingStirring"),
      vacuumPump: flag("vacPump"),
      cryostat: flag("cryostate"),
      gasPressure: text("gasPress"),
      gasPressureUnit: select("gasPress"),
      room: text("room"),
      hood: text("hood"),
      electricalOther: text("electricalOther"),
      specialRisks: longText("specialRisks"),
      howToQuench: longText("howToQuench"),
      notes: longText("notes"),
    },
  };
}

/**
 * Which amounts radio is selected: `$displayActual` / `$displayTarget`, else
 * the radio group `$displayTargetValues` (its radios labelled "Actual
 * amounts" and "Planned amounts", in that order). Null when it cannot be told.
 */
function amountsShown(node: (zkId: string) => Element | null): PageReaction["amountsShown"] {
  const checked = (zkId: string): boolean | null => {
    const n = node(zkId);
    if (!n) return null;
    const input = (n.matches("input") ? n : n.querySelector('input[type="radio"]')) as HTMLInputElement | null;
    return input ? input.checked === true : null;
  };
  try {
    if (checked("displayActual") === true) return "actual";
    if (checked("displayTarget") === true) return "planned";
    const group = node("displayTargetValues");
    if (!group) return null;
    const radios = Array.from(group.querySelectorAll<HTMLInputElement>('input[type="radio"]'));
    const index = radios.findIndex((r) => r.checked === true);
    if (index < 0) return null;
    const radio = radios[index]!;
    const label = (radio.parentElement?.textContent ?? "").toLowerCase();
    if (label.includes("actual")) return "actual";
    if (label.includes("plan")) return "planned";
    return index === 0 ? "actual" : index === 1 ? "planned" : null;
  } catch {
    return null;
  }
}

/** Installs the bridge listener on `win.document`. Returns an uninstall function (for tests). */
export function installBridge(win: BridgeWindow, options: BridgeOptions = {}): () => void {
  const doc = win.document;
  const timeoutMs = options.timeoutMs ?? BRIDGE_MOLFILE_TIMEOUT_MS;
  try {
    if ((win as any)[INSTALLED]) return () => {};
    Object.defineProperty(win, INSTALLED, { value: true, configurable: true });
  } catch {
    return () => {};
  }

  let chain: Promise<void> = Promise.resolve();

  function respond(response: BridgeResponse): void {
    try {
      doc.dispatchEvent(new win.CustomEvent(BRIDGE_RESPONSE_EVENT, { detail: JSON.stringify(response) }));
    } catch {
      // nothing else to do: never throw into the page
    }
  }

  function fail(id: string, code: BridgeErrorCode, message: string): BridgeResponse {
    return { id, ok: false, code, message };
  }

  async function readMolfile(id: string, domId: string): Promise<BridgeResponse> {
    if (!hasZk(win)) return fail(id, "no_zk", "This frame has no ELN page scripts.");
    const element = doc.getElementById(domId);
    if (!element) return fail(id, "no_widget", "The structure is no longer on the page.");
    let widget: any;
    try {
      widget = win.zk.Widget.$(element);
    } catch {
      widget = null;
    }
    if (!widget || typeof widget.fire !== "function") return fail(id, "no_widget", "The structure is no longer on the page.");

    const cmd0 = win.zAu.cmd0;
    const original: AnyFn = cmd0.download;
    let captured = false;
    let resolveUrl: (url: string | null) => void = () => {};
    const got = new Promise<string | null>((resolve) => {
      resolveUrl = resolve;
    });
    const hook = function (this: unknown, ...args: unknown[]): unknown {
      const url = captured ? null : molfileDownloadUrl(args[0], win.location);
      if (url !== null) {
        captured = true;
        restore();
        resolveUrl(url);
        return undefined;
      }
      // Not ours (e.g. a download the user started): pass it on untouched.
      return original.apply(this, args);
    };
    const restore = (): void => {
      try {
        if (cmd0.download === hook) cmd0.download = original;
      } catch {
        // ignore
      }
    };
    // One time limit for the whole read: the wait for the server's download
    // command and the download itself.
    const timedOut = (): BridgeResponse => fail(id, "timeout", "The ELN server did not send the structure in time.");
    let expired = false;
    let expire: () => void = () => {};
    const expiry = new Promise<null>((resolve) => {
      expire = () => resolve(null);
    });
    let controller: AbortController | null = null;
    try {
      controller = typeof win.AbortController === "function" ? new win.AbortController() : null;
    } catch {
      controller = null;
    }
    const timer = win.setTimeout(() => {
      expired = true;
      resolveUrl(null);
      expire();
      try {
        controller?.abort();
      } catch {
        // ignore
      }
    }, timeoutMs);

    try {
      let url: string | null;
      try {
        cmd0.download = hook;
        widget.fire("onGetMolfile", [null], { toServer: true });
        url = await got;
      } catch (error) {
        return fail(id, "unexpected", errorMessage(error));
      } finally {
        restore();
      }
      if (url === null) return timedOut();

      const download = async (downloadUrl: string): Promise<BridgeResponse> => {
        let text: string;
        try {
          const response = await win.fetch(downloadUrl, {
            credentials: "same-origin",
            mode: "same-origin",
            ...(controller ? { signal: controller.signal } : {}),
          });
          if (!response.ok) return fail(id, "fetch_failed", `The structure download failed (HTTP ${response.status}).`);
          const length = Number(response.headers?.get?.("content-length") ?? NaN);
          if (Number.isFinite(length) && length > MAX_STRUCTURE_CHARS * 4) {
            return fail(id, "too_large", "The structure is too large.");
          }
          text = await response.text();
        } catch (error) {
          if (expired) return timedOut();
          return fail(id, "fetch_failed", `The structure download failed: ${errorMessage(error)}`);
        }
        if (typeof text !== "string" || text.length > MAX_STRUCTURE_CHARS) {
          return fail(id, "too_large", "The structure is too large.");
        }
        return { id, ok: true, kind: "molfile", molfile: text };
      };
      return (await Promise.race([download(url), expiry])) ?? timedOut();
    } finally {
      win.clearTimeout(timer);
    }
  }

  function onRequest(event: Event): void {
    let id = "";
    try {
      const detail = (event as CustomEvent).detail;
      if (typeof detail !== "string" || detail.length > MAX_REQUEST_DETAIL) {
        respond(fail(id, "bad_request", "Unreadable request."));
        return;
      }
      const request = JSON.parse(detail) as unknown;
      if (!request || typeof request !== "object") {
        respond(fail(id, "bad_request", "Unreadable request."));
        return;
      }
      const r = request as { id?: unknown; kind?: unknown; domId?: unknown };
      if (typeof r.id !== "string" || r.id === "" || r.id.length > 200) {
        respond(fail(id, "bad_request", "Unreadable request."));
        return;
      }
      id = r.id;
      if (r.kind === "hello") {
        respond({ id, ok: true, kind: "hello", zk: hasZk(win) });
        return;
      }
      if (r.kind === "molfile" && typeof r.domId === "string" && r.domId !== "" && r.domId.length <= 200) {
        const domId = r.domId;
        const requestId = id;
        // Strictly one at a time.
        chain = chain.then(async () => {
          let response: BridgeResponse;
          try {
            response = await readMolfile(requestId, domId);
          } catch (error) {
            response = fail(requestId, "unexpected", errorMessage(error));
          }
          respond(response);
        });
        return;
      }
      if (r.kind === "reaction") {
        // Read-only and synchronous: it never touches the download hook, so it does not wait for the molfile chain.
        if (!hasWidgetLookup(win)) {
          respond(fail(id, "no_zk", "This frame has no ELN page scripts."));
          return;
        }
        let reaction: PageReaction | null;
        try {
          reaction = readPageReaction(win);
        } catch (error) {
          respond(fail(id, "unexpected", errorMessage(error)));
          return;
        }
        respond(
          reaction === null
            ? fail(id, "no_widget", "No experiment with a reaction is shown in this frame.")
            : { id, ok: true, kind: "reaction", reaction },
        );
        return;
      }
      respond(fail(id, "bad_request", "Unknown request."));
    } catch (error) {
      respond(fail(id, "bad_request", errorMessage(error)));
    }
  }

  doc.addEventListener(BRIDGE_REQUEST_EVENT, onRequest);
  return () => {
    doc.removeEventListener(BRIDGE_REQUEST_EVENT, onRequest);
    try {
      delete (win as any)[INSTALLED];
    } catch {
      // ignore
    }
  };
}
