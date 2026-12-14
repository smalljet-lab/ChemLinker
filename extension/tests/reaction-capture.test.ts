// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it } from "vitest";
import type { MolfileResult, ReactionResult } from "../src/content/bridge-client";
import {
  MAX_SET_REACTION_BYTES,
  createdText,
  fitSetReaction,
  jsonBytes,
  parseAmount,
  reactionLongText,
  reactionSignature,
  reactionText,
  rowHandles,
  toReactionData,
} from "../src/content/reaction";
import { MAX_STRUCTURE_RETRIES, ReactionCapture, type ReactionBridge } from "../src/content/reaction-capture";
import { HOST_TAG, mountPanel, type PanelHandle } from "../src/content/ui/panel";
import type { SourceState } from "../src/shared/adapter";
import type { PageDetails, PageProduct, PageReaction } from "../src/shared/bridge";
import {
  MAX_REACTION_LONG_TEXT,
  MAX_REACTION_ROWS,
  MAX_REACTION_TEXT,
  type ReactionData,
  type SetReactionParams,
  type SetReactionResult,
} from "../src/shared/protocol";
import { FakeClient, StaticSource, analyzeResult, batch, experiment, flush, manualTimers, product, registerResult } from "./helpers";

const here = dirname(fileURLToPath(import.meta.url));

interface PageFixture {
  experiments: Record<string, { reaction: PageReaction; molfiles: Record<string, string | null> }>;
}
interface RegistryFixture {
  experiments: Record<string, { experiment_ref: string; experiment_code: string; experiment_url: string; reaction: ReactionData }>;
}
const pages = JSON.parse(readFileSync(join(here, "fixtures", "page-reactions.json"), "utf8")) as PageFixture;
// The host's test data (tests/data at the project root): what set_reaction must receive.
const golden = JSON.parse(readFileSync(join(here, "..", "..", "tests", "data", "reactions_example.json"), "utf8")) as RegistryFixture;

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

/**
 * `actual` cut down to the keys `expected` has, at every level: the host's
 * test data may predate keys added to the reaction since (they are optional
 * there, and checked on their own below).
 */
function keysOf(actual: unknown, expected: unknown): unknown {
  if (Array.isArray(expected) && Array.isArray(actual)) return actual.map((item, i) => keysOf(item, expected[i]));
  if (expected && typeof expected === "object" && actual && typeof actual === "object" && !Array.isArray(actual)) {
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(expected)) out[key] = keysOf((actual as Record<string, unknown>)[key], (expected as Record<string, unknown>)[key]);
    return out;
  }
  return actual;
}
const likeGolden = (reaction: ReactionData, code: string) => keysOf(reaction, golden.experiments[code]!.reaction);
const page = (code: string): PageReaction => clone(pages.experiments[code]!.reaction);
const molfiles = (code: string) => pages.experiments[code]!.molfiles;

describe("toReactionData (real ELN data)", () => {
  const codes = Object.keys(golden.experiments);

  it("covers the six experiments of the fixtures", () => {
    expect(codes.sort()).toEqual(["ABC-001", "ABC-002", "ABC-003", "ABC-004", "ABC-006", "ABC-008"]);
  });

  it.each(codes)("%s gives exactly the reaction the host test data holds", (code) => {
    const data = toReactionData(page(code), molfiles(code));
    expect(likeGolden(data, code)).toEqual(golden.experiments[code]!.reaction);
    // A Map works the same as a record.
    expect(toReactionData(page(code), new Map(Object.entries(molfiles(code))))).toEqual(data);
  });

  it("parses only plain numbers", () => {
    expect(parseAmount("2313")).toBe(2313);
    expect(parseAmount("0,915")).toBe(0.915);
    expect(parseAmount(" 1.000 ")).toBe(1);
    for (const text of ["", "~5", "1e3", "-1", "1.2.3", "5 mg", null]) expect(parseAmount(text)).toBeNull();
  });

  it("clips texts and lists to what the host accepts, and drops unusable molfiles", () => {
    const p = page("ABC-002");
    p.reactants[0]!.name = `a\tb\n${"x".repeat(MAX_REACTION_TEXT + 50)}`;
    const many = Array.from({ length: MAX_REACTION_ROWS + 5 }, (_, i) => ({ ...p.reactants[1]!, row: i + 1, handle: null }));
    p.reagents = many;
    p.solvents = [{ name: "  ", volume: "3", unit: "ml" }, { name: "THF", volume: "x", unit: null }];
    const data = toReactionData(p, { [p.reactants[0]!.handle!]: "bad\u0001molfile", [p.reactants[1]!.handle!]: "" });
    expect(data.reactants[0]!.name!.length).toBe(MAX_REACTION_TEXT);
    expect(data.reactants[0]!.name!.startsWith("a b x")).toBe(true);
    expect(data.reactants[0]!.molfile).toBeNull();
    expect(data.reactants[1]!.molfile).toBeNull();
    expect(data.reagents).toHaveLength(MAX_REACTION_ROWS);
    expect(data.solvents).toEqual([{ name: "THF", volume: null, unit: null }]);
    expect(reactionText("   ")).toBeNull();
  });

  it("drops a reference amount that is not a number", () => {
    const p = page("ABC-002");
    p.referenceAmount = { value: "n/a", unit: "mmol" };
    expect(toReactionData(p, {}).reference_amount).toBeNull();
  });

  it("the signature ignores row handles but not the content", () => {
    const a = page("ABC-002");
    const b = clone(a);
    b.reactants[0]!.handle = "otherId";
    expect(reactionSignature(b)).toBe(reactionSignature(a));
    b.reactants[0]!.actual.m = "1901";
    expect(reactionSignature(b)).not.toBe(reactionSignature(a));
    expect(rowHandles(a)).toEqual(["bVn8Yg21", "bVn8Ak31"]);
  });
});

// ------------------------------------------------------------------ capture

/** A page bridge whose page the test sets; molfile answers can be held. */
class FakeBridge implements ReactionBridge {
  current: PageReaction | null;
  reactionCalls = 0;
  molfileCalls: string[] = [];
  open = 0;
  maxOpen = 0;
  hold = false;
  held: (() => void)[] = [];
  failHandles = new Set<string>();
  /** Called after each molfile answer (to change the page meanwhile). */
  afterMolfile: (() => void) | null = null;
  constructor(
    current: PageReaction | null,
    private readonly mols: Record<string, string | null>,
  ) {
    this.current = current;
  }
  async reaction(): Promise<ReactionResult> {
    this.reactionCalls += 1;
    return this.current ? { ok: true, reaction: clone(this.current) } : { ok: false, code: "no_widget", message: "No experiment." };
  }
  async molfile(domId: string): Promise<MolfileResult> {
    this.molfileCalls.push(domId);
    this.open += 1;
    this.maxOpen = Math.max(this.maxOpen, this.open);
    if (this.hold) await new Promise<void>((resolve) => this.held.push(resolve));
    this.open -= 1;
    this.afterMolfile?.();
    if (this.failHandles.has(domId)) return { ok: false, code: "timeout", message: "No structure in time." };
    const mol = this.mols[domId];
    return mol ? { ok: true, molfile: mol } : { ok: false, code: "no_widget", message: "Gone." };
  }
  release(): void {
    for (const r of this.held.splice(0)) r();
  }
}

const ABC002 = { ref: "4120", code: "ABC-002", url: golden.experiments["ABC-002"]!.experiment_url };

function setReactionResult(over: Partial<SetReactionResult> = {}): SetReactionResult {
  return { experiment_ref: ABC002.ref, changed: true, updated_at: "2026-11-19T10:00:00+00:00", warnings: [], ...over };
}

function setupCapture(start: PageReaction | null = page("ABC-002"), mols: Record<string, string | null> = molfiles("ABC-002")) {
  const bridge = new FakeBridge(start, mols);
  const client = new FakeClient();
  const timers = manualTimers();
  let mutate: () => void = () => {};
  let changes = 0;
  const capture = new ReactionCapture({
    bridge,
    client,
    schedule: timers.schedule,
    observe: (onChange) => {
      mutate = onChange;
      return () => {
        mutate = () => {};
      };
    },
    onChange: () => {
      changes += 1;
    },
    now: () => new Date(2026, 10, 19, 10, 5),
  });
  return {
    bridge,
    client,
    timers,
    capture,
    /** A page mutation, then the debounce runs out. */
    pageChanged: async () => {
      mutate();
      timers.run();
      await flush();
      await flush();
    },
    changes: () => changes,
  };
}
type CaptureCtx = ReturnType<typeof setupCapture>;

async function settle(): Promise<void> {
  for (let i = 0; i < 4; i++) await flush();
}

async function showRegistered(ctx: CaptureCtx): Promise<void> {
  ctx.capture.setContext({ experiment: ABC002, registered: true });
  ctx.timers.run();
  await settle();
}

describe("reaction capture: after Create ID", () => {
  it("sends exactly what the page shows, also while the experiment is edited", async () => {
    const editing = page("ABC-002");
    editing.readOnly = false;
    const ctx = setupCapture(editing);
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.bridge.molfileCalls).toEqual(["bVn8Yg21", "bVn8Ak31"]);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    const params = ctx.client.last("set_reaction").params as SetReactionParams;
    expect(params).toEqual({
      experiment_ref: "4120",
      experiment_code: "ABC-002",
      experiment_url: ABC002.url,
      reaction: toReactionData(page("ABC-002"), molfiles("ABC-002")),
    });
    expect(likeGolden(params.reaction, "ABC-002")).toEqual(golden.experiments["ABC-002"]!.reaction);
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult() });
    await settle();
    expect(ctx.capture.status()).toBe("Reaction of ABC-002 saved (10:05).");
  });

  it("a structure that cannot be read is sent as null and does not block", async () => {
    const ctx = setupCapture();
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    ctx.bridge.failHandles.add("bVn8Ak31");
    ctx.capture.afterCreate(ABC002);
    await settle();
    const reaction = (ctx.client.last("set_reaction").params as SetReactionParams).reaction;
    expect(reaction.reactants[0]!.molfile).toBe(molfiles("ABC-002")["bVn8Yg21"]);
    expect(reaction.reactants[1]!.molfile).toBeNull();
  });

  it("reads the structures one at a time", async () => {
    const ctx = setupCapture();
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    ctx.bridge.hold = true;
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.bridge.molfileCalls).toEqual(["bVn8Yg21"]);
    ctx.bridge.release();
    await settle();
    expect(ctx.bridge.molfileCalls).toEqual(["bVn8Yg21", "bVn8Ak31"]);
    ctx.bridge.release();
    await settle();
    expect(ctx.bridge.maxOpen).toBe(1);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
  });

  it("uses the newest page when it changed while the structures were read", async () => {
    const ctx = setupCapture();
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    let once = true;
    ctx.bridge.afterMolfile = () => {
      if (!once) return;
      once = false;
      ctx.bridge.current!.reactants[0]!.actual.m = "1950";
    };
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    expect((ctx.client.last("set_reaction").params as SetReactionParams).reaction.reactants[0]!.actual!.m).toBe(1950);
  });

  it("says so in the status line when the page cannot be read; never a request", async () => {
    const ctx = setupCapture(null);
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.calls).toHaveLength(0);
    expect(ctx.capture.status()).toContain("could not be read from the page");
  });

  it("does nothing for an experiment that is no longer shown", async () => {
    const ctx = setupCapture();
    ctx.capture.setContext({ experiment: { ...ABC002, ref: "999" }, registered: false });
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.calls).toHaveLength(0);
  });
});

describe("reaction capture: mirror of the saved page", () => {
  it("sends while the experiment is shown saved and has a registered product", async () => {
    const ctx = setupCapture();
    await showRegistered(ctx);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
  });

  it("never while it is being edited", async () => {
    const editing = page("ABC-002");
    editing.readOnly = false;
    const ctx = setupCapture(editing);
    await showRegistered(ctx);
    expect(ctx.bridge.reactionCalls).toBe(1);
    expect(ctx.bridge.molfileCalls).toEqual([]);
    expect(ctx.client.calls).toHaveLength(0);
    // Saved: the page switches to view mode.
    ctx.bridge.current = page("ABC-002");
    await ctx.pageChanged();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
  });

  it("not when it switches to edit mode while the structures are read", async () => {
    const ctx = setupCapture();
    ctx.bridge.afterMolfile = () => {
      ctx.bridge.current!.readOnly = false;
    };
    await showRegistered(ctx);
    expect(ctx.client.calls).toHaveLength(0);
  });

  it("never without a product registered in this experiment (not even reads the page)", async () => {
    const ctx = setupCapture();
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    ctx.timers.run();
    await ctx.pageChanged();
    expect(ctx.bridge.reactionCalls).toBe(0);
    expect(ctx.client.calls).toHaveLength(0);
  });

  it("sends a content once; again only when the page shows something else", async () => {
    const ctx = setupCapture();
    await showRegistered(ctx);
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult() });
    await settle();
    await ctx.pageChanged();
    // Re-rendered rows (new handles), same content: nothing to send.
    ctx.bridge.current!.reactants[0]!.handle = "newHandle";
    await ctx.pageChanged();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    // After Create ID with the same content: nothing either.
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    // The user changed an amount and saved.
    ctx.bridge.current = page("ABC-002");
    ctx.bridge.current.reactants[1]!.actual.m = "890";
    await ctx.pageChanged();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(2);
  });

  it("after a failure: silent, a line only, and no retry until the content changes", async () => {
    const ctx = setupCapture();
    await showRegistered(ctx);
    ctx.client.last("set_reaction").resolve({
      ok: false,
      error: { code: "not_found", message: "No compound of the registry was made in experiment 4120." },
    });
    await settle();
    expect(ctx.capture.status()).toBe(
      "The reaction of ABC-002 could not be saved: No compound of the registry was made in experiment 4120.",
    );
    for (let i = 0; i < 5; i++) await ctx.pageChanged();
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    await showRegistered(ctx);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    // A Create ID tries once more.
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(2);
    ctx.client.last("set_reaction").resolve({ ok: false, error: { code: "host_timeout", message: "No answer." } });
    await settle();
    await ctx.pageChanged();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(2);
    // Another content is tried.
    ctx.bridge.current!.temperature = "40";
    await ctx.pageChanged();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(3);
  });

  it("one capture at a time; what was asked meanwhile runs afterwards", async () => {
    const ctx = setupCapture();
    await showRegistered(ctx);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    expect(ctx.capture.isRunning()).toBe(true);
    ctx.bridge.current!.temperature = "rt";
    await ctx.pageChanged();
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult() });
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(2);
    expect((ctx.client.last("set_reaction").params as SetReactionParams).reaction.temperature).toBe("rt");
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult({ changed: false }) });
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(2);
    expect(ctx.capture.status()).toBe("Reaction of ABC-002 is up to date (10:05).");
  });

  it("stops after dispose", async () => {
    const ctx = setupCapture();
    ctx.capture.dispose();
    await showRegistered(ctx);
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.calls).toHaveLength(0);
  });
});

// ------------------------------------------------------------------ in the panel

let handles: PanelHandle[] = [];
afterEach(() => {
  for (const h of handles) h.destroy();
  handles = [];
  document.documentElement.querySelectorAll(HOST_TAG).forEach((n) => n.remove());
});

describe("panel: reaction capture", () => {
  function mount() {
    const client = new FakeClient();
    const timers = manualTimers();
    const state: SourceState = {
      kind: "ready",
      experiment: experiment({ ref: ABC002.ref, code: "ABC-002", url: ABC002.url }),
      products: [product({ productIndex: 1, label: "Product 1", changeToken: "k1" })],
    };
    const source = new StaticSource(state, { autoLookup: true, confirmBeforeCreate: false });
    const bridge = new FakeBridge(page("ABC-002"), molfiles("ABC-002"));
    const handle = mountPanel({
      doc: document,
      source,
      client,
      schedule: timers.schedule,
      reactions: { bridge, observe: () => () => {} },
    });
    handles.push(handle);
    return { client, timers, bridge, handle, root: handle.root };
  }

  async function lookUp(ctx: ReturnType<typeof mount>, result = analyzeResult()) {
    ctx.timers.run();
    ctx.client.last("analyze").resolve({ ok: true, result });
    await settle();
    ctx.timers.run();
    await settle();
  }

  it("stores the reaction right after Create ID, and reports it under Advanced only", async () => {
    const ctx = mount();
    await lookUp(ctx);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(0);
    const create = Array.from(ctx.root.querySelectorAll("button")).find((b) => b.textContent === "Create ID (new compound)")!;
    create.click();
    await settle();
    ctx.client.last("register").resolve({
      ok: true,
      result: registerResult({ id: "000042_01_002", batch: batch({ full_id: "000042_01_002", experiment_ref: ABC002.ref }) }),
    });
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    expect(ctx.client.last("set_reaction").params).toMatchObject({ experiment_ref: ABC002.ref, experiment_code: "ABC-002" });
    ctx.client.last("set_reaction").resolve({ ok: false, error: { code: "storage_error", message: "Disk full." } });
    await settle();
    const line = ctx.root.querySelector<HTMLElement>(".reaction-line")!;
    expect(line.textContent).toBe("The reaction of ABC-002 could not be saved: Disk full.");
    expect(line.closest<HTMLElement>(".advanced")!.hidden).toBe(true); // no popup: inside the closed Advanced section
    expect(ctx.root.querySelector(".banner.error")).toBeNull();
  });

  it("mirrors the saved page once a lookup shows a batch made in this experiment", async () => {
    const ctx = mount();
    await lookUp(ctx, analyzeResult({ batches: [batch({ experiment_ref: "111" })] }));
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(0);
    // Same compound, made in this experiment: registered here.
    ctx.handle.destroy();
    handles = [];
    const again = mount();
    await lookUp(
      again,
      analyzeResult({ status: "registered_here", id: "000042_01_001", core_stereo_id: "000042_01", batches: [batch({ experiment_ref: ABC002.ref })] }),
    );
    expect(again.client.callsOf("set_reaction")).toHaveLength(1);
  });
});

// ------------------------------------------------------------------ structures not read, size

describe("reaction capture: structures that could not be read", () => {
  const OK = (code = "ABC-002") => molfiles(code);

  it("a content stored while the server was slow is not counted as stored: the missing structure is read again", async () => {
    const ctx = setupCapture();
    ctx.bridge.failHandles.add("bVn8Ak31");
    await showRegistered(ctx);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    expect((ctx.client.last("set_reaction").params as SetReactionParams).reaction.reactants[1]!.molfile).toBeNull();
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult() });
    await settle();
    expect(ctx.capture.status()).toBe(
      "Reaction of ABC-002 saved (10:05). 1 structure could not be read from the page; trying again shortly.",
    );
    // The server answers again; the retry timer runs out.
    ctx.bridge.failHandles.clear();
    ctx.timers.run();
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(2);
    // Only the missing structure was read again.
    expect(ctx.bridge.molfileCalls).toEqual(["bVn8Yg21", "bVn8Ak31", "bVn8Ak31"]);
    const params = ctx.client.last("set_reaction").params as SetReactionParams;
    expect(params.reaction).toEqual(toReactionData(page("ABC-002"), molfiles("ABC-002")));
    expect(likeGolden(params.reaction, "ABC-002")).toEqual(golden.experiments["ABC-002"]!.reaction);
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult() });
    await settle();
    expect(ctx.capture.status()).toBe("Reaction of ABC-002 saved (10:05).");
    // Now it is stored: neither a page change nor a Create ID sends it again.
    await ctx.pageChanged();
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(2);
    expect(OK()["bVn8Ak31"]).toBe(params.reaction.reactants[1]!.molfile);
  });

  it("the mirror tries a bounded number of times; a Create ID and showing the experiment again try once more", async () => {
    const ctx = setupCapture();
    ctx.bridge.failHandles.add("bVn8Ak31");
    await showRegistered(ctx);
    for (let i = 1; i <= MAX_STRUCTURE_RETRIES; i++) {
      expect(ctx.client.callsOf("set_reaction")).toHaveLength(i);
      ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult({ changed: i === 1 }) });
      await settle();
      await ctx.pageChanged();
    }
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(MAX_STRUCTURE_RETRIES);
    expect(ctx.capture.status()).toContain("tried again when the experiment is shown again or on Create ID");
    for (let i = 0; i < 3; i++) await ctx.pageChanged();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(MAX_STRUCTURE_RETRIES);
    // Create ID (same content) tries again.
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(MAX_STRUCTURE_RETRIES + 1);
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult({ changed: false }) });
    await settle();
    // Another experiment, then this one again: tried again.
    ctx.capture.setContext({ experiment: { ...ABC002, ref: "999", code: "ABC-999" }, registered: false });
    await showRegistered(ctx);
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(MAX_STRUCTURE_RETRIES + 2);
    // The structure read the first time was kept, never read again.
    expect(ctx.bridge.molfileCalls.filter((h) => h === "bVn8Yg21")).toHaveLength(1);
  });

  it("a structure that cannot be stored (too large) does not make the content incomplete", async () => {
    const ctx = setupCapture();
    const read = ctx.bridge.molfile.bind(ctx.bridge);
    ctx.bridge.molfile = async (domId: string) =>
      domId === "bVn8Ak31" ? { ok: false, code: "too_large", message: "The structure is too large." } : read(domId);
    await showRegistered(ctx);
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult() });
    await settle();
    expect(ctx.capture.status()).toBe("Reaction of ABC-002 saved (10:05).");
    await ctx.pageChanged();
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
  });
});

describe("reaction capture: request size", () => {
  // Legal molfile texts (newlines only); each newline takes two bytes in JSON.
  const big = (c: string, lines: number) => `${c}\n`.repeat(lines);

  it("fitSetReaction leaves a small request as it is", () => {
    const params = { experiment_ref: "1", reaction: toReactionData(page("ABC-002"), molfiles("ABC-002")) };
    expect(fitSetReaction(params)).toEqual({ params, dropped: 0 });
    expect(fitSetReaction(params)!.params).toBe(params);
  });

  it("fitSetReaction drops the largest structures first, only as many as needed, without changing its input", () => {
    const reaction = toReactionData(page("ABC-002"), { bVn8Yg21: big("A", 240_000), bVn8Ak31: big("B", 200_000) });
    const params = { experiment_ref: "1", reaction };
    expect(jsonBytes(params)).toBeGreaterThan(1024 * 1024);
    const fitted = fitSetReaction(params)!;
    expect(fitted.dropped).toBe(1);
    expect(fitted.params.reaction.reactants[0]!.molfile).toBeNull();
    expect(fitted.params.reaction.reactants[1]!.molfile).toBe(big("B", 200_000));
    expect(jsonBytes(fitted.params)).toBeLessThanOrEqual(MAX_SET_REACTION_BYTES);
    expect(reaction.reactants[0]!.molfile).toBe(big("A", 240_000));
    // Too large even without any structure: null.
    expect(fitSetReaction(params, 200)).toBeNull();
  });

  it("never sends a request over the host's frame limit; says which structures were left out", async () => {
    const mols = { bVn8Yg21: big("A", 240_000), bVn8Ak31: big("B", 200_000) };
    const ctx = setupCapture(page("ABC-002"), mols);
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
    const params = ctx.client.last("set_reaction").params as SetReactionParams;
    expect(jsonBytes({ id: "x".repeat(64), v: 99, op: "set_reaction", params })).toBeLessThanOrEqual(1024 * 1024);
    expect(params.reaction.reactants[0]!.molfile).toBeNull();
    expect(params.reaction.reactants[1]!.molfile).toBe(mols.bVn8Ak31);
    ctx.client.last("set_reaction").resolve({ ok: true, result: setReactionResult() });
    await settle();
    expect(ctx.capture.status()).toBe(
      "Reaction of ABC-002 saved (10:05). 1 structure was left out: the reaction was too large to send.",
    );
    // The same content is not sent again.
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.client.callsOf("set_reaction")).toHaveLength(1);
  });
});

// ------------------------------------------------------------------ products, extra columns, details

const pageProduct = (row: number, over: Partial<PageProduct> = {}): PageProduct => ({
  row,
  handle: `prod${row}`,
  smiles: "C[C@H](NCc1ccc(cc1)-c1ccccc1)c1ccccc1",
  name: "Amine product",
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
  ...over,
});

const filledDetails = (): PageDetails => ({
  title: "Reductive amination of ABC-001",
  carriedOutBy: "Alex Example",
  created: "2026-03-05T09:07:02-05:00",
  labJournal: "ABC",
  project: "Catalysis",
  reactionType: "Chemical reaction",
  reactionStatus: "completed",
  documentStatus: "open",
  duration: "16",
  pressure: "1.2",
  pressureUnit: "bar",
  pressureAtTemperature: null,
  pressureAtTemperatureUnit: "bar",
  gas: "N2",
  productRetained: true,
  procedure: "Line one.\r\n\tIndented line two.\u0001",
  observation: "Colourless.",
  theoreticalBackground: null,
  safety: {
    overnight: true,
    reflux: false,
    heatingStirring: false,
    vacuumPump: false,
    cryostat: false,
    gasPressure: "0.5",
    gasPressureUnit: "bar",
    room: "Lab 101",
    hood: "Hood 3",
    electricalOther: null,
    specialRisks: "Corrosive.\nWork in the hood.",
    howToQuench: "Add water slowly.",
    notes: null,
  },
});

/** ABC-002 with a products grid and the experiment's other fields. */
function fullPage(): PageReaction {
  const p = page("ABC-002");
  p.concentrationUnit = "%";
  p.productUnits = { n: "mmol", m: "mg" };
  p.products = [pageProduct(1), pageProduct(2, { handle: "prod2", name: "C13H12O", smiles: "OCc1ccc(cc1)-c1ccccc1", grade: null, yieldIsolated: null, yieldAnalytical: "5" })];
  p.details = filledDetails();
  return p;
}
const fullMolfiles = () => ({ ...molfiles("ABC-002"), prod1: "product one\n  molfile\n", prod2: "product two\n  molfile\n" });

/** A module-level tuple of strings of protocol.py, e.g. PRODUCT_KEYS. */
function pythonTuple(name: string): string[] {
  const python = readFileSync(join(here, "..", "..", "src", "compound_registry", "protocol.py"), "utf8");
  const found = new RegExp(`^${name}\\s*=\\s*\\(([^)]*)\\)`, "m").exec(python);
  expect(found, `${name} in protocol.py`).not.toBeNull();
  return [...found![1]!.matchAll(/["']([^"']+)["']/g)].map((m) => m[1]!);
}

describe("toReactionData: products, extra columns and the experiment's other fields", () => {
  it("sends exactly the keys protocol.py documents", () => {
    const data = toReactionData(fullPage(), fullMolfiles());
    const sorted = (keys: string[]) => [...keys].sort();
    expect(sorted(Object.keys(data))).toEqual(sorted(pythonTuple("REACTION_KEYS")));
    for (const c of [...data.reactants]) {
      expect(sorted(Object.keys(c))).toEqual(sorted(pythonTuple("COMPONENT_KEYS")));
      expect(sorted(Object.keys(c.actual!))).toEqual(sorted(pythonTuple("AMOUNT_KEYS")));
    }
    for (const p of data.products) expect(sorted(Object.keys(p))).toEqual(sorted(pythonTuple("PRODUCT_KEYS")));
    expect(sorted(Object.keys(data.details!))).toEqual(sorted(pythonTuple("DETAILS_KEYS")));
    expect(sorted(Object.keys(data.details!.safety!))).toEqual(sorted(pythonTuple("SAFETY_KEYS")));
  });

  it("gives each reactant its extra columns", () => {
    const data = toReactionData(fullPage(), fullMolfiles());
    expect(data.reactants[1]).toMatchObject({
      eln_smiles: "C[C@H](N)c1ccccc1",
      mw: 121.18,
      concentration: 98,
      concentration_unit: "%",
      density: 0.952,
      comment: "freshly distilled",
      remaining_percent: 92,
      container: "25 ml / 18.4 ml - Lab 101, shelf B2",
      container_code: "10000042",
      chemical_ref: "3021",
      hazard_codes: "GHS07,GHS05",
      h_statements: "302-312-314",
    });
    expect(data.reactants[0]).toMatchObject({ mw: 182.22, concentration: null, container: null, chemical_ref: null });
    // Without the fields on the page: nothing to send.
    expect(toReactionData(page("ABC-002"), molfiles("ABC-002"))).toMatchObject({ products: [], details: null });
  });

  it("gives every product row, with its structure and the grid's units", () => {
    const data = toReactionData(fullPage(), fullMolfiles());
    expect(data.products).toEqual([
      {
        row: 1,
        name: "Amine product",
        formula: "C21H21N",
        cas: null,
        molfile: "product one\n  molfile\n",
        eln_smiles: "C[C@H](NCc1ccc(cc1)-c1ccccc1)c1ccccc1",
        mw: 287.41,
        eq: 1,
        n: 8.232,
        n_unit: "mmol",
        m: 1802,
        m_unit: "mg",
        grade: 95,
        yield_analytical: null,
        yield_isolated: 72,
        comment: "white solid",
        lot_no: "L-0001",
        hazard_codes: "GHS07",
        h_statements: "315-319",
        p_statements: "261-280",
      },
      expect.objectContaining({ row: 2, name: "C13H12O", molfile: "product two\n  molfile\n", grade: null, yield_analytical: 5, yield_isolated: null }),
    ]);
    // A structure not read: null. A long SMILES is sent whole, up to MAX_REACTION_LONG_TEXT; longer: null, never clipped.
    const p = fullPage();
    const long = "C".repeat(MAX_REACTION_TEXT * 3);
    p.products[0]!.smiles = long;
    p.reactants[0]!.smiles = long;
    const partial = toReactionData(p, molfiles("ABC-002"));
    expect(partial.products[0]).toMatchObject({ molfile: null, eln_smiles: long });
    expect(partial.reactants[0]!.eln_smiles).toBe(long);
    p.products[0]!.smiles = "C".repeat(MAX_REACTION_LONG_TEXT);
    expect(toReactionData(p, {}).products[0]!.eln_smiles).toHaveLength(MAX_REACTION_LONG_TEXT);
    p.products[0]!.smiles = "C".repeat(MAX_REACTION_LONG_TEXT + 1);
    p.reactants[0]!.smiles = "CC\u0001C";
    const refused = toReactionData(p, {});
    expect(refused.products[0]!.eln_smiles).toBeNull();
    expect(refused.reactants[0]!.eln_smiles).toBeNull();
    // Other one-line texts keep their limit.
    p.products[0]!.name = "n".repeat(MAX_REACTION_TEXT + 10);
    expect(toReactionData(p, {}).products[0]!.name).toHaveLength(MAX_REACTION_TEXT);
    p.products = Array.from({ length: MAX_REACTION_ROWS + 3 }, (_, i) => pageProduct(i + 1));
    expect(toReactionData(p, {}).products).toHaveLength(MAX_REACTION_ROWS);
  });

  it("gives the experiment's other fields: one-line texts, long texts with their line breaks, flags", () => {
    const data = toReactionData(fullPage(), fullMolfiles());
    expect(data.details).toEqual({
      title: "Reductive amination of ABC-001",
      carried_out_by: "Alex Example",
      created: "2026-03-05T09:07:02-05:00",
      lab_journal: "ABC",
      project: "Catalysis",
      reaction_type: "Chemical reaction",
      reaction_status: "completed",
      document_status: "open",
      duration: "16",
      pressure: "1.2",
      pressure_unit: "bar",
      pressure_at_temperature: null,
      pressure_at_temperature_unit: "bar",
      gas: "N2",
      product_retained: true,
      procedure: "Line one.\n\tIndented line two.",
      observation: "Colourless.",
      theoretical_background: null,
      safety: {
        overnight: true,
        reflux: false,
        heating_stirring: false,
        vacuum_pump: false,
        cryostat: false,
        gas_pressure: "0.5",
        gas_pressure_unit: "bar",
        room: "Lab 101",
        hood: "Hood 3",
        electrical_other: null,
        special_risks: "Corrosive.\nWork in the hood.",
        how_to_quench: "Add water slowly.",
        notes: null,
      },
    });
    const p = fullPage();
    p.details.title = "two\nlines";
    p.details.safety = { ...p.details.safety, overnight: null, reflux: null, heatingStirring: null, vacuumPump: null, cryostat: null, gasPressure: null, gasPressureUnit: null, room: null, hood: null, specialRisks: null, howToQuench: null };
    const d = toReactionData(p, {}).details!;
    expect(d.title).toBe("two lines");
    expect(d.safety).toBeNull();
  });

  it("passes the created date only in the documented form", () => {
    for (const ok of ["2026-11-18T18:48:23+01:00", "2026-03-05T09:07:02-05:00", "2024-02-29T00:00:00+00:00", "2026-12-31T23:59:59+05:30"]) {
      expect(createdText(ok)).toBe(ok);
    }
    for (const bad of ["", "Mar 5, 2026", "2026-11-18T18:48:23Z", "2026-11-18T18:48:23.000+01:00", "2026-11-18 18:48:23+01:00",
      "2026-13-01T00:00:00+01:00", "2025-02-29T00:00:00+01:00", "2026-11-18T24:00:00+01:00", "2026-11-18T18:48:23+24:00", null, undefined]) {
      expect(createdText(bad)).toBeNull();
    }
    const p = fullPage();
    p.details.created = "Mar 5, 2026";
    expect(toReactionData(p, {}).details!.created).toBeNull();
  });

  it("keeps line breaks and tabs in a long text, nothing else", () => {
    expect(reactionLongText("  a\r\nb\rc\n\n\td\u0000\u0007e\u007f  ")).toBe("a\nb\nc\n\n\tde");
    expect(reactionLongText(" \n\t ")).toBeNull();
    expect(reactionLongText(null)).toBeNull();
    expect(reactionLongText("x".repeat(MAX_REACTION_LONG_TEXT + 5))!.length).toBe(MAX_REACTION_LONG_TEXT);
  });

  it("reads the products' structures too, after the reactants and reagents", () => {
    const p = fullPage();
    p.reagents = [{ ...p.reactants[1]!, row: 1, handle: "reag1" }];
    p.products.push(pageProduct(3, { handle: "bVn8Yg21" }), pageProduct(4, { handle: null }));
    expect(rowHandles(p)).toEqual(["bVn8Yg21", "bVn8Ak31", "reag1", "prod1", "prod2"]);
  });

  it("the signature ignores the products' handles but not their content", () => {
    const a = fullPage();
    const b = clone(a);
    b.products[0]!.handle = "otherId";
    expect(reactionSignature(b)).toBe(reactionSignature(a));
    b.products[0]!.yieldIsolated = "73";
    expect(reactionSignature(b)).not.toBe(reactionSignature(a));
    const c = clone(a);
    c.details.procedure = "Something else.";
    expect(reactionSignature(c)).not.toBe(reactionSignature(a));
  });

  it("fitSetReaction drops a product's structure too when it is the largest", () => {
    const big = (ch: string, lines: number) => `${ch}\n`.repeat(lines);
    const reaction = toReactionData(fullPage(), { bVn8Yg21: big("A", 50_000), bVn8Ak31: big("B", 80_000), prod1: big("P", 240_000), prod2: big("Q", 60_000) });
    const params = { experiment_ref: "1", reaction };
    const fitted = fitSetReaction(params)!;
    expect(fitted.dropped).toBe(1);
    expect(fitted.params.reaction.products[0]!.molfile).toBeNull();
    expect(fitted.params.reaction.products[1]!.molfile).toBe(big("Q", 60_000));
    expect(fitted.params.reaction.reactants[1]!.molfile).toBe(big("B", 80_000));
    expect(reaction.products[0]!.molfile).toBe(big("P", 240_000));
    // Two to drop: the product's and then the largest reactant's.
    const two = fitSetReaction(params, 400_000)!;
    expect(two.dropped).toBe(2);
    expect(two.params.reaction.products[0]!.molfile).toBeNull();
    expect(two.params.reaction.reactants[1]!.molfile).toBeNull();
  });

  it("the capture reads and sends the products' structures and the other fields", async () => {
    const ctx = setupCapture(fullPage(), fullMolfiles());
    ctx.capture.setContext({ experiment: ABC002, registered: false });
    ctx.capture.afterCreate(ABC002);
    await settle();
    expect(ctx.bridge.molfileCalls).toEqual(["bVn8Yg21", "bVn8Ak31", "prod1", "prod2"]);
    const params = ctx.client.last("set_reaction").params as SetReactionParams;
    expect(params.reaction).toEqual(toReactionData(fullPage(), fullMolfiles()));
    expect(params.reaction.products.map((p) => p.molfile)).toEqual(["product one\n  molfile\n", "product two\n  molfile\n"]);
    expect(params.reaction.details?.procedure).toBe("Line one.\n\tIndented line two.");
  });
});
