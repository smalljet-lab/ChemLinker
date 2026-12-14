import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { describe, expect, it } from "vitest";

// The MestReNova add-on is a QtScript file; its pure helpers are tested here by running the file in a
// node context with just enough stubs of the MestReNova globals it touches while loading.

const SCRIPT = join(dirname(fileURLToPath(import.meta.url)), "../../src/compound_registry/mnova_addon/compoundRegistry.qs");

interface Link {
  crude?: boolean;
  purification?: boolean;
  side_product?: boolean;
}
interface Doc {
  name: string;
  path?: string;
  modified?: string;
  kind?: string;
}
interface Group {
  kind: string;
  title: string;
  documents: Doc[];
}
interface Candidate extends Link {
  full_id: string;
  match: { file_label?: string; experiment_ref?: string };
  [key: string]: unknown;
}
interface FakeWidget {
  text: string;
  checked: boolean;
  visible: boolean;
  currentIndex: number;
  toggled: { connect: (cb: (on: boolean) => void) => void; fire: (on: boolean) => void };
  clicked: { connect: (cb: () => void) => void; fire: () => void };
  addItem: () => void;
  setIcon: () => void;
  setFocus: () => void;
}
interface FakeUi {
  widgets: Record<string, FakeWidget>;
  accept: () => void;
  reject: () => void;
  exec: () => number;
}
interface Registry {
  documentOnly: (link: Link | null | undefined) => boolean;
  kindText: (link: Link | null | undefined) => string;
  targetPath: (doc: { name?: string }, dir: string, candidate: Candidate) => { dir: string; path: string };
  documentGroups: (docs: Doc[]) => Group[];
  documentsUi: (compound: { core_stereo_id: string; documents: Doc[] }, groups: Group[]) => string;
  dialogUi: () => string;
  xml: (text: string) => string;
  choose: (...args: unknown[]) => (Candidate & { search?: string }) | null;
  chooseDocument: (compound: { core_stereo_id: string; documents: Doc[] }) => Doc | null;
  execDialog: (ui: FakeUi) => number;
}

interface Loaded {
  reg: Registry;
  existing: Set<string>;
  loaded: string[];
  context: vm.Context;
}

function load(): Loaded {
  const existing = new Set<string>();
  const loaded: string[] = [];
  const context = vm.createContext({
    Application: {
      engine: "cpp",
      mainWindow: { installEventHandler: () => undefined },
      loadUi: (xml: string) => {
        loaded.push(xml);
        return (context as { __ui: FakeUi }).__ui;
      },
      createUuid: () => "{00000000-0000-0000-0000-000000000000}",
    },
    MnUi: { compoundRegistry: {} },
    File: { exists: (path: string) => existing.has(path) },
    settings: { value: () => "", setValue: () => undefined },
    MessageBox: { information: () => undefined, warning: () => undefined, critical: () => undefined },
  });
  vm.runInContext(readFileSync(SCRIPT, "utf8"), context, { filename: "compoundRegistry.qs" });
  const reg = vm.runInContext("compoundRegistry", context) as Registry;
  return { reg, existing, loaded, context };
}

function fakeWidget(): FakeWidget {
  const toggled: Array<(on: boolean) => void> = [];
  const clicked: Array<() => void> = [];
  return {
    text: "",
    checked: false,
    visible: true,
    currentIndex: 0,
    toggled: { connect: (cb) => void toggled.push(cb), fire: (on) => toggled.forEach((cb) => cb(on)) },
    clicked: { connect: (cb) => void clicked.push(cb), fire: () => clicked.forEach((cb) => cb()) },
    addItem: () => undefined,
    setIcon: () => undefined,
    setFocus: () => undefined,
  };
}

function fakeUi(onExec: (ui: FakeUi) => void): FakeUi {
  const made: Record<string, FakeWidget> = {};
  const widgets = new Proxy(made, {
    get: (target, name: string) => (target[name] ??= fakeWidget()),
  });
  const ui: FakeUi = {
    widgets,
    accept: () => undefined,
    reject: () => undefined,
    exec: () => {
      onExec(ui);
      return 1;
    },
  };
  return ui;
}

function install(env: Loaded, ui: FakeUi): void {
  (env.context as { __ui?: FakeUi }).__ui = ui;
  env.reg.execDialog = (u) => u.exec();
}

function candidate(extra: Partial<Candidate> = {}, label?: string): Candidate {
  return {
    full_id: "000042_01_001",
    core_stereo_id: "000042_01",
    match: { file_label: label, experiment_ref: "1006" },
    product_index: 1,
    ...extra,
  };
}

function docs(...kinds: Array<string | undefined>): Doc[] {
  return kinds.map((kind, i) => ({ name: `d${i}_${kind ?? "none"}.mnova`, modified: `2026-01-0${i + 1}T10:00:00`, kind }));
}

function count(text: string, part: string): number {
  return text.split(part).length - 1;
}

/** A very small well-formedness check: every opening tag is closed by the matching tag, in order. */
function assertWellFormed(xml: string): void {
  const stack: string[] = [];
  const body = xml.replace(/^<\?xml[^>]*\?>/, "");
  for (const match of body.matchAll(/<(\/?)([A-Za-z][\w.-]*)((?:\s+[\w:.-]+="[^"<]*")*)\s*(\/?)>/g)) {
    const [, closing, name, , selfClosing] = match;
    if (selfClosing) continue;
    if (closing) {
      expect(stack.pop()).toBe(name);
    } else {
      stack.push(name as string);
    }
  }
  expect(stack).toEqual([]);
  // no stray markup characters outside tags and attributes
  expect(body.replace(/<[^>]*>/g, "")).not.toMatch(/[<>]/);
}

describe("MestReNova add-on: link marks", () => {
  it("loads in a stubbed MestReNova", () => {
    expect(typeof load().reg.documentGroups).toBe("function");
  });

  it("documentOnly is true for crude, in purification or side product, in any combination", () => {
    const { reg } = load();
    expect(reg.documentOnly(null)).toBe(false);
    expect(reg.documentOnly(undefined)).toBe(false);
    expect(reg.documentOnly({})).toBe(false);
    expect(reg.documentOnly({ crude: false, purification: false, side_product: false })).toBe(false);
    expect(reg.documentOnly({ crude: true })).toBe(true);
    expect(reg.documentOnly({ purification: true })).toBe(true);
    expect(reg.documentOnly({ side_product: true })).toBe(true);
    expect(reg.documentOnly({ purification: true, side_product: true })).toBe(true);
    expect(reg.documentOnly({ crude: true, side_product: true })).toBe(true);
  });

  it("kindText names the document-only kinds and is empty for a full spectrum", () => {
    const { reg } = load();
    expect(reg.kindText(null)).toBe("");
    expect(reg.kindText({})).toBe("");
    expect(reg.kindText({ crude: false, purification: false, side_product: false })).toBe("");
    expect(reg.kindText({ crude: true })).toBe("a crude spectrum");
    expect(reg.kindText({ side_product: true })).toBe("a spectrum of an undesired side product");
    expect(reg.kindText({ crude: true, side_product: true })).toBe("a crude spectrum of an undesired side product");
    expect(reg.kindText({ purification: true })).toBe("a spectrum in purification");
    expect(reg.kindText({ purification: true, side_product: true })).toBe(
      "a spectrum of an undesired side product in purification",
    );
  });
});

describe("MestReNova add-on: targetPath", () => {
  const dir = "C:\\registry\\compounds\\000042_01";
  const base = "C:/registry/compounds/000042_01/000042_01_001";

  it.each([
    [{}, "", ""],
    [{ crude: true }, "", "_crude"],
    [{ purification: true }, "", "_purif"],
    [{ side_product: true }, "", "_side"],
    [{ purification: true, side_product: true }, "", "_purif_side"],
    [{ crude: true, side_product: true }, "", "_crude_side"],
    [{}, "FC1", "_FC1"],
    [{ crude: true }, "FC1", "_FC1_crude"],
    [{ purification: true }, "FC1", "_FC1_purif"],
    [{ purification: true, side_product: true }, "FC1", "_FC1_purif_side"],
    [{ crude: true, side_product: true }, "FC1", "_FC1_crude_side"],
  ])("marks %j with label %j gives the stem suffix %j", (marks, label, suffix) => {
    const { reg } = load();
    const result = reg.targetPath({ name: "x.mnova" }, dir, candidate(marks, label || undefined));
    expect(result.dir).toBe("C:/registry/compounds/000042_01");
    expect(result.path).toBe(`${base}${suffix}.mnova`);
  });

  it("numbers the file when it exists and names it _2, _3 ...", () => {
    const { reg, existing } = load();
    const first = `${base}_FC1_purif.mnova`;
    existing.add(first);
    expect(reg.targetPath({ name: "x.mnova" }, dir, candidate({ purification: true }, "FC1")).path).toBe(
      `${base}_FC1_purif_2.mnova`,
    );
    existing.add(`${base}_FC1_purif_2.mnova`);
    expect(reg.targetPath({ name: "x.mnova" }, dir, candidate({ purification: true }, "FC1")).path).toBe(
      `${base}_FC1_purif_3.mnova`,
    );
  });

  it("reuses the file the document already is", () => {
    const { reg, existing } = load();
    const path = `${base}_purif.mnova`;
    existing.add(path);
    expect(reg.targetPath({ name: path.toUpperCase().replace(/\//g, "\\") }, dir, candidate({ purification: true })).path).toBe(
      path,
    );
  });
});

describe("MestReNova add-on: library documents grouped by kind", () => {
  it("documentGroups keeps the fixed order and titles, hides empty groups and keeps the input order", () => {
    const { reg } = load();
    const input = docs("side_product", "pure", "purification", "crude", "pure", "side_product", "crude");
    const groups = reg.documentGroups(input);
    expect(groups.map((g) => [g.kind, g.title])).toEqual([
      ["pure", "Pure spectra"],
      ["crude", "Crude spectra"],
      ["purification", "In purification"],
      ["side_product", "Undesired side products"],
    ]);
    expect(groups.map((g) => g.documents.map((d) => d.name))).toEqual([
      ["d1_pure.mnova", "d4_pure.mnova"],
      ["d3_crude.mnova", "d6_crude.mnova"],
      ["d2_purification.mnova"],
      ["d0_side_product.mnova", "d5_side_product.mnova"],
    ]);
  });

  it("documentGroups shows only the groups that have documents", () => {
    const { reg } = load();
    expect(reg.documentGroups([])).toEqual([]);
    expect(reg.documentGroups(docs("purification")).map((g) => g.kind)).toEqual(["purification"]);
    expect(reg.documentGroups(docs("side_product", "crude")).map((g) => g.kind)).toEqual(["crude", "side_product"]);
  });

  it("documentGroups counts a missing or unknown kind as pure", () => {
    const { reg } = load();
    const groups = reg.documentGroups(docs(undefined, "crude", "mystery", "pure"));
    expect(groups.map((g) => g.kind)).toEqual(["pure", "crude"]);
    expect(groups[0]?.documents.map((d) => d.name)).toEqual(["d0_none.mnova", "d2_mystery.mnova", "d3_pure.mnova"]);
  });

  const compound = { core_stereo_id: "000042_01", documents: docs("pure", "crude", "crude", "purification", "side_product") };

  it("documentsUi builds the dialog of the groups", () => {
    const { reg } = load();
    const groups = reg.documentGroups(compound.documents);
    const xml = reg.documentsUi(compound, groups);
    expect(xml.startsWith("<?xml")).toBe(true);
    expect(xml).toContain("NMR documents of 000042_01");
    expect(xml).toContain("5 documents are saved for this compound (newest first in each group). Which one?");
    expect(xml).toContain('name="pbCancel"');
    expect(xml).toContain("Back");
    expect(xml).toContain("QScrollArea");
    for (const [g, group] of groups.entries()) {
      expect(count(xml, `name="head${g}"`)).toBe(1);
      expect(xml).toContain(reg.xml(group.title));
      for (const d of group.documents.keys()) {
        expect(count(xml, `name="doc${g}_${d}"`)).toBe(1);
      }
    }
    expect(xml).not.toContain('name="head4"');
    expect(xml).not.toContain('name="doc1_2"');
    expect(count(xml, 'class="QPushButton" name="doc')).toBe(5);
    assertWellFormed(xml);
  });

  it("documentsUi escapes the text it puts into the XML", () => {
    const { reg } = load();
    const odd = { core_stereo_id: 'A<&>"B', documents: docs("pure", "crude") };
    const xml = reg.documentsUi(odd, reg.documentGroups(odd.documents));
    expect(xml).toContain("NMR documents of A&lt;&amp;&gt;&quot;B");
    expect(xml).not.toContain('A<&>"B');
    assertWellFormed(xml);
  });

  it("documentsUi of one group has one heading", () => {
    const { reg } = load();
    const one = { core_stereo_id: "000042_01", documents: docs("purification", "purification") };
    const xml = reg.documentsUi(one, reg.documentGroups(one.documents));
    expect(xml).toContain("In purification");
    expect(xml).toContain('name="head0"');
    expect(xml).not.toContain('name="head1"');
    expect(count(xml, 'name="doc0_')).toBe(2);
    assertWellFormed(xml);
  });

  it("chooseDocument returns a single document without a dialog", () => {
    const env = load();
    const only = docs("crude");
    expect(env.reg.chooseDocument({ core_stereo_id: "000042_01", documents: only })).toBe(only[0]);
    expect(env.loaded).toEqual([]);
  });

  it("chooseDocument returns the document whose button is clicked", () => {
    const env = load();
    let accepted = 0;
    const ui = fakeUi((u) => u.widgets["doc2_0"]?.clicked.fire());
    ui.accept = () => void accepted++;
    install(env, ui);
    // groups: pure [d0], crude [d1, d2], purification [d3], side_product [d4]; doc2_0 is the purification one
    const chosen = env.reg.chooseDocument(compound);
    expect(chosen?.name).toBe("d3_purification.mnova");
    expect(accepted).toBe(1);
    expect(env.loaded).toHaveLength(1);
    expect(env.loaded[0]).toContain("NMR documents of 000042_01");
  });

  it("chooseDocument returns null when the dialog is cancelled", () => {
    const env = load();
    let rejected = 0;
    const ui = fakeUi((u) => u.widgets["pbCancel"]?.clicked.fire());
    ui.reject = () => void rejected++;
    install(env, ui);
    expect(env.reg.chooseDocument(compound)).toBeNull();
    expect(rejected).toBe(1);
  });
});

describe("MestReNova add-on: link dialog", () => {
  it("has a chkPurif box between chkCrude and chkSide", () => {
    const { reg } = load();
    const xml = reg.dialogUi();
    const crude = xml.indexOf('name="chkCrude"');
    const purif = xml.indexOf('name="chkPurif"');
    const side = xml.indexOf('name="chkSide"');
    expect(crude).toBeGreaterThan(-1);
    expect(purif).toBeGreaterThan(crude);
    expect(side).toBeGreaterThan(purif);
    expect(xml).toContain("In purification (only the document is saved: no PDF, no report)");
    expect(xml).toContain('class="QCheckBox" name="chkPurif"');
    assertWellFormed(xml);
  });

  /** Runs `choose` against fake widgets; `during` plays with the widgets while the dialog is open. */
  function run(args: { crude?: boolean; side?: boolean; purif?: boolean }, during: (w: Record<string, FakeWidget>) => void) {
    const env = load();
    const target = candidate({}, "FC1");
    const ui = fakeUi((u) => {
      during(u.widgets);
      u.widgets["tb0"]?.clicked.fire();
    });
    install(env, ui);
    const chosen = env.reg.choose("title", [target], "C:/registry", "", "", args.crude, args.side, args.purif);
    return { chosen, ui, target };
  }

  it("starts with the boxes as asked and returns the three marks", () => {
    let seen: Record<string, boolean> = {};
    const { chosen } = run({ side: true, purif: true }, (w) => {
      seen = { crude: w["chkCrude"]!.checked, purif: w["chkPurif"]!.checked, side: w["chkSide"]!.checked };
    });
    expect(seen).toEqual({ crude: false, purif: true, side: true });
    expect(chosen).toMatchObject({ crude: false, purification: true, side_product: true });
  });

  it("returns false marks when nothing is ticked", () => {
    const { chosen } = run({}, () => undefined);
    expect(chosen).toMatchObject({ crude: false, purification: false, side_product: false });
  });

  it("lets crude win when both crude and purification are asked", () => {
    let seen: Record<string, boolean> = {};
    const { chosen } = run({ crude: true, purif: true }, (w) => {
      seen = { crude: w["chkCrude"]!.checked, purif: w["chkPurif"]!.checked };
    });
    expect(seen).toEqual({ crude: true, purif: false });
    expect(chosen).toMatchObject({ crude: true, purification: false });
  });

  it("unticks In purification when Crude is ticked, and the other way round", () => {
    const first = run({ purif: true }, (w) => {
      w["chkCrude"]!.checked = true;
      w["chkCrude"]!.toggled.fire(true);
    });
    expect(first.chosen).toMatchObject({ crude: true, purification: false });
    const second = run({ crude: true }, (w) => {
      w["chkPurif"]!.checked = true;
      w["chkPurif"]!.toggled.fire(true);
    });
    expect(second.chosen).toMatchObject({ crude: false, purification: true });
  });

  it("keeps the other box when one is unticked, and leaves Undesired side product alone", () => {
    const { chosen } = run({ side: true, purif: true }, (w) => {
      w["chkCrude"]!.checked = false;
      w["chkCrude"]!.toggled.fire(false);
      w["chkPurif"]!.checked = false;
      w["chkPurif"]!.toggled.fire(false);
    });
    expect(chosen).toMatchObject({ crude: false, purification: false, side_product: true });
    const ticked = run({ side: true }, (w) => {
      w["chkPurif"]!.checked = true;
      w["chkPurif"]!.toggled.fire(true);
    });
    expect(ticked.chosen).toMatchObject({ purification: true, side_product: true });
  });
});
