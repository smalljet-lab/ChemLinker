// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { HOST_TAG, mountPanel, type PanelHandle } from "../src/content/ui/panel";
import type { SourceState } from "../src/shared/adapter";
import { SITE_ORIGIN, type AnalyzeResult, type PublicationState, type SetPublicationParams } from "../src/shared/protocol";
import { FakeClient, StaticSource, analyzeResult, batch, experiment, flush, manualTimers, product } from "./helpers";
import { completePublicationState, fullPublicationData, publicationState } from "./publication-fixtures";

const ID = "EX0001_01_001";
const URL_9 = `${SITE_ORIGIN}/x?pk=9`;
const holder = { id: "EX0001_01_002", experiment_ref: "9", experiment_code: "ABC-009", experiment_url: URL_9 };

let handles: PanelHandle[] = [];
afterEach(() => {
  for (const h of handles) h.destroy();
  handles = [];
  document.documentElement.querySelectorAll(HOST_TAG).forEach((n) => n.remove());
});

function siteState(): SourceState {
  return { kind: "ready", experiment: experiment({ url: null }), products: [product({ productIndex: 1, label: "Product 1", changeToken: "k1" })] };
}

function registered(): AnalyzeResult {
  return analyzeResult({
    status: "registered_here",
    id: ID,
    core_stereo_id: "EX0001_01",
    batches: [batch({ full_id: ID, batch_no: 1, experiment_ref: "4125", experiment_code: "ABC-001", product_index: 1, yield: null })],
  });
}

interface Ctx {
  client: FakeClient;
  timers: ReturnType<typeof manualTimers>;
  handle: PanelHandle;
  root: ShadowRoot;
}

function mount(): Ctx {
  const client = new FakeClient();
  const timers = manualTimers();
  const source = new StaticSource(siteState(), { autoLookup: true, confirmBeforeCreate: false });
  const handle = mountPanel({ doc: document, source, client, schedule: timers.schedule });
  handles.push(handle);
  handle.open();
  return { client, timers, handle, root: handle.root };
}

/** A panel whose product has an ID and whose publication state was answered. */
async function ready(state: PublicationState = publicationState()): Promise<Ctx> {
  const ctx = await lookedUp();
  ctx.client.last("publication").resolve({ ok: true, result: state });
  await flush();
  return ctx;
}

async function lookedUp(result: AnalyzeResult = registered()): Promise<Ctx> {
  const ctx = mount();
  ctx.timers.run();
  ctx.client.last("analyze").resolve({ ok: true, result });
  await flush();
  return ctx;
}

const q = <T extends HTMLElement = HTMLElement>(root: ShadowRoot, key: string): T => {
  const node = root.querySelector<T>(`[data-key="pub-${key}"]`);
  if (!node) throw new Error(`no control pub-${key}`);
  return node;
};
const has = (root: ShadowRoot, key: string): boolean => root.querySelector(`[data-key="pub-${key}"]`) !== null;
const text = (root: ShadowRoot, selector: string): string => root.querySelector(selector)?.textContent ?? "";

/** Types into a text control the way a user does: focus, value, caret, input event. */
function type(root: ShadowRoot, key: string, value: string, caret = value.length, focus = true): void {
  const input = q<HTMLInputElement | HTMLTextAreaElement>(root, key);
  if (focus) input.focus();
  input.value = value;
  input.setSelectionRange(caret, caret);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

function choose(root: ShadowRoot, key: string, value: string): void {
  const select = q<HTMLSelectElement>(root, key);
  select.value = value;
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

function click(root: ShadowRoot, key: string): void {
  q(root, key).click();
}

function tickBox(root: ShadowRoot): HTMLInputElement {
  return q<HTMLInputElement>(root, "tick");
}

async function ticked(state: PublicationState = completePublicationState({ data: null, status: publicationState().status })): Promise<Ctx> {
  const ctx = await ready(publicationState());
  tickBox(ctx.root).checked = true;
  tickBox(ctx.root).dispatchEvent(new Event("change", { bubbles: true }));
  ctx.client.last("set_publication").resolve({ ok: true, result: { ...state, changed: true } });
  await flush();
  return ctx;
}

const sent = (ctx: Ctx): SetPublicationParams[] => ctx.client.callsOf("set_publication").map((c) => c.params as SetPublicationParams);

describe("the for_publi tick", () => {
  it("is not shown on a card without a batch", async () => {
    const ctx = await lookedUp(analyzeResult({ status: "new" }));
    expect(has(ctx.root, "tick")).toBe(false);
    expect(ctx.client.callsOf("publication")).toHaveLength(0);
  });

  it("is shown with the exact label for_publi on a card with a batch, disabled while loading", async () => {
    const ctx = await lookedUp();
    expect(ctx.client.callsOf("publication")).toHaveLength(1);
    expect(ctx.client.last("publication").params).toEqual({ id: ID });
    expect(tickBox(ctx.root).disabled).toBe(true);
    expect(tickBox(ctx.root).closest("label")!.textContent).toBe("for_publi");
    expect(text(ctx.root, ".pub")).toContain("Loading");
    ctx.client.last("publication").resolve({ ok: true, result: publicationState() });
    await flush();
    expect(tickBox(ctx.root).disabled).toBe(false);
    expect(tickBox(ctx.root).checked).toBe(false);
    expect(has(ctx.root, "hrms-method")).toBe(false);
  });

  it("loads once per batch ID, however often the card is drawn", async () => {
    const ctx = await ready();
    ctx.handle.root.querySelector<HTMLElement>(".launcher");
    ctx.timers.run();
    tickBox(ctx.root).focus();
    expect(ctx.client.callsOf("publication")).toHaveLength(1);
  });

  it("is disabled and greyed with a note and link when another batch of the variant is for publication", async () => {
    const ctx = await ready(publicationState({ holder }));
    expect(tickBox(ctx.root).disabled).toBe(true);
    expect(ctx.root.querySelector(".pub-tickrow")!.classList.contains("pub-grey")).toBe(true);
    const note = ctx.root.querySelector(".pub-holder")!;
    expect(note.textContent).toBe("Already for publication: EX0001_01_002 (ABC-009)");
    const link = note.querySelector("a")!;
    expect(link.textContent).toBe("ABC-009");
    expect(link.getAttribute("href")).toBe(URL_9);
    expect(link.getAttribute("target")).toBe("_blank");
  });

  it("is disabled for a retired batch", async () => {
    const ctx = await ready(publicationState({ retired: true }));
    expect(tickBox(ctx.root).disabled).toBe(true);
    expect(text(ctx.root, ".pub")).toContain("retired");
    expect(has(ctx.root, "hrms-method")).toBe(false);
  });

  it("shows a load error with Retry", async () => {
    const ctx = await lookedUp();
    ctx.client.last("publication").resolve({ ok: false, error: { code: "host_timeout", message: "No answer." } });
    await flush();
    expect(tickBox(ctx.root).disabled).toBe(true);
    expect(text(ctx.root, ".pub")).toContain("No answer.");
    click(ctx.root, "retry");
    expect(ctx.client.callsOf("publication")).toHaveLength(2);
  });

  it("ticking sends selected true with data null and shows the form", async () => {
    const ctx = await ready();
    tickBox(ctx.root).checked = true;
    tickBox(ctx.root).dispatchEvent(new Event("change", { bubbles: true }));
    expect(sent(ctx)).toEqual([{ id: ID, selected: true, data: null }]);
    expect(tickBox(ctx.root).checked).toBe(true);
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...publicationState({ selected: true }), changed: true } });
    await flush();
    expect(tickBox(ctx.root).checked).toBe(true);
    expect(has(ctx.root, "hrms-method")).toBe(true);
  });

  it("unticking sends selected false with data null, hides the form and says the data is kept", async () => {
    const ctx = await ready(completePublicationState());
    expect(has(ctx.root, "hrms-method")).toBe(true);
    tickBox(ctx.root).checked = false;
    tickBox(ctx.root).dispatchEvent(new Event("change", { bubbles: true }));
    expect(sent(ctx)).toEqual([{ id: ID, selected: false, data: null }]);
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...completePublicationState({ selected: false }), changed: true } });
    await flush();
    expect(has(ctx.root, "hrms-method")).toBe(false);
    expect(text(ctx.root, ".pub-kept")).toBe("Data kept");
    expect(tickBox(ctx.root).checked).toBe(false);
  });

  it("publication_taken shows the holder and unticks again", async () => {
    const ctx = await ready();
    tickBox(ctx.root).checked = true;
    tickBox(ctx.root).dispatchEvent(new Event("change", { bubbles: true }));
    ctx.client.last("set_publication").resolve({ ok: false, error: { code: "publication_taken", message: "taken", holder } });
    await flush();
    expect(tickBox(ctx.root).checked).toBe(false);
    expect(text(ctx.root, ".pub-holder")).toBe("Already for publication: EX0001_01_002 (ABC-009)");
    expect(ctx.root.querySelector(".pub-holder a")!.getAttribute("href")).toBe(URL_9);
    expect(ctx.client.callsOf("publication")).toHaveLength(2);
    ctx.client.last("publication").resolve({ ok: true, result: publicationState({ holder }) });
    await flush();
    expect(tickBox(ctx.root).disabled).toBe(true);
    expect(has(ctx.root, "hrms-method")).toBe(false);
  });

  it("another failure of the tick is shown as an error", async () => {
    const ctx = await ready();
    tickBox(ctx.root).checked = true;
    tickBox(ctx.root).dispatchEvent(new Event("change", { bubbles: true }));
    ctx.client.last("set_publication").resolve({ ok: false, error: { code: "storage_error", message: "The database is locked." } });
    await flush();
    expect(tickBox(ctx.root).checked).toBe(false);
    expect(text(ctx.root, ".pub .banner.error")).toContain("The database is locked.");
  });
});

describe("the form", () => {
  it("has HRMS, Rf, IR, rotation, appearance and melting point controls", async () => {
    const ctx = await ticked();
    for (const key of [
      "hrms-method", "hrms-ion", "hrms-found", "rf-value", "rf-solvent-0", "rf-ratio-0", "rf-add", "ir",
      "rot-value", "rot-temp", "rot-conc", "rot-solvent", "app-state", "app-color", "mp-from", "mp-to", "mp-dec",
    ]) {
      expect(has(ctx.root, key), key).toBe(true);
    }
    expect(q<HTMLTextAreaElement>(ctx.root, "ir").placeholder).toContain("2957, 1601, 1462, 1363");
    const keys = Array.from(ctx.root.querySelectorAll("[data-key]")).map((n) => (n as HTMLElement).dataset.key);
    expect(new Set(keys).size).toBe(keys.length);
  });

  it("offers the methods and, in two groups, five positive and five negative ions", async () => {
    const ctx = await ticked();
    const method = q<HTMLSelectElement>(ctx.root, "hrms-method");
    expect(Array.from(method.options).map((o) => o.value)).toEqual(["", "ESI", "APCI", "EI"]);
    const groups = Array.from(q<HTMLSelectElement>(ctx.root, "hrms-ion").querySelectorAll("optgroup"));
    expect(groups.map((g) => g.label)).toEqual(["Positive", "Negative"]);
    expect(groups.map((g) => g.querySelectorAll("option").length)).toEqual([5, 5]);
    expect(groups[0]!.querySelector("option")!.textContent).toBe("[M+H]+");
  });

  it("choosing a method preselects its ion when none is chosen", async () => {
    const ctx = await ticked();
    choose(ctx.root, "hrms-method", "EI");
    expect(q<HTMLSelectElement>(ctx.root, "hrms-ion").value).toBe("M+.");
    expect(q<HTMLSelectElement>(ctx.root, "hrms-method").value).toBe("EI");
    choose(ctx.root, "hrms-ion", "M+Na");
    choose(ctx.root, "hrms-method", "ESI");
    expect(q<HTMLSelectElement>(ctx.root, "hrms-ion").value).toBe("M+Na");
  });

  it("shows M, the calculated ion and the deviation of the found value", async () => {
    const ctx = await ticked();
    expect(text(ctx.root, ".pub-m")).toBe("M: C8H11N");
    expect(ctx.root.querySelector(".pub-ion")).toBeNull();
    choose(ctx.root, "hrms-method", "ESI");
    expect(text(ctx.root, ".pub-ion")).toBe("C8H12N+ · calcd 122.0964");
    expect(ctx.root.querySelector(".pub-ppm")).toBeNull();
    type(ctx.root, "hrms-found", "122,0965");
    expect(text(ctx.root, ".pub-ppm")).toBe("Δ +1.0 ppm");
    choose(ctx.root, "hrms-ion", "M-H");
    expect(text(ctx.root, ".pub-ion")).toContain("C8H10N−");
  });

  it("says the calculated mass is not available, and why", async () => {
    const none = await ticked(completePublicationState({ neutral: null, data: null }));
    choose(none.root, "hrms-method", "ESI");
    expect(text(none.root, ".pub-nocalc")).toBe("Calculated mass not available");
    expect(none.root.querySelector(".pub-m")).toBeNull();
    const charged = await ticked(
      completePublicationState({ data: null, neutral: { formula: "C8H12N", monoisotopic_mass: 122.1, charge: 1, fragments: 1 } }),
    );
    choose(charged.root, "hrms-method", "ESI");
    expect(text(charged.root, ".pub-nocalc")).toBe("Calculated mass not available (charged structure)");
  });

  it("notes a salt", async () => {
    const ctx = await ticked(completePublicationState({ data: null, neutral: { formula: "C8H11N", monoisotopic_mass: 121.0891, charge: 0, fragments: 2 } }));
    expect(text(ctx.root, ".pub-salt")).toBe("largest fragment only (salt)");
  });

  it("the optical rotation is editable for a chiral compound and its temperature starts at 20", async () => {
    const ctx = await ticked();
    expect(q<HTMLInputElement>(ctx.root, "rot-value").disabled).toBe(false);
    expect(q<HTMLInputElement>(ctx.root, "rot-temp").value).toBe("20");
    expect(ctx.root.querySelector(".pub-rotation")!.classList.contains("pub-grey")).toBe(false);
    expect(ctx.root.querySelectorAll("#" + ctx.root.querySelector(".pub-rotation datalist")!.id + " option").length).toBeGreaterThan(5);
  });

  it.each([
    ["achiral", "compound achiral"],
    ["racemic", "racemic"],
    ["undefined", "stereo undefined"],
  ] as const)("the optical rotation of a %s compound is greyed, disabled and says why", async (status, label) => {
    const ctx = await ready(completePublicationState({ data: null, optical: { status, label } }));
    const group = ctx.root.querySelector(".pub-rotation")!;
    expect(group.classList.contains("pub-grey")).toBe(true);
    expect(group.querySelector(".pub-optical")!.textContent).toBe(label);
    for (const key of ["rot-value", "rot-temp", "rot-conc", "rot-solvent"]) expect(q<HTMLInputElement>(ctx.root, key).disabled).toBe(true);
    expect(q<HTMLInputElement>(ctx.root, "rot-temp").value).toBe("");
  });

  it("hints that the melting point is not required for some states but keeps the inputs", async () => {
    const ctx = await ticked();
    expect(ctx.root.querySelector(".pub-mp-hint")).toBeNull();
    choose(ctx.root, "app-state", "oil");
    expect(text(ctx.root, ".pub-mp-hint")).toBe("not required for oil");
    expect(q<HTMLInputElement>(ctx.root, "mp-from").disabled).toBe(false);
    choose(ctx.root, "app-state", "powder");
    expect(ctx.root.querySelector(".pub-mp-hint")).toBeNull();
    expect(Array.from(q<HTMLSelectElement>(ctx.root, "app-state").options)[0]!.value).toBe("");
    expect(q<HTMLSelectElement>(ctx.root, "app-color").options.length).toBe(16);
  });

  it("the eluent table adds up to three rows, removes rows and previews the eluent", async () => {
    const ctx = await ticked();
    expect(has(ctx.root, "rf-solvent-1")).toBe(false);
    type(ctx.root, "rf-solvent-0", "hexane");
    type(ctx.root, "rf-ratio-0", "4");
    click(ctx.root, "rf-add");
    type(ctx.root, "rf-solvent-1", "EtOAc");
    type(ctx.root, "rf-ratio-1", "1");
    expect(text(ctx.root, ".pub-eluent-preview")).toBe("Eluent: hexane/EtOAc 4:1");
    click(ctx.root, "rf-add");
    expect(has(ctx.root, "rf-solvent-2")).toBe(true);
    expect(has(ctx.root, "rf-add")).toBe(false);
    click(ctx.root, "rf-remove-0");
    expect(q<HTMLInputElement>(ctx.root, "rf-solvent-0").value).toBe("EtOAc");
    expect(has(ctx.root, "rf-solvent-2")).toBe(false);
    expect(has(ctx.root, "rf-add")).toBe(true);
    expect(q<HTMLInputElement>(ctx.root, "rf-solvent-0").getAttribute("list")).not.toBeNull();
  });

  it("shows stored data in the form", async () => {
    const ctx = await ready(completePublicationState());
    expect(q<HTMLSelectElement>(ctx.root, "hrms-method").value).toBe("ESI");
    expect(q<HTMLInputElement>(ctx.root, "hrms-found").value).toBe("122.0965");
    expect(q<HTMLInputElement>(ctx.root, "rf-solvent-1").value).toBe("EtOAc");
    expect(q<HTMLInputElement>(ctx.root, "rot-value").value).toBe("-12.3");
    expect(q<HTMLSelectElement>(ctx.root, "app-state").value).toBe("crystalline solid");
    expect(q<HTMLInputElement>(ctx.root, "mp-to").value).toBe("125");
  });
});

describe("status", () => {
  it("lists what is missing in red words, with a mark per group", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    const status = ctx.root.querySelector(".pub-status")!;
    expect(status.classList.contains("incomplete")).toBe(true);
    expect(status.textContent).toBe(
      "Missing: HRMS method, HRMS ion type, HRMS found m/z, Rf value, Rf eluent, IR peaks, Optical rotation value, " +
        "Optical rotation temperature, Optical rotation concentration, Optical rotation solvent, Physical state, Color, Melting point",
    );
    const marks = Array.from(ctx.root.querySelectorAll(".pub-mark")).map((m) => m.textContent);
    expect(marks).toEqual(["✗", "✗", "✗", "✗", "✗", "✗"]);
    expect(ctx.root.querySelector(".pub-mark")!.getAttribute("aria-label")).toBe("HRMS: missing");
  });

  it("says when the data is complete and marks groups ok or not required", async () => {
    const state = completePublicationState();
    state.status.groups.rotation = "not_required";
    state.optical = { status: "achiral", label: "compound achiral" };
    const ctx = await ready(state);
    const status = ctx.root.querySelector(".pub-status")!;
    expect(status.classList.contains("complete")).toBe(true);
    expect(status.textContent).toBe("Complete for publication");
    const marks = Array.from(ctx.root.querySelectorAll(".pub-mark")).map((m) => m.textContent);
    expect(marks).toEqual(["✓", "✓", "✓", "n/a", "✓", "✓"]);
  });

  it("is replaced by the host's new status after a save", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    type(ctx.root, "ir", "1601");
    ctx.timers.run();
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...completePublicationState(), changed: true } });
    await flush();
    expect(text(ctx.root, ".pub-status")).toBe("Complete for publication");
    expect(text(ctx.root, ".pub-save")).toBe("Saved");
  });
});

describe("autosave", () => {
  it("sends the whole data object after the debounce, and shows Saving then Saved", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    type(ctx.root, "rf-value", "0,35");
    type(ctx.root, "ir", "2957, 1601", 10, false);
    expect(ctx.client.callsOf("set_publication")).toHaveLength(0);
    expect(text(ctx.root, ".pub-save")).toBe("Not saved yet");
    ctx.timers.run();
    expect(sent(ctx)).toHaveLength(1);
    expect(sent(ctx)[0]).toEqual({
      id: ID,
      selected: true,
      data: {
        hrms: { method: null, ion: null, found: null },
        rf: { value: 0.35, eluent: [] },
        ir: "2957, 1601",
        rotation: { value: null, temperature: 20, concentration: null, solvent: null },
        appearance: { state: null, color: null },
        melting_point: { from: null, to: null, decomposes: false },
      },
    });
    expect(text(ctx.root, ".pub-save")).toBe("Saving…");
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...publicationState({ selected: true, data: fullPublicationData() }), changed: true } });
    await flush();
    expect(text(ctx.root, ".pub-save")).toBe("Saved");
  });

  it("sends at once when a select or box changes, and when a field loses focus", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    choose(ctx.root, "app-state", "oil");
    expect(sent(ctx)).toHaveLength(1);
    expect(sent(ctx)[0]!.data!.appearance.state).toBe("oil");
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...publicationState({ selected: true }), changed: true } });
    await flush();
    q<HTMLInputElement>(ctx.root, "mp-dec").checked = true;
    q(ctx.root, "mp-dec").dispatchEvent(new Event("change", { bubbles: true }));
    expect(sent(ctx)).toHaveLength(2);
    expect(sent(ctx)[1]!.data!.melting_point.decomposes).toBe(true);
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...publicationState({ selected: true }), changed: true } });
    await flush();
    type(ctx.root, "ir", "1601");
    q(ctx.root, "ir").dispatchEvent(new Event("blur"));
    // Leaving a text field saves one tick later (see the next test).
    expect(sent(ctx)).toHaveLength(2);
    await new Promise((r) => setTimeout(r, 0));
    expect(sent(ctx)).toHaveLength(3);
  });

  it("moving to the next field keeps it focused through the save it starts, and keeps what is typed there", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    type(ctx.root, "rot-value", "-12.3");
    // Tab / click to the next field: blur (and change) of the old one, then focus moves.
    q(ctx.root, "rot-value").dispatchEvent(new Event("change", { bubbles: true }));
    q(ctx.root, "rot-conc").focus();
    expect(sent(ctx)).toHaveLength(0);
    await new Promise((r) => setTimeout(r, 0));
    expect(sent(ctx)).toHaveLength(1);
    // The save re-rendered the card ("Saving…"): the new field is still the focused one.
    expect((ctx.root.activeElement as HTMLElement | null)?.dataset.key).toBe("pub-rot-conc");
    type(ctx.root, "rot-conc", "1", 1, false);
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...publicationState({ selected: true }), changed: true } });
    await flush();
    expect(q<HTMLInputElement>(ctx.root, "rot-conc").value).toBe("1");
    expect((ctx.root.activeElement as HTMLElement | null)?.dataset.key).toBe("pub-rot-conc");
  });

  it("never has two requests in flight for the card; the latest edit is sent after the answer", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    type(ctx.root, "ir", "a");
    ctx.timers.run();
    type(ctx.root, "ir", "ab");
    ctx.timers.run();
    expect(sent(ctx)).toHaveLength(1);
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...publicationState({ selected: true }), changed: true } });
    await flush();
    expect(sent(ctx)).toHaveLength(2);
    expect(sent(ctx)[1]!.data!.ir).toBe("ab");
    expect(q<HTMLTextAreaElement>(ctx.root, "ir").value).toBe("ab");
  });

  it("an invalid number is marked and nothing is sent until it is fixed", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    type(ctx.root, "rf-value", "1,5");
    q(ctx.root, "rf-value").dispatchEvent(new Event("change", { bubbles: true }));
    ctx.timers.run();
    expect(sent(ctx)).toHaveLength(0);
    const input = q<HTMLInputElement>(ctx.root, "rf-value");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(input.classList.contains("invalid")).toBe(true);
    expect(input.closest("label")!.querySelector(".pub-error")!.textContent).toBe("Between 0 and 1");
    expect(text(ctx.root, ".pub-save")).toBe("Not saved: fix the marked fields");
    type(ctx.root, "rf-value", "0,5");
    expect(ctx.root.querySelector(".pub-error")).toBeNull();
    ctx.timers.run();
    expect(sent(ctx)).toHaveLength(1);
    expect(sent(ctx)[0]!.data!.rf.value).toBe(0.5);
  });

  it("shows a failed save as an error, keeps the typed text and does not retry by itself", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    type(ctx.root, "ir", "1601");
    ctx.timers.run();
    ctx.client.last("set_publication").resolve({ ok: false, error: { code: "bad_request", message: "Rf must be between 0 and 1." } });
    await flush();
    expect(text(ctx.root, ".pub .banner.error")).toContain("Rf must be between 0 and 1.");
    expect(q<HTMLTextAreaElement>(ctx.root, "ir").value).toBe("1601");
    ctx.timers.run();
    expect(sent(ctx)).toHaveLength(1);
  });

  it("an answer does not clobber what was typed meanwhile", async () => {
    const ctx = await ready(publicationState({ selected: true }));
    type(ctx.root, "rf-value", "0.3");
    ctx.timers.run();
    type(ctx.root, "rf-value", "0.35");
    ctx.client.last("set_publication").resolve({ ok: true, result: { ...completePublicationState(), changed: true } });
    await flush();
    expect(q<HTMLInputElement>(ctx.root, "rf-value").value).toBe("0.35");
    ctx.timers.run();
    expect(sent(ctx)).toHaveLength(2);
    expect(sent(ctx)[1]!.data!.rf.value).toBe(0.35);
  });
});

describe("focus and caret survive the re-render of the card", () => {
  const active = (ctx: Ctx): HTMLElement | null => ctx.root.activeElement as HTMLElement | null;

  it("keeps the focus and the caret of a text box while typing in the middle", async () => {
    const ctx = await ticked();
    type(ctx.root, "hrms-found", "122.10", 3);
    const input = q<HTMLInputElement>(ctx.root, "hrms-found");
    expect(active(ctx)).toBe(input);
    expect(input.value).toBe("122.10");
    expect([input.selectionStart, input.selectionEnd]).toEqual([3, 3]);
    // typing again goes into the NEW element: nothing was lost between renders
    type(ctx.root, "hrms-found", "122.4300", 4);
    expect(active(ctx)).toBe(q(ctx.root, "hrms-found"));
    expect(q<HTMLInputElement>(ctx.root, "hrms-found").selectionStart).toBe(4);
  });

  it("keeps a text selection range and the caret of the IR text box", async () => {
    const ctx = await ticked();
    type(ctx.root, "ir", "1601, 1462", 4);
    const area = q<HTMLTextAreaElement>(ctx.root, "ir");
    expect(active(ctx)).toBe(area);
    expect(area.value).toBe("1601, 1462");
    expect(area.selectionStart).toBe(4);
  });

  it("keeps the focus on a select and on the tick after they change", async () => {
    const ctx = await ticked();
    q<HTMLSelectElement>(ctx.root, "app-state").focus();
    choose(ctx.root, "app-state", "oil");
    expect(active(ctx)).toBe(q(ctx.root, "app-state"));
    tickBox(ctx.root).focus();
    tickBox(ctx.root).checked = false;
    tickBox(ctx.root).dispatchEvent(new Event("change", { bubbles: true }));
    expect(active(ctx)).toBe(tickBox(ctx.root));
  });

  it("a value typed into one box is still there after another box is typed into", async () => {
    const ctx = await ticked();
    type(ctx.root, "rf-value", "0.4");
    type(ctx.root, "hrms-found", "122.1");
    type(ctx.root, "ir", "1601");
    expect(q<HTMLInputElement>(ctx.root, "rf-value").value).toBe("0.4");
    expect(q<HTMLInputElement>(ctx.root, "hrms-found").value).toBe("122.1");
    expect(q<HTMLTextAreaElement>(ctx.root, "ir").value).toBe("1601");
  });

  it("a re-render does not flush: only the user leaving a field does", async () => {
    const ctx = await ticked();
    type(ctx.root, "rf-value", "0.4");
    type(ctx.root, "rf-value", "0.45");
    expect(sent(ctx)).toHaveLength(1); // only the tick
    expect(ctx.timers.pending()).toBe(1);
  });

  it("two cards keep their own forms and datalist ids", async () => {
    const client = new FakeClient();
    const timers = manualTimers();
    const state: SourceState = {
      kind: "ready",
      experiment: experiment({ url: null }),
      products: [
        product({ productIndex: 1, label: "Product 1", changeToken: "k1" }),
        product({ productIndex: 2, label: "Product 2", changeToken: "k2" }),
      ],
    };
    const handle = mountPanel({
      doc: document,
      source: new StaticSource(state, { autoLookup: true, confirmBeforeCreate: false }),
      client,
      schedule: timers.schedule,
    });
    handles.push(handle);
    handle.open();
    timers.run();
    const analyses = client.callsOf("analyze");
    expect(analyses).toHaveLength(2);
    analyses.forEach((call, i) => {
      const id = i === 0 ? ID : "EX0002_01_001";
      call.resolve({
        ok: true,
        result: analyzeResult({
          status: "registered_here",
          id,
          core_stereo_id: id.slice(0, 9),
          batches: [batch({ full_id: id, experiment_ref: "4125", experiment_code: "ABC-001", product_index: i + 1, yield: null })],
        }),
      });
    });
    await flush();
    const loads = client.callsOf("publication");
    expect(loads.map((c) => (c.params as { id: string }).id).sort()).toEqual([ID, "EX0002_01_001"]);
    for (const call of loads) {
      const id = (call.params as { id: string }).id;
      call.resolve({ ok: true, result: publicationState({ id, selected: true }) });
    }
    await flush();
    const cards = Array.from(handle.root.querySelectorAll<HTMLElement>(".cards > article.card"));
    expect(cards).toHaveLength(2);
    const ids = cards.flatMap((c) => Array.from(c.querySelectorAll("datalist")).map((d) => d.id));
    expect(new Set(ids).size).toBe(ids.length);
    const first = cards[0]!.querySelector<HTMLInputElement>('[data-key="pub-rf-value"]')!;
    first.value = "0.4";
    first.dispatchEvent(new Event("input", { bubbles: true }));
    expect(cards[1]!.querySelector<HTMLInputElement>('[data-key="pub-rf-value"]')!.value).toBe("");
    expect(cards[0]!.querySelector<HTMLInputElement>('[data-key="pub-rf-value"]')!.value).toBe("0.4");
  });
});
