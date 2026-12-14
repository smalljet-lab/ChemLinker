// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import type { StructureEditor } from "../src/compounds/editor";
import { mountCompoundsPage, type CompoundsPageHandle } from "../src/compounds/page";
import {
  filterRows,
  naturalCompare,
  nextSort,
  publicationCountLine,
  publicationCsv,
  publicationTsv,
  sortRows,
  shortMissingLabel,
} from "../src/compounds/publication";
import {
  MAX_PUBLICATION_PAGE_SIZE,
  SITE_ORIGIN,
  type PublicationRow,
  type PublicationsParams,
  type PublicationsResult,
} from "../src/shared/protocol";
import { completePublicationState, fullPublicationData, publicationRow, publicationState } from "./publication-fixtures";
import { FakeClient, compoundsResult, flush, pingResult } from "./helpers";

class NoEditor implements StructureEditor {
  getMolfile(): string | null {
    return null;
  }
  setMolfile(): void {}
  clear(): void {}
  destroy(): void {}
}

function result(items: PublicationRow[], over: Partial<PublicationsResult> = {}): PublicationsResult {
  return { total: items.length, complete: items.filter((r) => r.status.complete).length, offset: 0, limit: MAX_PUBLICATION_PAGE_SIZE, items, warnings: [], ...over };
}

const complete = (id: string, over = {}, name: string | null = null) => publicationRow(completePublicationState({ id, ...over }), name);
/** HRMS, Rf and IR entered; the rest missing; the mp missing. */
function partial(id: string, over = {}): PublicationRow {
  const base = publicationState({ id, selected: true, data: fullPublicationData(), ...over });
  const status = {
    complete: false,
    groups: { ...base.status.groups, hrms: "ok", rf: "ok", ir: "ok" } as typeof base.status.groups,
    missing: base.status.missing.filter((m) => !["hrms", "rf", "ir"].includes(m.group)),
  };
  return publicationRow({ ...base, status });
}

let handle: CompoundsPageHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  document.body.replaceChildren();
});

async function mount() {
  const client = new FakeClient();
  const root = document.createElement("div");
  document.body.append(root);
  const copyText = vi.fn(async (_text: string) => {});
  const downloads: { name: string; text: string; type: string }[] = [];
  handle = mountCompoundsPage({
    doc: document,
    root,
    client,
    copyText,
    createEditor: () => new NoEditor(),
    downloadText: (name, text, type) => downloads.push({ name, text, type }),
  });
  client.last("ping").resolve({ ok: true, result: pingResult() });
  client.last("compounds").resolve({ ok: true, result: compoundsResult() });
  await flush();
  return { client, root, copyText, downloads };
}
type Ctx = Awaited<ReturnType<typeof mount>>;

function button(root: HTMLElement, text: string): HTMLButtonElement {
  const found = Array.from(root.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent === text);
  if (!found) throw new Error(`no button ${text}`);
  return found;
}
async function open(ctx: Ctx, res: PublicationsResult) {
  button(ctx.root, "Publication").click();
  ctx.client.last("publications").resolve({ ok: true, result: res });
  await flush();
}
const rows = (root: HTMLElement) => Array.from(root.querySelectorAll<HTMLTableRowElement>("table.publication-table tbody tr"));
const ids = (root: HTMLElement) => rows(root).map((r) => r.dataset.id);
const count = (root: HTMLElement) => root.querySelector(".publication-count")!.textContent;
const header = (root: HTMLElement, title: string) =>
  Array.from(root.querySelectorAll<HTMLTableCellElement>("table.publication-table th")).find((th) => th.textContent!.startsWith(title))!;
function sortBy(root: HTMLElement, title: string) {
  header(root, title).querySelector("button")!.click();
}
function typeFilter(root: HTMLElement, text: string) {
  const input = root.querySelector<HTMLInputElement>("#publication-filter")!;
  input.value = text;
  input.dispatchEvent(new Event("input"));
}

describe("publication view: loading", () => {
  it("opens with the tab and asks for the selected batches", async () => {
    const ctx = await mount();
    expect(ctx.client.callsOf("publications")).toHaveLength(0);
    const tab = button(ctx.root, "Publication");
    tab.click();
    expect(tab.getAttribute("aria-pressed")).toBe("true");
    expect(ctx.root.querySelector<HTMLElement>("#view-publication")!.hidden).toBe(false);
    expect(ctx.root.querySelector<HTMLElement>("#view-compounds")!.hidden).toBe(true);
    expect(ctx.client.last("publications").params as PublicationsParams).toEqual({
      selected_only: true,
      offset: 0,
      limit: MAX_PUBLICATION_PAGE_SIZE,
    });
    expect(count(ctx.root)).toBe("Loading compounds…");
  });

  it("loads every page when there are more rows than one page", async () => {
    const ctx = await mount();
    button(ctx.root, "Publication").click();
    ctx.client.last("publications").resolve({ ok: true, result: result([complete("A_01_001")], { total: 2 }) });
    await flush();
    expect((ctx.client.last("publications").params as PublicationsParams).offset).toBe(1);
    ctx.client.last("publications").resolve({ ok: true, result: result([complete("B_01_001")], { total: 2, offset: 1 }) });
    await flush();
    expect(ids(ctx.root)).toEqual(["A_01_001", "B_01_001"]);
  });

  it("shows the empty text, an error with Retry, and warnings", async () => {
    const ctx = await mount();
    await open(ctx, result([], { warnings: ["something odd"] }));
    expect(ctx.root.querySelector(".publication-messages .empty-note")!.textContent).toContain("for_publi");
    expect(ctx.root.querySelector(".publication-messages")!.textContent).toContain("something odd");
    expect(ctx.root.querySelector<HTMLElement>("table.publication-table")!.hidden).toBe(true);

    button(ctx.root, "Compounds").click();
    button(ctx.root, "Publication").click();
    ctx.client.last("publications").resolve({ ok: false, error: { code: "host_unavailable", message: "no host" } });
    await flush();
    expect(ctx.root.querySelector(".publication-messages [role=alert]")).not.toBeNull();
    button(ctx.root.querySelector<HTMLElement>("#view-publication")!, "Retry").click();
    expect(ctx.client.callsOf("publications")).toHaveLength(3);
  });
});

describe("publication view: cells", () => {
  it("shows green entered data, red missing items, grey not required", async () => {
    const ctx = await mount();
    const achiralOil = complete(
      "C_01_001",
      {
        optical: { status: "achiral", label: "compound achiral" },
        data: { ...fullPublicationData(), appearance: { state: "oil", color: "colorless" }, melting_point: { from: null, to: null, decomposes: false } },
        status: {
          complete: true,
          groups: { hrms: "ok", rf: "ok", ir: "ok", rotation: "not_required", appearance: "ok", melting_point: "not_required" },
          missing: [],
        },
      },
      "oily",
    );
    const empty = publicationRow(publicationState({ id: "D_01_001", selected: true }));
    await open(ctx, result([complete("A_01_001", {}, "full"), achiralOil, empty]));
    const [full, oil, none] = rows(ctx.root) as [HTMLTableRowElement, HTMLTableRowElement, HTMLTableRowElement];
    const cell = (tr: HTMLTableRowElement, i: number) => tr.children[i] as HTMLElement;
    // 0 id, 1 name, 2 experiment, 3 status, 4 hrms, 5 rf, 6 ir, 7 rotation, 8 appearance, 9 mp
    expect(cell(full, 3).className).toContain("pub-ok");
    expect(cell(full, 3).textContent).toBe("✓ Complete");
    expect(cell(full, 4).className).toContain("pub-ok");
    expect(cell(full, 4).textContent).toBe("✓ HRMS (ESI) m/z: [M+H]+ calcd for C8H12N+ 122.0964; found 122.0965.");
    expect(cell(full, 5).textContent).toContain("Rf = 0.35 (hexane/EtOAc 4:1)");
    expect(cell(full, 6).textContent).toContain("2957, 1601");
    expect(cell(full, 7).textContent).toContain("[α]D20 = −12.3");
    expect(cell(full, 8).textContent).toContain("white crystalline solid");
    expect(cell(full, 9).textContent).toContain("mp 123–125 °C");

    expect(cell(oil, 7).className).toContain("pub-na");
    expect(cell(oil, 7).textContent).toContain("compound achiral");
    expect(cell(oil, 9).className).toContain("pub-na");
    expect(cell(oil, 9).textContent).toContain("n/a (oil)");

    expect(cell(none, 3).className).toContain("pub-missing");
    expect(cell(none, 3).textContent).toContain("✗ Missing 13");
    expect(cell(none, 4).className).toContain("pub-missing");
    expect(cell(none, 4).textContent).toBe("✗ Missing: method, ion type, found m/z");
    expect(cell(none, 9).textContent).toBe("✗ Missing: Melting point");
  });

  it("lists only the group's own missing items and keeps partial data visible", async () => {
    const ctx = await mount();
    const base = partial("P_01_001");
    const row = {
      ...base,
      data: { ...fullPublicationData(), rf: { value: 0.4, eluent: [] } },
      status: {
        ...base.status,
        groups: { ...base.status.groups, rf: "missing" as const },
        missing: [{ key: "rf.eluent", group: "rf" as const, label: "Rf eluent" }, ...base.status.missing],
      },
    };
    await open(ctx, result([row]));
    const rf = rows(ctx.root)[0]!.children[5] as HTMLElement;
    expect(rf.querySelector(".pub-text")!.textContent).toBe("Missing: eluent");
    expect(rf.querySelector(".pub-partial")!.textContent).toBe("Rf = 0.4");
    const hrms = rows(ctx.root)[0]!.children[4] as HTMLElement;
    expect(hrms.className).toContain("pub-ok");
  });

  it("links the experiment safely, marks retired batches, and sets text only", async () => {
    const ctx = await mount();
    const evil = `<img src=x onerror="window.__pwned=1">`;
    await open(ctx, result([
      complete("A_01_001", { experiment_url: `${SITE_ORIGIN}/startUseCase?pk=4180`, retired: true }, evil),
      complete("B_01_001", { experiment_url: "https://evil.example/x", experiment_code: null }),
    ]));
    const [a, b] = rows(ctx.root);
    const link = a!.querySelector(".exp a")!;
    expect(link.getAttribute("href")).toBe(`${SITE_ORIGIN}/startUseCase?pk=4180`);
    expect(link.getAttribute("target")).toBe("_blank");
    expect(a!.querySelector(".retired")!.textContent).toBe(" (retired)");
    expect(a!.querySelector(".name")!.textContent).toBe(evil);
    expect(a!.querySelector("img")).toBeNull();
    expect(b!.querySelector(".exp a")).toBeNull();
    expect(b!.querySelector(".exp")!.textContent).toBe("[4180]");
  });

  it("an ID opens the compound list with that search", async () => {
    const ctx = await mount();
    await open(ctx, result([complete("A_01_001")]));
    rows(ctx.root)[0]!.querySelector<HTMLButtonElement>(".id button")!.click();
    expect(ctx.root.querySelector<HTMLElement>("#view-compounds")!.hidden).toBe(false);
  });
});

describe("publication view: sort, filter, counts", () => {
  const data = () => [
    complete("EX10_01_001", { experiment_code: "ZZ-1" }, "bravo"),
    partial("EX2_01_001", { experiment_code: "AA-9" }),
    publicationRow(publicationState({ id: "EX1_01_001", selected: true, experiment_code: "MM-5" }), "alpha"),
  ];

  it("sorts by ID naturally by default, with aria-sort on the active header only", async () => {
    const ctx = await mount();
    await open(ctx, result(data()));
    expect(ids(ctx.root)).toEqual(["EX1_01_001", "EX2_01_001", "EX10_01_001"]);
    expect(header(ctx.root, "Compound ID").getAttribute("aria-sort")).toBe("ascending");
    expect(header(ctx.root, "Name").hasAttribute("aria-sort")).toBe(false);
    expect(header(ctx.root, "Name").querySelector("button")).not.toBeNull();
  });

  it("clicking a header sorts, clicking again reverses", async () => {
    const ctx = await mount();
    await open(ctx, result(data()));
    sortBy(ctx.root, "Compound ID");
    expect(ids(ctx.root)).toEqual(["EX10_01_001", "EX2_01_001", "EX1_01_001"]);
    expect(header(ctx.root, "Compound ID").getAttribute("aria-sort")).toBe("descending");
    sortBy(ctx.root, "Experiment");
    expect(ids(ctx.root)).toEqual(["EX2_01_001", "EX1_01_001", "EX10_01_001"]);
    sortBy(ctx.root, "Experiment");
    expect(ids(ctx.root)).toEqual(["EX10_01_001", "EX1_01_001", "EX2_01_001"]);
    expect(header(ctx.root, "Experiment").getAttribute("aria-sort")).toBe("descending");
    expect(header(ctx.root, "Compound ID").hasAttribute("aria-sort")).toBe(false);
  });

  it("status: most missing first, complete last; data columns: missing, then ok", async () => {
    const ctx = await mount();
    await open(ctx, result(data()));
    sortBy(ctx.root, "Status");
    expect(ids(ctx.root)).toEqual(["EX1_01_001", "EX2_01_001", "EX10_01_001"]);
    sortBy(ctx.root, "Status");
    expect(ids(ctx.root)).toEqual(["EX10_01_001", "EX2_01_001", "EX1_01_001"]);
    sortBy(ctx.root, "HRMS");
    expect(ids(ctx.root)).toEqual(["EX1_01_001", "EX2_01_001", "EX10_01_001"]);
    sortBy(ctx.root, "Name");
    expect(ids(ctx.root)[0]).toBe("EX2_01_001"); // empty name first
  });

  it("filters on ID, name and experiment; only incomplete; counts", async () => {
    const ctx = await mount();
    await open(ctx, result(data()));
    expect(count(ctx.root)).toBe("3 compounds for publication · 1 complete · 2 incomplete");
    typeFilter(ctx.root, "bravo");
    expect(ids(ctx.root)).toEqual(["EX10_01_001"]);
    expect(count(ctx.root)).toBe("3 compounds for publication · 1 complete · 2 incomplete · 1 shown");
    typeFilter(ctx.root, "aa-9");
    expect(ids(ctx.root)).toEqual(["EX2_01_001"]);
    typeFilter(ctx.root, "nothing");
    expect(ctx.root.querySelector(".publication-messages")!.textContent).toContain("No compound matches");
    typeFilter(ctx.root, "");
    const only = ctx.root.querySelector<HTMLInputElement>("#publication-only")!;
    only.checked = true;
    only.dispatchEvent(new Event("change"));
    expect(ids(ctx.root)).toEqual(["EX1_01_001", "EX2_01_001"]);
  });
});

describe("publication view: export", () => {
  it("copies TSV and downloads CSV of the rows shown, in the sort order", async () => {
    const ctx = await mount();
    await open(ctx, result([complete("B_01_001", {}, "has, comma"), publicationRow(publicationState({ id: "A_01_001", selected: true }), "=cmd")]));
    button(ctx.root.querySelector<HTMLElement>("#view-publication")!, "Copy table").click();
    await flush();
    const tsv = ctx.copyText.mock.calls[0]![0];
    expect(tsv.split("\n")[0]).toBe("Compound ID\tName\tExperiment\tComplete\tMissing\tHRMS\tRf\tIR\tOptical rotation\tAppearance\tMelting point");
    expect(tsv.split("\n")[1]!.startsWith("A_01_001\t'=cmd\tABC-001\tno\tHRMS method; ")).toBe(true);
    button(ctx.root.querySelector<HTMLElement>("#view-publication")!, "Download CSV").click();
    await flush();
    expect(ctx.downloads[0]!.name).toBe("publication.csv");
    expect(ctx.downloads[0]!.text.startsWith("﻿Compound ID,Name,")).toBe(true);
    expect(ctx.downloads[0]!.text).toContain('B_01_001,"has, comma",ABC-001,yes,,HRMS (ESI) m/z: [M+H]+ calcd for C8H12N+ 122.0964; found 122.0965.,');
  });
});

describe("publication logic", () => {
  it("compares digit runs as numbers", () => {
    expect(naturalCompare("EX2_01", "EX10_01")).toBeLessThan(0);
    expect(naturalCompare("EX10", "EX10")).toBe(0);
    expect(naturalCompare("a", "a1")).toBeLessThan(0);
  });
  it("is stable and does not change its input", () => {
    const input = [complete("B_1_1"), complete("A_1_1")];
    const out = sortRows(input, nextSort({ column: "id", direction: "asc" }, "status"));
    expect(out.map((r) => r.id)).toEqual(["A_1_1", "B_1_1"]);
    expect(input.map((r) => r.id)).toEqual(["B_1_1", "A_1_1"]);
  });
  it("counts, filters and exports", () => {
    const list = [complete("A_1_1"), publicationRow(publicationState({ id: "B_1_1", retired: true }))];
    expect(publicationCountLine(list.slice(0, 1), 1)).toBe("1 compound for publication · 1 complete · 0 incomplete");
    expect(filterRows(list, { text: "", onlyIncomplete: true }).map((r) => r.id)).toEqual(["B_1_1"]);
    expect(publicationCsv(list).split("\r\n")[2]!.startsWith("B_1_1 (retired),")).toBe(true);
    expect(publicationTsv(list).endsWith("\n")).toBe(true);
  });
});


describe("short missing labels inside a group's column", () => {
  it("drops the group name the column header already gives", () => {
    expect(shortMissingLabel({ key: "rotation.value", group: "rotation", label: "Optical rotation value" })).toBe("value");
    expect(shortMissingLabel({ key: "hrms.found", group: "hrms", label: "HRMS found m/z" })).toBe("found m/z");
    expect(shortMissingLabel({ key: "rf.ratio", group: "rf", label: "Rf eluent ratio" })).toBe("eluent ratio");
    expect(shortMissingLabel({ key: "ir", group: "ir", label: "IR peaks" })).toBe("IR peaks");
    expect(shortMissingLabel({ key: "appearance.color", group: "appearance", label: "Color" })).toBe("Color");
    expect(shortMissingLabel({ key: "melting_point", group: "melting_point", label: "Melting point" })).toBe("Melting point");
  });
});
