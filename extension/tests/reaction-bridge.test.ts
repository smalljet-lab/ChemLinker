// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it } from "vitest";
import { createDomBridgeClient, parseBridgeResponse, queueMolfiles } from "../src/content/bridge-client";
import { editAreaText, installBridge, localDateTime, readPageReaction, type BridgeWindow } from "../src/page/bridge";
import {
  BRIDGE_REQUEST_EVENT,
  BRIDGE_RESPONSE_EVENT,
  type BridgeResponse,
  type PageDetails,
  type PageProduct,
  type PageReaction,
} from "../src/shared/bridge";
import { MAX_REACTION_LONG_TEXT } from "../src/shared/protocol";

const here = dirname(fileURLToPath(import.meta.url));
const ORIGIN = "https://sciformation.chemie.unibas.ch";

interface Widgets {
  widgets: Record<string, { uuid: string; html: string }>;
}
interface MoreWidgets extends Widgets {
  created: { year: number; month: number; day: number; hours: number; minutes: number; seconds: number; timezoneOffset: number };
}
interface PageFixture {
  experiments: Record<string, { reaction: PageReaction; molfiles: Record<string, string | null> }>;
}
const widgets = (JSON.parse(readFileSync(join(here, "fixtures", "reaction-widgets-ABC-002.json"), "utf8")) as Widgets).widgets;
const pages = JSON.parse(readFileSync(join(here, "fixtures", "page-reactions.json"), "utf8")) as PageFixture;
// The products grid, its units and the experiment's other fields of the same page.
const more = JSON.parse(readFileSync(join(here, "fixtures", "reaction-widgets-ABC-002-details.json"), "utf8")) as MoreWidgets;

/** What ZK's datebox `getValue()` gives: the getters work, `toISOString()` answers "" (as on the live ELN). */
function zkDate(p: MoreWidgets["created"]): unknown {
  return {
    getFullYear: () => p.year,
    getMonth: () => p.month - 1,
    getDate: () => p.day,
    getHours: () => p.hours,
    getMinutes: () => p.minutes,
    getSeconds: () => p.seconds,
    getTimezoneOffset: () => p.timezoneOffset,
    toISOString: () => "",
  };
}

/** Puts the ELN's widgets of ABC-002 on the page; `zk.Widget.$('$id')` finds them like the ELN's runtime does. */
function elnPage(
  options: { skip?: string[]; edit?: (doc: Document) => void; more?: boolean; extra?: Record<string, { uuid: string; html: string }>; created?: unknown } = {},
): BridgeWindow {
  const all = { ...widgets, ...(options.more ? more.widgets : {}), ...(options.extra ?? {}) };
  const created = "created" in options ? options.created : zkDate(more.created);
  const host = document.createElement("div");
  for (const [zkId, w] of Object.entries(all)) {
    if (options.skip?.includes(zkId)) continue;
    const box = document.createElement("div");
    box.innerHTML = w.html; // test fixture only
    host.append(box);
  }
  document.body.append(host);
  options.edit?.(document);
  const zk = {
    Widget: {
      $: (selector: unknown) => {
        if (typeof selector !== "string" || !selector.startsWith("$")) return null;
        const zkId = selector.slice(1);
        const w = all[zkId];
        if (!w || options.skip?.includes(zkId)) return null;
        return zkId === "created" ? { $n: () => document.getElementById(w.uuid), getValue: () => created } : { $n: () => document.getElementById(w.uuid) };
      },
    },
  };
  return {
    document,
    location: { href: `${ORIGIN}/main`, origin: ORIGIN },
    CustomEvent,
    fetch: (async () => {
      throw new Error("no fetch in this test");
    }) as unknown as BridgeWindow["fetch"],
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (t) => clearTimeout(t),
    zk,
    zAu: { cmd0: { download: () => {} } },
  };
}

const withoutHandles = (r: PageReaction) => {
  const strip = <T extends { handle: string | null }>(rows: T[]) => rows.map(({ handle: _h, ...rest }) => rest);
  return { ...r, reactants: strip(r.reactants), reagents: strip(r.reagents), products: strip(r.products) };
};

/** ABC-002's products grid, as the bridge reads it from reaction-widgets-ABC-002-details.json. */
const PRODUCTS: PageProduct[] = [
  {
    row: 1,
    handle: "eXw9vr41",
    smiles: "C[C@H](NCc1ccc(cc1)-c1ccccc1)c1ccccc1",
    name: "(S)-N-(Biphenyl-4-ylmethyl)-1-phenylethylamine",
    formula: "C21H21N",
    cas: null,
    mw: "287.41",
    eq: "1",
    n: "8.232",
    grade: "95",
    m: "1802",
    yieldAnalytical: null,
    yieldIsolated: "72",
    comment: "white solid",
    lotNo: "L-0001",
    hazardCodes: "GHS07",
    hStatements: "315-319",
    pStatements: "261-280",
  },
  {
    row: 2,
    handle: "eXw9vr51",
    smiles: "OCc1ccc(cc1)-c1ccccc1",
    // No name: the ELN shows the formula in the name cell.
    name: "C13H12O",
    formula: "C13H12O",
    cas: null,
    mw: "184.24",
    eq: "1",
    n: "8.232",
    grade: null,
    m: "78",
    yieldAnalytical: "5",
    yieldIsolated: null,
    comment: null,
    lotNo: null,
    hazardCodes: null,
    hStatements: null,
    pStatements: null,
  },
];

const DETAILS: PageDetails = {
  title: "Reductive amination of ABC-001",
  carriedOutBy: "Alex Example",
  created: "2026-03-05T09:07:02+01:00",
  labJournal: "ABC",
  project: null,
  reactionType: "Chemical reaction",
  reactionStatus: "completed",
  documentStatus: "completed",
  duration: "16",
  pressure: "1.2",
  pressureUnit: "bar",
  pressureAtTemperature: null,
  pressureAtTemperatureUnit: "bar",
  gas: "N2",
  productRetained: true,
  procedure:
    "To a solution of ABC-001 (1.50 g, 8.23 mmol) in EtOH (25 ml) was added (S)-1-phenylethylamine (997 mg, 8.23 mmol).\n" +
    "The mixture was stirred overnight at rt.\nNaBH4 (0.62 g) was then added in portions.",
  observation: "Colourless solution, then a white precipitate.",
  theoreticalBackground: null,
  safety: {
    overnight: true,
    reflux: false,
    heatingStirring: false,
    vacuumPump: false,
    cryostat: false,
    gasPressure: null,
    gasPressureUnit: "bar",
    room: "Lab 101",
    hood: "Hood 3",
    electricalOther: null,
    specialRisks: "Amine is corrosive.\nWork in the hood.",
    howToQuench: "Add water slowly.",
    notes: null,
  },
};

afterEach(() => {
  document.body.replaceChildren();
});

describe("page bridge: reaction", () => {
  it("reads ABC-002 exactly as the live ELN answered (handles aside)", () => {
    const answer = readPageReaction(elnPage());
    expect(answer).not.toBeNull();
    expect(withoutHandles(answer!)).toEqual(withoutHandles(pages.experiments["ABC-002"]!.reaction));
    // Each row's handle is the DOM id of its structure macro, usable for a molfile request.
    for (const row of answer!.reactants) {
      const node = document.getElementById(row.handle!);
      expect(node?.getAttribute("smiles")).toBe(row.smiles);
    }
  });

  it("reads the units, the solvent row, the reference amount and the shown amounts", () => {
    const r = readPageReaction(elnPage())!;
    expect(r.units).toEqual({ n: "mmol", m: "mg", v: "ml" });
    expect(r.solvents).toEqual([{ name: "EtOH - shared stock", volume: "25", unit: "ml" }]);
    expect(r.referenceAmount).toEqual({ value: "8.232", unit: "mmol" });
    expect(r.amountsShown).toBe("actual");
    expect(r.readOnly).toBe(true);
    expect(r.reactants[0]).toMatchObject({ name: "ABC-001", sourceRef: "4110", sourceCode: "ABC-001" });
  });

  it("is not read-only while one amount can be typed in", () => {
    const r = readPageReaction(
      elnPage({
        edit: (doc) => {
          const input = doc.querySelector<HTMLInputElement>(`#${widgets.elnReactionReactants!.uuid} tr.z-row input[placeholder="m"]`)!;
          input.readOnly = false;
        },
      }),
    )!;
    expect(r.readOnly).toBe(false);
  });

  it("tells planned amounts from the radio group", () => {
    const r = readPageReaction(
      elnPage({
        edit: (doc) => {
          const radios = doc.querySelectorAll<HTMLInputElement>(`#${widgets.displayTargetValues!.uuid} input[type="radio"]`);
          radios[0]!.checked = false;
          radios[1]!.checked = true;
        },
      }),
    )!;
    expect(r.amountsShown).toBe("planned");
  });

  it("uses the solvent field when the solvents grid is empty", () => {
    const r = readPageReaction(
      elnPage({
        edit: (doc) => {
          doc.querySelector(`#${widgets.elnReactionSolvents!.uuid} tbody.z-rows`)!.replaceChildren();
        },
      }),
    )!;
    expect(r.solvents).toEqual([{ name: "EtOH - shared stock", volume: "25", unit: "ml" }]);
  });

  it("gives empty values for missing widgets and answers no_widget outside an experiment", () => {
    const r = readPageReaction(elnPage({ skip: ["elnReactionReagents", "refAmount", "reactant_mass_unit", "displayTargetValues"] }))!;
    expect(r.reagents).toEqual([]);
    expect(r.referenceAmount).toBeNull();
    expect(r.units.m).toBeNull();
    expect(r.amountsShown).toBeNull();
    document.body.replaceChildren();
    expect(readPageReaction(elnPage({ skip: ["elnReactionReactants"] }))).toBeNull();
  });

  it("never throws when the ZK lookup itself throws", () => {
    const win = elnPage();
    win.zk.Widget.$ = () => {
      throw new Error("boom");
    };
    expect(readPageReaction(win)).toBeNull();
  });

  it("answers the request event, and the content side reads the answer", async () => {
    const win = elnPage();
    const responses: BridgeResponse[] = [];
    const listener = (e: Event) => responses.push(JSON.parse((e as CustomEvent).detail as string) as BridgeResponse);
    document.addEventListener(BRIDGE_RESPONSE_EVENT, listener);
    const uninstall = installBridge(win);
    try {
      document.dispatchEvent(new CustomEvent(BRIDGE_REQUEST_EVENT, { detail: JSON.stringify({ id: "x1", kind: "reaction" }) }));
      expect(responses).toHaveLength(1);
      expect(responses[0]).toMatchObject({ id: "x1", ok: true, kind: "reaction" });

      const client = queueMolfiles(createDomBridgeClient(document));
      const answer = await client.reaction(1000);
      expect(answer.ok).toBe(true);
      if (answer.ok) expect(withoutHandles(answer.reaction)).toEqual(withoutHandles(pages.experiments["ABC-002"]!.reaction));
      client.dispose();
    } finally {
      uninstall();
      document.removeEventListener(BRIDGE_RESPONSE_EVENT, listener);
    }
  });

  it("answers no_widget when no experiment is shown, no_zk without ZK", () => {
    const responses: BridgeResponse[] = [];
    const listener = (e: Event) => responses.push(JSON.parse((e as CustomEvent).detail as string) as BridgeResponse);
    document.addEventListener(BRIDGE_RESPONSE_EVENT, listener);
    const win = elnPage({ skip: ["elnReactionReactants"] });
    let uninstall = installBridge(win);
    document.dispatchEvent(new CustomEvent(BRIDGE_REQUEST_EVENT, { detail: JSON.stringify({ id: "a", kind: "reaction" }) }));
    uninstall();
    delete win.zk;
    uninstall = installBridge(win);
    document.dispatchEvent(new CustomEvent(BRIDGE_REQUEST_EVENT, { detail: JSON.stringify({ id: "b", kind: "reaction" }) }));
    uninstall();
    document.removeEventListener(BRIDGE_RESPONSE_EVENT, listener);
    expect(responses).toEqual([
      expect.objectContaining({ id: "a", ok: false, code: "no_widget" }),
      expect.objectContaining({ id: "b", ok: false, code: "no_zk" }),
    ]);
  });

  it("the content side refuses a reaction answer of the wrong shape", () => {
    const good = pages.experiments["ABC-002"]!.reaction;
    const full = readPageReaction(elnPage({ more: true }))!;
    const answer = (reaction: unknown) => parseBridgeResponse(JSON.stringify({ id: "a", ok: true, kind: "reaction", reaction }));
    expect(answer(full)).toMatchObject({ kind: "reaction" });
    expect(answer({ ...full, products: [{ ...full.products[0]!, grade: 95 }] })).toBeNull();
    expect(answer({ ...full, products: [{ ...full.products[0]!, row: 0 }] })).toBeNull();
    expect(answer({ ...full, productUnits: null })).toBeNull();
    expect(answer({ ...full, concentrationUnit: 7 })).toBeNull();
    expect(answer({ ...full, details: { ...full.details, productRetained: "yes" } })).toBeNull();
    expect(answer({ ...full, details: { ...full.details, safety: null } })).toBeNull();
    expect(answer({ ...full, details: { ...full.details, procedure: "x".repeat(2 * MAX_REACTION_LONG_TEXT + 1) } })).toBeNull();
    expect(answer({ ...full, details: { ...full.details, procedure: "x\n".repeat(3000) } })).toMatchObject({ kind: "reaction" });
    const { details: _details, ...withoutDetails } = full;
    expect(answer(withoutDetails)).toBeNull();
    expect(answer({ ...full, reactants: [{ ...full.reactants[1]!, container: 5 }] })).toBeNull();
    const { chemicalRef: _ref, ...oldRow } = full.reactants[1]!;
    expect(answer({ ...full, reactants: [oldRow] })).toBeNull();
    expect(parseBridgeResponse(JSON.stringify({ id: "a", ok: true, kind: "reaction", reaction: good }))).toMatchObject({ kind: "reaction" });
    expect(parseBridgeResponse(JSON.stringify({ id: "a", ok: true, kind: "reaction", reaction: { ...good, readOnly: "yes" } }))).toBeNull();
    expect(
      parseBridgeResponse(JSON.stringify({ id: "a", ok: true, kind: "reaction", reaction: { ...good, reactants: [{ row: 1 }] } })),
    ).toBeNull();
    expect(parseBridgeResponse(JSON.stringify({ id: "a", ok: true, kind: "reaction", reaction: null }))).toBeNull();
  });
});

describe("page bridge: products and the experiment's other fields", () => {
  it("reads the products grid, its units, the extra columns and the other fields of ABC-002", () => {
    const r = readPageReaction(elnPage({ more: true }))!;
    const base = pages.experiments["ABC-002"]!.reaction;
    expect(withoutHandles(r)).toEqual(
      withoutHandles({ ...base, concentrationUnit: "%", productUnits: { n: "mmol", m: "mg" }, products: PRODUCTS, details: DETAILS }),
    );
    expect(r.products.map((p) => p.handle)).toEqual(["eXw9vr41", "eXw9vr51"]);
    for (const p of r.products) expect(document.getElementById(p.handle!)?.getAttribute("smiles")).toBe(p.smiles);
    // The displayed values, not the longer ones of the inputs' titles.
    const isolated = document.querySelector<HTMLInputElement>(`#${more.widgets.elnReactionProducts!.uuid} input[placeholder="isolated"]`)!;
    expect(isolated.title).toBe("72.3456");
  });

  it("reads each reactant's extra columns and the container line of its name cell", () => {
    const r = readPageReaction(elnPage())!;
    expect(r.reactants[1]).toMatchObject({
      mw: "121.18",
      concentration: "98",
      density: "0.952",
      comment: "freshly distilled",
      remaining: "92",
      hazardCodes: "GHS07,GHS05",
      hStatements: "302-312-314",
      container: "25 ml / 18.4 ml - Lab 101, shelf B2",
      containerCode: "10000042",
      chemicalRef: "3021",
      sourceRef: null,
    });
    // A product of another experiment: no chemical, no container.
    expect(r.reactants[0]).toMatchObject({ mw: "182.22", container: null, containerCode: null, chemicalRef: null, sourceRef: "4110" });
  });

  it("reads a long SMILES whole, never clipped (null when over the long-text limit)", () => {
    const long = `${"C".repeat(3000)}O`;
    const r = readPageReaction(
      elnPage({
        more: true,
        edit: (doc) => {
          doc.querySelector(`#${more.widgets.elnReactionProducts!.uuid} div.z-macro[smiles]`)!.setAttribute("smiles", long);
          doc.querySelector(`#${widgets.elnReactionReactants!.uuid} div.z-macro[smiles]`)!.setAttribute("smiles", "C".repeat(MAX_REACTION_LONG_TEXT + 1));
        },
      }),
    )!;
    expect(r.products[0]!.smiles).toBe(long);
    expect(r.reactants[0]!.smiles).toBeNull();
    expect(parseBridgeResponse(JSON.stringify({ id: "a", ok: true, kind: "reaction", reaction: r }))).toMatchObject({ kind: "reaction" });
  });

  it("reads the gas pressure with its unit", () => {
    const r = readPageReaction(
      elnPage({
        more: true,
        edit: (doc) => {
          doc.getElementById(more.widgets.gasPress!.uuid)!.querySelector("input")!.value = "0.5";
        },
      }),
    )!;
    expect(r.details.safety).toMatchObject({ gasPressure: "0.5", gasPressureUnit: "bar" });
  });

  it("finds an input by its cell when the placeholder is not there", () => {
    const r = readPageReaction(
      elnPage({
        more: true,
        edit: (doc) => {
          for (const input of doc.querySelectorAll(`#${more.widgets.elnReactionProducts!.uuid} input[placeholder="Grade"]`)) {
            input.removeAttribute("placeholder");
          }
          doc.querySelector(`#${widgets.elnReactionReactants!.uuid} input[placeholder="Rem. (%)"]`)!.removeAttribute("placeholder");
        },
      }),
    )!;
    expect(r.products[0]!.grade).toBe("95");
    expect(r.reactants[0]!.remaining).toBeNull();
    expect(r.reactants[1]!.remaining).toBe("92");
  });

  it("stays read-only in view mode: the writable hazard-codes input and the disabled checkboxes do not count", () => {
    const win = elnPage({ more: true });
    const hazard = document.querySelector<HTMLInputElement>(`#${widgets.elnReactionReactants!.uuid} input[placeholder="Hazard codes (GHS)"]`)!;
    expect(hazard.readOnly).toBe(false);
    const box = document.querySelector<HTMLInputElement>(`#${more.widgets.overnight!.uuid} input[type="checkbox"]`)!;
    expect(box.readOnly).toBe(false);
    expect(box.disabled).toBe(true);
    expect(readPageReaction(win)!.readOnly).toBe(true);
    // A writable field of the details does not count either.
    document.getElementById(more.widgets.title!.uuid)!.removeAttribute("readonly");
    expect(readPageReaction(win)!.readOnly).toBe(true);
    // An amount still does.
    document.querySelector<HTMLInputElement>(`#${widgets.elnReactionReactants!.uuid} tr.z-row input[placeholder="m"]`)!.readOnly = false;
    expect(readPageReaction(win)!.readOnly).toBe(false);
  });

  it("writes the created date as local time with its offset, from the datebox's getters", () => {
    const at = (timezoneOffset: number) => zkDate({ ...more.created, timezoneOffset });
    expect(localDateTime(at(-60))).toBe("2026-03-05T09:07:02+01:00");
    expect(localDateTime(at(0))).toBe("2026-03-05T09:07:02+00:00");
    expect(localDateTime(at(300))).toBe("2026-03-05T09:07:02-05:00");
    expect(localDateTime(at(-330))).toBe("2026-03-05T09:07:02+05:30");
    expect(localDateTime(at(210))).toBe("2026-03-05T09:07:02-03:30");
    expect(localDateTime({ ...(at(0) as object), getFullYear: () => NaN })).toBeNull();
    expect(localDateTime(new Date(Number.NaN))).toBeNull();
    for (const value of [null, undefined, "2026-03-05", 5, {}]) expect(localDateTime(value)).toBeNull();
    const date = new Date(2026, 0, 31, 23, 59, 58);
    expect(localDateTime(date)!.startsWith("2026-01-31T23:59:58")).toBe(true);
    expect(readPageReaction(elnPage({ more: true, created: at(300) }))!.details.created).toBe("2026-03-05T09:07:02-05:00");
    expect(readPageReaction(elnPage({ more: true, created: null }))!.details.created).toBeNull();
  });

  it("turns the ELN's rich text into lines", () => {
    const area = (html: string) => {
      const span = document.createElement("span");
      span.innerHTML = html; // test only
      return editAreaText(span);
    };
    expect(area("<p>a</p><p>b<br>c</p>")).toBe("a\nb\nc");
    expect(area("<p>  two   words\n here </p><p></p><p>x</p>")).toBe("two words here\nx");
    expect(area("<div><ul><li>one</li><li>two</li></ul></div>tail")).toBe("one\ntwo\ntail");
    expect(area("<p>a</p><p><br></p><p>b</p>")).toBe("a\n\nb");
    expect(area("<p>x<script>alert(1)</script></p>")).toBe("x");
    expect(area("")).toBeNull();
    expect(area("<p> </p>")).toBeNull();
    expect(area(`<p>${"y".repeat(MAX_REACTION_LONG_TEXT + 10)}</p>`)!.length).toBe(MAX_REACTION_LONG_TEXT);
    expect(editAreaText(null)).toBeNull();
  });

  it("reads the project's name, none for \"Project: none\"", () => {
    const r = readPageReaction(
      elnPage({
        more: true,
        edit: (doc) => {
          doc.getElementById(more.widgets.project!.uuid)!.querySelector("a")!.textContent = "Project: Catalysis 2026";
        },
      }),
    )!;
    expect(r.details.project).toBe("Catalysis 2026");
  });

  it("never reads contact data", () => {
    const input = (uuid: string, value: string) => ({ uuid, html: `<input id="${uuid}" class="z-textbox z-textbox-readonly" value="${value}" type="text" readonly="readonly">` });
    const r = readPageReaction(
      elnPage({
        more: true,
        extra: {
          notifyPerson: input("cOn1", "contact-marker-1"),
          phone: input("cOn2", "contact-marker-2"),
          mobilePhone: input("cOn3", "contact-marker-3"),
          building: input("cOn4", "contact-marker-4"),
        },
      }),
    )!;
    expect(JSON.stringify(r)).not.toContain("contact-marker");
    expect(Object.keys(r.details).sort()).toEqual(Object.keys(DETAILS).sort());
  });

  it("gives null for every missing widget and never throws", () => {
    const ids = Object.keys(more.widgets);
    const r = readPageReaction(elnPage({ more: true, skip: ids }))!;
    expect(r.products).toEqual([]);
    expect(r.productUnits).toEqual({ n: null, m: null });
    expect(r.concentrationUnit).toBeNull();
    expect(r.details).toEqual(pages.experiments["ABC-002"]!.reaction.details);
    const win = elnPage({ more: true });
    const lookup = win.zk.Widget.$;
    win.zk.Widget.$ = (selector: unknown) => {
      if (selector === "$created") return { getValue: () => { throw new Error("boom"); } };
      if (selector === "$realization") throw new Error("boom");
      return lookup(selector);
    };
    const partial = readPageReaction(win)!;
    expect(partial.details.created).toBeNull();
    expect(partial.details.procedure).toBeNull();
    expect(partial.details.observation).toBe(DETAILS.observation);
  });
});
