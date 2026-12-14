import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRuntimeHostClient } from "../src/content/host-client";
import {
  addEluentRow,
  draftFromData,
  parseDraft,
  parseNumberText,
  removeEluentRow,
  setDraftField,
} from "../src/content/publication-draft";
import { PublicationController, PUBLICATION_DEBOUNCE_MS } from "../src/content/publication-state";
import { isPublicationState, isSetPublicationResult, readPublicationHolder } from "../src/shared/publication-guards";
import { readReply } from "../src/content/validate";
import type { SetPublicationParams } from "../src/shared/protocol";
import { FakeClient, flush } from "./helpers";
import { completePublicationState, fullPublicationData, publicationState } from "./publication-fixtures";

const ID = "EX0001_01_001";
const holder = { id: "EX0001_01_002", experiment_ref: "9", experiment_code: "ABC-009", experiment_url: null };

describe("reading numbers and the draft", () => {
  it.each([
    ["0,35", 0.35],
    [" 0.35 ", 0.35],
    ["−12.3", -12.3],
    ["+5", 5],
    [".5", 0.5],
    ["5.", 5],
    ["1e3", null],
    ["abc", null],
    ["", null],
    ["1,2,3", null],
  ])("reads %j as %j", (text, expected) => {
    expect(parseNumberText(text)).toBe(expected);
  });

  it("an empty draft reads as an empty PublicationData without errors", () => {
    const { data, errors } = parseDraft(draftFromData(null, false));
    expect(errors).toEqual({});
    expect(data.rf.eluent).toEqual([]);
    expect(data.hrms).toEqual({ method: null, ion: null, found: null });
    expect(data.melting_point).toEqual({ from: null, to: null, decomposes: false });
  });

  it("stored data round-trips through the draft", () => {
    const data = fullPublicationData();
    expect(parseDraft(draftFromData(data, true))).toEqual({ data, errors: {} });
  });

  it("prefills the rotation temperature with 20 for a chiral compound only when it is empty", () => {
    expect(draftFromData(null, true).rotTemp).toBe("20");
    expect(draftFromData(null, false).rotTemp).toBe("");
    const stored = fullPublicationData();
    stored.rotation.temperature = 25;
    expect(draftFromData(stored, true).rotTemp).toBe("25");
  });

  it("choosing a method preselects its usual ion, only when no ion is chosen", () => {
    let d = draftFromData(null, false);
    d = setDraftField(d, "hrms-method", "EI");
    expect(d.ion).toBe("M+.");
    d = setDraftField(setDraftField(d, "hrms-ion", "M+Na"), "hrms-method", "ESI");
    expect(d.ion).toBe("M+Na");
    expect(setDraftField(draftFromData(null, false), "hrms-method", "APCI").ion).toBe("M+H");
    expect(setDraftField(draftFromData(null, false), "hrms-method", "").ion).toBe("");
  });

  it("checks the ranges of the contract", () => {
    const bad = (key: string, value: string) => parseDraft(setDraftField(draftFromData(null, false), key, value)).errors[key];
    expect(bad("hrms-found", "0")).toBeDefined();
    expect(bad("hrms-found", "100001")).toBeDefined();
    expect(bad("hrms-found", "abc")).toBe("Enter a number");
    expect(bad("hrms-found", "352,3")).toBeUndefined();
    expect(bad("rf-value", "0")).toBeDefined();
    expect(bad("rf-value", "1.2")).toBeDefined();
    expect(bad("rf-value", "1")).toBeUndefined();
    expect(bad("rot-value", "10001")).toBeDefined();
    expect(bad("rot-value", "-10000")).toBeUndefined();
    expect(bad("rot-temp", "201")).toBeDefined();
    expect(bad("rot-temp", "-100")).toBeUndefined();
    expect(bad("rot-conc", "0")).toBeDefined();
    expect(bad("rot-conc", "100.5")).toBeDefined();
    expect(bad("mp-from", "601")).toBeDefined();
    expect(bad("mp-from", "-101")).toBeDefined();
    expect(bad("ir", "x".repeat(2001))).toBeDefined();
    expect(bad("rot-solvent", "x".repeat(201))).toBeDefined();
  });

  it("melting point 'to' must not be below 'from'", () => {
    let d = setDraftField(draftFromData(null, false), "mp-from", "130");
    d = setDraftField(d, "mp-to", "125");
    expect(parseDraft(d).errors["mp-to"]).toBeDefined();
    expect(parseDraft(setDraftField(d, "mp-to", "131")).errors).toEqual({});
  });

  it("eluent rows: blank rows are dropped, a ratio needs a solvent, solvents are distinct, at most three", () => {
    let d = draftFromData(null, false);
    expect(d.eluent).toHaveLength(1);
    d = addEluentRow(addEluentRow(addEluentRow(d)));
    expect(d.eluent).toHaveLength(3);
    expect(addEluentRow(d)).toBe(d);
    d = setDraftField(setDraftField(d, "rf-solvent-0", "hexane"), "rf-ratio-0", "4");
    d = setDraftField(setDraftField(d, "rf-solvent-1", "EtOAc"), "rf-ratio-1", "1");
    const ok = parseDraft(d);
    expect(ok.errors).toEqual({});
    expect(ok.data.rf.eluent).toEqual([{ solvent: "hexane", ratio: 4 }, { solvent: "EtOAc", ratio: 1 }]);
    expect(parseDraft(setDraftField(d, "rf-solvent-1", "HEXANE")).errors["rf-solvent-1"]).toBeDefined();
    expect(parseDraft(setDraftField(d, "rf-ratio-2", "3")).errors["rf-solvent-2"]).toBeDefined();
    expect(parseDraft(setDraftField(d, "rf-ratio-0", "0")).errors["rf-ratio-0"]).toBeDefined();
    expect(removeEluentRow(d, 0).eluent[0]!.solvent).toBe("EtOAc");
  });
});

describe("guards for the host's answers", () => {
  it("accept the fixtures and refuse broken ones", () => {
    expect(isPublicationState(publicationState())).toBe(true);
    expect(isPublicationState(completePublicationState({ holder }))).toBe(true);
    expect(isSetPublicationResult({ ...completePublicationState(), changed: true })).toBe(true);
    expect(isSetPublicationResult(completePublicationState())).toBe(false);
    for (const bad of [
      { ...publicationState(), selected: "yes" },
      { ...publicationState(), status: { complete: true } },
      { ...publicationState(), optical: { status: "weird", label: "x" } },
      { ...publicationState(), neutral: { formula: "C" } },
      { ...publicationState(), holder: { id: 5 } },
      { ...publicationState(), data: { hrms: {} } },
      null,
    ]) {
      expect(isPublicationState(bad)).toBe(false);
    }
  });

  it("the host client accepts publication answers and keeps the holder of an error", async () => {
    const ok = createRuntimeHostClient(async () => ({ ok: true, result: publicationState() }));
    expect((await ok.request("publication", { id: ID })).ok).toBe(true);
    const broken = createRuntimeHostClient(async () => ({ ok: true, result: { id: ID } }));
    expect(await broken.request("publication", { id: ID })).toMatchObject({ ok: false, error: { code: "host_bad_response" } });
    const taken = createRuntimeHostClient(async () => ({
      ok: false,
      error: { code: "publication_taken", message: "taken", holder, extra: 1 },
    }));
    expect(await taken.request("set_publication", { id: ID, selected: true, data: null })).toEqual({
      ok: false,
      error: { code: "publication_taken", message: "taken", holder },
    });
    expect(readReply({ ok: false, error: { code: "x", message: "m", holder: { id: "" } } })).toEqual({
      ok: false,
      error: { code: "x", message: "m" },
    });
    expect(readPublicationHolder({ id: "A", experiment_ref: "1" })).toEqual({
      id: "A",
      experiment_ref: "1",
      experiment_code: null,
      experiment_url: null,
    });
  });
});

describe("PublicationController", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function setup() {
    const client = new FakeClient();
    let changes = 0;
    const announced: string[] = [];
    const controller = new PublicationController(client, { onChange: () => changes++, announce: (m) => announced.push(m) });
    return { client, controller, announced, changes: () => changes };
  }

  async function loaded(state = publicationState({ selected: true })) {
    const ctx = setup();
    ctx.controller.setBatch(ID);
    ctx.client.last("publication").resolve({ ok: true, result: state });
    await flush();
    return ctx;
  }

  it("loads once per batch ID and again for another one", async () => {
    const { client, controller } = setup();
    controller.setBatch(ID);
    controller.setBatch(ID);
    expect(client.callsOf("publication")).toHaveLength(1);
    expect(client.last("publication").params).toEqual({ id: ID });
    expect(controller.ui.load).toBe("loading");
    expect(controller.tickBlocked).toBe("loading");
    client.last("publication").resolve({ ok: true, result: publicationState() });
    await flush();
    expect(controller.ui.load).toBe("ready");
    expect(controller.tickBlocked).toBeNull();
    controller.setBatch(ID);
    expect(client.callsOf("publication")).toHaveLength(1);
    controller.setBatch("EX0002_01_001");
    expect(client.callsOf("publication")).toHaveLength(2);
    expect(controller.ui.server).toBeNull();
    controller.setBatch(null);
    expect(controller.ui.id).toBeNull();
  });

  it("an answer for an earlier ID is dropped", async () => {
    const { client, controller } = setup();
    controller.setBatch(ID);
    controller.setBatch("EX0002_01_001");
    client.callsOf("publication")[0]!.resolve({ ok: true, result: publicationState({ id: ID }) });
    await flush();
    expect(controller.ui.server).toBeNull();
    client.callsOf("publication")[1]!.resolve({ ok: true, result: publicationState({ id: "EX0002_01_001" }) });
    await flush();
    expect(controller.ui.server!.id).toBe("EX0002_01_001");
  });

  it("a failed load is an error that can be retried", async () => {
    const { client, controller } = setup();
    controller.setBatch(ID);
    client.last("publication").resolve({ ok: false, error: { code: "host_timeout", message: "slow" } });
    await flush();
    expect(controller.ui.load).toBe("error");
    expect(controller.tickBlocked).toBe("error");
    controller.reload();
    client.last("publication").resolve({ ok: true, result: publicationState() });
    await flush();
    expect(controller.ui.load).toBe("ready");
  });

  it("blocks the tick for a retired batch and for a held stereo variant, not for a selected one", async () => {
    expect((await loaded(publicationState({ retired: true }))).controller.tickBlocked).toBe("retired");
    expect((await loaded(publicationState({ holder }))).controller.tickBlocked).toBe("holder");
    expect((await loaded(publicationState({ selected: true, holder }))).controller.tickBlocked).toBeNull();
  });

  it("ticking sends selected true with data null and shows the tick at once", async () => {
    const { client, controller } = await loaded(publicationState());
    controller.tick(true);
    expect(controller.ticked).toBe(true);
    expect(client.last("set_publication").params).toEqual({ id: ID, selected: true, data: null });
    client.last("set_publication").resolve({ ok: true, result: { ...publicationState({ selected: true }), changed: true } });
    await flush();
    expect(controller.ui.server!.selected).toBe(true);
    expect(controller.ui.wantSelected).toBeNull();
  });

  it("unticking sends selected false with data null", async () => {
    const { client, controller } = await loaded(completePublicationState());
    controller.tick(false);
    expect(client.last("set_publication").params).toEqual({ id: ID, selected: false, data: null });
    client.last("set_publication").resolve({ ok: true, result: { ...completePublicationState({ selected: false }), changed: true } });
    await flush();
    expect(controller.ticked).toBe(false);
    expect(controller.ui.server!.data).not.toBeNull();
  });

  it("publication_taken shows the holder, goes back to unticked and loads again", async () => {
    const { client, controller } = await loaded(publicationState());
    controller.tick(true);
    client.last("set_publication").resolve({ ok: false, error: { code: "publication_taken", message: "taken", holder } });
    await flush();
    expect(controller.ticked).toBe(false);
    expect(controller.ui.taken).toEqual(holder);
    expect(controller.ui.tickError).toBeNull();
    expect(client.callsOf("publication")).toHaveLength(2);
    client.last("publication").resolve({ ok: true, result: publicationState({ holder }) });
    await flush();
    expect(controller.tickBlocked).toBe("holder");
  });

  it("another failed tick is shown as an error", async () => {
    const { client, controller } = await loaded(publicationState());
    controller.tick(true);
    client.last("set_publication").resolve({ ok: false, error: { code: "storage_error", message: "locked" } });
    await flush();
    expect(controller.ticked).toBe(false);
    expect(controller.ui.tickError!.code).toBe("storage_error");
  });

  it("does not send anything for an untouched form, and sends the whole data after the debounce", async () => {
    const { client, controller } = await loaded();
    controller.flush();
    expect(client.callsOf("set_publication")).toHaveLength(0);
    controller.edit("rf-value", "0,35");
    controller.edit("rf-value", "0,355");
    vi.advanceTimersByTime(PUBLICATION_DEBOUNCE_MS - 1);
    expect(client.callsOf("set_publication")).toHaveLength(0);
    controller.edit("ir", "1601");
    vi.advanceTimersByTime(PUBLICATION_DEBOUNCE_MS - 1);
    expect(client.callsOf("set_publication")).toHaveLength(0);
    vi.advanceTimersByTime(1);
    expect(client.callsOf("set_publication")).toHaveLength(1);
    const params = client.last("set_publication").params as SetPublicationParams;
    expect(params.selected).toBe(true);
    expect(params.data).toEqual({
      hrms: { method: null, ion: null, found: null },
      rf: { value: 0.355, eluent: [] },
      ir: "1601",
      rotation: { value: null, temperature: 20, concentration: null, solvent: null },
      appearance: { state: null, color: null },
      melting_point: { from: null, to: null, decomposes: false },
    });
  });

  it("flush sends at once; never two requests at the same time; the latest edit follows", async () => {
    const { client, controller } = await loaded();
    controller.edit("ir", "a");
    controller.flush();
    expect(client.callsOf("set_publication")).toHaveLength(1);
    controller.edit("ir", "ab");
    controller.flush();
    controller.edit("ir", "abc");
    controller.flush();
    expect(client.callsOf("set_publication")).toHaveLength(1);
    expect(controller.ui.saving).toBe(true);
    client.last("set_publication").resolve({ ok: true, result: { ...completePublicationState(), changed: true } });
    await flush();
    expect(client.callsOf("set_publication")).toHaveLength(2);
    expect((client.last("set_publication").params as SetPublicationParams).data!.ir).toBe("abc");
    expect(controller.ui.dirty).toBe(true);
    client.last("set_publication").resolve({ ok: true, result: { ...completePublicationState(), changed: true } });
    await flush();
    expect(client.callsOf("set_publication")).toHaveLength(2);
    expect(controller.ui.dirty).toBe(false);
    expect(controller.ui.saved).toBe(true);
  });

  it("an answer never overwrites what was typed meanwhile", async () => {
    const { client, controller } = await loaded();
    controller.edit("ir", "first");
    controller.flush();
    controller.edit("ir", "second");
    const answer = completePublicationState();
    client.last("set_publication").resolve({ ok: true, result: { ...answer, changed: true } });
    await flush();
    expect(controller.ui.draft!.ir).toBe("second");
    expect(controller.ui.server!.status.complete).toBe(true);
  });

  it("an invalid field blocks saving until it is fixed", async () => {
    const { client, controller } = await loaded();
    controller.edit("hrms-found", "abc");
    controller.flush();
    vi.advanceTimersByTime(5000);
    expect(client.callsOf("set_publication")).toHaveLength(0);
    expect(controller.parsed()!.errors["hrms-found"]).toBeDefined();
    controller.edit("hrms-found", "122,0965");
    vi.advanceTimersByTime(PUBLICATION_DEBOUNCE_MS);
    expect((client.last("set_publication").params as SetPublicationParams).data!.hrms.found).toBe(122.0965);
  });

  it("a failed save is shown and not repeated until the next edit", async () => {
    const { client, controller } = await loaded();
    controller.edit("ir", "a");
    controller.flush();
    client.last("set_publication").resolve({ ok: false, error: { code: "storage_error", message: "locked" } });
    await flush();
    expect(controller.ui.saveError!.code).toBe("storage_error");
    expect(controller.ui.dirty).toBe(true);
    controller.flush();
    vi.advanceTimersByTime(5000);
    expect(client.callsOf("set_publication")).toHaveLength(1);
    controller.edit("ir", "ab");
    expect(controller.ui.saveError).toBeNull();
    controller.flush();
    expect(client.callsOf("set_publication")).toHaveLength(2);
  });

  it("data typed before an untick is sent first, then the untick", async () => {
    const { client, controller } = await loaded();
    controller.edit("ir", "1601");
    controller.tick(false);
    expect(client.callsOf("set_publication")).toHaveLength(1);
    expect(client.last("set_publication").params).toMatchObject({ selected: true, data: { ir: "1601" } });
    client.last("set_publication").resolve({ ok: true, result: { ...completePublicationState(), changed: true } });
    await flush();
    expect(client.callsOf("set_publication")).toHaveLength(2);
    expect(client.last("set_publication").params).toEqual({ id: ID, selected: false, data: null });
  });

  it("does not send data while the batch is not ticked", async () => {
    const { client, controller } = await loaded(publicationState());
    controller.edit("ir", "x");
    controller.flush();
    expect(client.callsOf("set_publication")).toHaveLength(0);
  });

  it("dispose sends a save still waiting for the debounce, once, and nothing after", async () => {
    const { client, controller } = await loaded();
    controller.edit("ir", "x");
    controller.dispose();
    vi.advanceTimersByTime(5000);
    expect(client.callsOf("set_publication")).toHaveLength(1);
    controller.edit("ir", "y");
    vi.advanceTimersByTime(5000);
    expect(client.callsOf("set_publication")).toHaveLength(1);
  });

  it("dispose without pending edits sends nothing", async () => {
    const { client, controller } = await loaded();
    controller.dispose();
    vi.advanceTimersByTime(5000);
    expect(client.callsOf("set_publication")).toHaveLength(0);
  });
});
