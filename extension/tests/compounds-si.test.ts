// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import type { StructureEditor } from "../src/compounds/editor";
import { mountCompoundsPage, type CompoundsPageHandle } from "../src/compounds/page";
import { duplicateLabels, nmrChips, refsWith, siCountLine, siStatusText } from "../src/compounds/si";
import type { CompoundFilesResult, ExportSiParams, SetSiEntryParams, SiEntry, SiOverviewResult } from "../src/shared/protocol";
import { EXPORT_SI_TIMEOUT_MS } from "../src/shared/protocol";
import { FakeClient, compoundItem, compoundsResult, compoundVariant, coreFindResult, flush, foundVariant, pingResult, spectrum } from "./helpers";
import { exportResult, siEntry, spectrumChoice } from "./si-fixtures";

class NoEditor implements StructureEditor {
  getMolfile(): string | null {
    return null;
  }
  setMolfile(): void {}
  clear(): void {}
  destroy(): void {}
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
  handle = mountCompoundsPage({ doc: document, root, client, copyText, createEditor: () => new NoEditor() });
  client.last("ping").resolve({ ok: true, result: pingResult() });
  client.last("compounds").resolve({ ok: true, result: compoundsResult() });
  await flush();
  return { client, root, copyText };
}
type Ctx = Awaited<ReturnType<typeof mount>>;
const tick = () => new Promise((r) => setTimeout(r, 0));

function button(scope: ParentNode, text: string | RegExp): HTMLButtonElement {
  const all = Array.from(scope.querySelectorAll<HTMLButtonElement>("button"));
  const found = all.find((b) => (typeof text === "string" ? b.textContent === text : text.test(b.textContent ?? "")));
  if (!found) throw new Error(`no button ${text}; have: ${all.map((b) => b.textContent).join(" | ")}`);
  return found;
}

const second = () =>
  siEntry({
    core_stereo_id: "EX0002_01",
    id: "EX0002_01_001",
    position: 2,
    depth: 2,
    label: "S2",
    auto_label: "S2",
    name: "ethyl acetate",
    experiment_code: "ABC-002",
    experiment_url: null,
    procedure: null,
    procedure_source: null,
    eln_procedure: null,
    spectra: [],
    lines: [],
    missing: [
      { key: "procedure", label: "Procedure" },
      { key: "nmr.13C", label: "13C NMR" },
    ],
  });

function overview(entries: SiEntry[] = [siEntry(), second()], over: Partial<SiOverviewResult> = {}): SiOverviewResult {
  return { entries, folder: "C:\\Registry\\SI", warnings: [], ...over };
}

async function open(ctx: Ctx, res: SiOverviewResult = overview()) {
  button(ctx.root, "SI").click();
  ctx.client.last("si_overview").resolve({ ok: true, result: res });
  await flush();
}

const rows = (root: HTMLElement) => Array.from(root.querySelectorAll<HTMLTableRowElement>("table.si-table tbody tr.si-row"));
const row = (root: HTMLElement, id: string) => root.querySelector<HTMLTableRowElement>(`tr.si-row[data-id="${id}"]`)!;
const labelInput = (root: HTMLElement, id: string) => row(root, id).querySelector<HTMLInputElement>("input.si-label-input")!;

describe("pure helpers", () => {
  it("texts and choices", () => {
    const e = siEntry();
    expect(nmrChips(e)).toEqual(["1H", "13C"]);
    expect(siStatusText(e)).toBe("Complete");
    expect(siStatusText(second())).toBe("Missing 2");
    expect(siCountLine([e, second()])).toBe("2 entries · 1 complete · 1 incomplete");
    expect(duplicateLabels([e, { ...second(), label: "s1" }])).toEqual(new Set(["s1"]));
    const off = refsWith(e, { full_id: "EX0001_01_001", spectrum_key: "c13" }, false);
    expect(off).toEqual([{ full_id: "EX0001_01_001", spectrum_key: "h1" }]);
    const on = refsWith(e, { full_id: "EX0001_01_001", spectrum_key: "h1b" }, true);
    expect(on.map((r) => r.spectrum_key)).toEqual(["h1", "c13", "h1b"]);
  });
  it("export_si has its own long limit", () => {
    expect(EXPORT_SI_TIMEOUT_MS).toBeGreaterThan(600_000);
  });
});

describe("SI view", () => {
  it("opens with its tab, asks for the overview and shows the rows in the host's order", async () => {
    const ctx = await mount();
    expect(ctx.client.callsOf("si_overview")).toHaveLength(0);
    const tab = button(ctx.root, "SI");
    tab.click();
    expect(tab.getAttribute("aria-pressed")).toBe("true");
    expect(ctx.root.querySelector<HTMLElement>("#view-si")!.hidden).toBe(false);
    expect(ctx.root.querySelector<HTMLElement>("#view-compounds")!.hidden).toBe(true);
    expect(ctx.client.last("si_overview").params).toEqual({});
    expect(ctx.root.querySelector(".si-count")!.textContent).toBe("Loading the SI…");
    ctx.client.last("si_overview").resolve({ ok: true, result: overview() });
    await flush();
    expect(rows(ctx.root).map((r) => r.dataset.id)).toEqual(["EX0001_01", "EX0002_01"]);
    expect(ctx.root.querySelector(".si-count")!.textContent).toBe("2 entries · 1 complete · 1 incomplete");
    const r1 = row(ctx.root, "EX0001_01");
    expect(r1.querySelector<HTMLInputElement>("input")!.placeholder).toBe("S1");
    expect(r1.querySelector(".si-compound")!.textContent).toContain("EX0001_01");
    expect(r1.querySelector(".si-compound")!.textContent).toContain("ethanol");
    expect(r1.querySelector<HTMLAnchorElement>("td.exp a")!.textContent).toBe("ABC-001");
    expect(r1.querySelector(".si-procedure .si-badge")!.textContent).toBe("ELN");
    expect(Array.from(r1.querySelectorAll(".si-chip")).map((c) => c.textContent)).toEqual(["1H", "13C"]);
    expect(r1.querySelector(".si-nmr .si-badge")!.textContent).toBe("default");
    expect(r1.querySelector(".si-status, .si-ok")!.textContent).toContain("Complete");
    const r2 = row(ctx.root, "EX0002_01");
    expect(r2.querySelector(".si-procedure .si-badge")!.textContent).toBe("missing");
    expect(r2.querySelector(".si-missing")!.textContent).toContain("Missing 2");
    expect(Array.from(r2.querySelectorAll(".si-missing-list li")).map((l) => l.textContent)).toEqual(["Procedure", "13C NMR"]);
    expect(ctx.root.querySelector(".si-folder")!.textContent).toContain("C:\\Registry\\SI");
  });

  it("shows the text of the data lines in a collapsible preview, as text only", async () => {
    const ctx = await mount();
    await open(ctx, overview([siEntry({ lines: [{ key: "yield", text: "<img src=x onerror=alert(1)>" }] })]));
    const details = row(ctx.root, "EX0001_01").querySelector("details")!;
    expect(details.open).toBe(false);
    expect(details.querySelector("img")).toBeNull();
    expect(details.textContent).toContain("<img src=x onerror=alert(1)>");
  });

  it("a compound link shows it in the compound list", async () => {
    const ctx = await mount();
    await open(ctx);
    row(ctx.root, "EX0002_01").querySelector<HTMLButtonElement>(".si-compound button")!.click();
    expect(ctx.root.querySelector<HTMLElement>("#view-compounds")!.hidden).toBe(false);
    expect(ctx.client.last("compounds").params).toMatchObject({ text: "EX0002_01" });
  });

  it("shows the empty text, errors with a retry and the registry's warnings", async () => {
    const ctx = await mount();
    button(ctx.root, "SI").click();
    ctx.client.last("si_overview").resolve({ ok: false, error: { code: "registry_missing", message: "no registry" } });
    await flush();
    expect(ctx.root.querySelector("#view-si .banner.error")!.textContent).toContain("registry_missing");
    button(ctx.root.querySelector("#view-si")!, "Retry").click();
    ctx.client.last("si_overview").resolve({ ok: true, result: overview([], { warnings: ["careful"] }) });
    await flush();
    expect(ctx.root.querySelector("#view-si .empty-note")!.textContent).toContain("for_publi");
    expect(ctx.root.querySelector("#view-si .banner.warn")!.textContent).toContain("careful");
    for (const b of ["Export Word", "Export LaTeX", "Export both"]) expect(button(ctx.root, b).disabled).toBe(true);
  });

  it("every visit loads again", async () => {
    const ctx = await mount();
    await open(ctx);
    button(ctx.root, "Compounds").click();
    button(ctx.root, "SI").click();
    expect(ctx.client.callsOf("si_overview")).toHaveLength(2);
  });
});

describe("SI view: label", () => {
  it("a typed label is saved on change, then the list is loaded again", async () => {
    const ctx = await mount();
    await open(ctx);
    const input = labelInput(ctx.root, "EX0001_01");
    input.value = "  1a ";
    input.dispatchEvent(new Event("input"));
    input.dispatchEvent(new Event("change"));
    await tick();
    const call = ctx.client.last("set_si_entry");
    expect(call.params as SetSiEntryParams).toEqual({ core_stereo_id: "EX0001_01", label: "1a" });
    call.resolve({ ok: true, result: { entry: siEntry({ label: "1a", label_custom: true }), changed: true } });
    await flush();
    expect(ctx.client.callsOf("si_overview")).toHaveLength(2);
    expect(labelInput(ctx.root, "EX0001_01").value).toBe("1a");
    expect(button(ctx.root, "Reset")).toBeTruthy();
  });

  it("an unchanged label sends nothing; clearing a custom label resets it", async () => {
    const ctx = await mount();
    await open(ctx, overview([siEntry({ label: "1a", label_custom: true })]));
    const input = labelInput(ctx.root, "EX0001_01");
    input.dispatchEvent(new Event("change"));
    expect(ctx.client.callsOf("set_si_entry")).toHaveLength(0);
    input.value = "";
    input.dispatchEvent(new Event("input"));
    input.dispatchEvent(new Event("change"));
    await tick();
    expect(ctx.client.last("set_si_entry").params).toEqual({ core_stereo_id: "EX0001_01", label: null });
  });

  it("Tab out of a label keeps the focus on the next control through the save it starts", async () => {
    const ctx = await mount();
    await open(ctx);
    const input = labelInput(ctx.root, "EX0001_01");
    input.focus();
    input.value = "1a";
    input.dispatchEvent(new Event("input"));
    // Tab: change (and blur) of the label, then the focus moves to the next control.
    input.dispatchEvent(new Event("change"));
    const next = row(ctx.root, "EX0001_01").querySelector<HTMLElement>('[data-key="si-compound:EX0001_01"]')!;
    next.focus();
    expect(ctx.client.callsOf("set_si_entry")).toHaveLength(0);
    await tick();
    expect(ctx.client.callsOf("set_si_entry")).toHaveLength(1);
    expect((document.activeElement as HTMLElement | null)?.dataset.key).toBe("si-compound:EX0001_01");
    ctx.client.last("set_si_entry").resolve({ ok: true, result: { entry: siEntry({ label: "1a", label_custom: true }), changed: true } });
    await flush();
    expect((document.activeElement as HTMLElement | null)?.dataset.key).toBe("si-compound:EX0001_01");
  });

  it("the reset button sends label null", async () => {
    const ctx = await mount();
    await open(ctx, overview([siEntry({ label: "1a", label_custom: true })]));
    button(ctx.root, "Reset").click();
    expect(ctx.client.last("set_si_entry").params).toEqual({ core_stereo_id: "EX0001_01", label: null });
  });

  it("warns when two entries share a label and shows a refused save", async () => {
    const ctx = await mount();
    await open(ctx, overview([siEntry({ label: "X" }), { ...second(), label: "X" }]));
    expect(ctx.root.querySelectorAll(".si-warn").length).toBeGreaterThanOrEqual(2);
    expect(row(ctx.root, "EX0001_01").textContent).toContain("same label");
    const input = labelInput(ctx.root, "EX0001_01");
    input.value = "Y";
    input.dispatchEvent(new Event("change"));
    await tick();
    ctx.client.last("set_si_entry").resolve({ ok: false, error: { code: "invalid_argument", message: "too long" } });
    await flush();
    expect(ctx.root.querySelector("tr.si-detail .banner.error")!.textContent).toContain("too long");
    expect(labelInput(ctx.root, "EX0001_01").value).toBe("");
  });

  it("shows the host's warnings of an entry", async () => {
    const ctx = await mount();
    await open(ctx, overview([siEntry({ warnings: ["Label S1 is used twice."] })]));
    expect(ctx.root.querySelector(".si-entry-warnings")!.textContent).toContain("Label S1 is used twice.");
    expect(row(ctx.root, "EX0001_01").textContent).not.toContain("Another entry has the same label");
  });
});

describe("SI view: procedure", () => {
  it("Edit opens a textarea with the current text; Save sends the text", async () => {
    const ctx = await mount();
    await open(ctx);
    button(row(ctx.root, "EX0001_01"), "Edit").click();
    const area = ctx.root.querySelector<HTMLTextAreaElement>("textarea.si-procedure-text")!;
    expect(area.value).toBe("Ethanol was prepared by hydration of ethene.");
    expect(ctx.root.querySelector<HTMLButtonElement>('[data-key="si-procedure-eln:EX0001_01"]')!.hidden).toBe(true);
    area.value = "Ethanol (1.0 g) was obtained.\n\nSecond paragraph.";
    area.dispatchEvent(new Event("input"));
    button(ctx.root, "Save").click();
    const call = ctx.client.last("set_si_entry");
    expect(call.params as SetSiEntryParams).toEqual({ core_stereo_id: "EX0001_01", procedure: "Ethanol (1.0 g) was obtained.\n\nSecond paragraph." });
    call.resolve({ ok: true, result: { entry: siEntry({ procedure: "Ethanol (1.0 g) was obtained.\n\nSecond paragraph.", procedure_source: "custom" }), changed: true } });
    await flush();
    expect(ctx.root.querySelector("textarea.si-procedure-text")).toBeNull();
    expect(row(ctx.root, "EX0001_01").querySelector(".si-procedure .si-badge")!.textContent).toBe("custom");
  });

  it("a failed save keeps the editor and the text", async () => {
    const ctx = await mount();
    await open(ctx);
    button(ctx.root, "Edit").click();
    const area = ctx.root.querySelector<HTMLTextAreaElement>("textarea.si-procedure-text")!;
    area.value = "mine";
    area.dispatchEvent(new Event("input"));
    button(ctx.root, "Save").click();
    ctx.client.last("set_si_entry").resolve({ ok: false, error: { code: "host_unavailable", message: "gone" } });
    await flush();
    expect(ctx.root.querySelector<HTMLTextAreaElement>("textarea.si-procedure-text")!.value).toBe("mine");
    expect(ctx.root.querySelector("tr.si-detail .banner.error")).not.toBeNull();
  });

  it("Use ELN text sends procedure null (custom text only); Cancel closes the editor", async () => {
    const ctx = await mount();
    await open(ctx, overview([siEntry({ procedure: "mine", procedure_source: "custom" })]));
    expect(row(ctx.root, "EX0001_01").querySelector(".si-procedure .si-badge")!.textContent).toBe("custom");
    button(ctx.root, "Edit").click();
    button(ctx.root, "Cancel").click();
    expect(ctx.root.querySelector("textarea.si-procedure-text")).toBeNull();
    button(ctx.root, "Edit").click();
    button(ctx.root, "Use ELN text").click();
    expect(ctx.client.last("set_si_entry").params).toEqual({ core_stereo_id: "EX0001_01", procedure: null });
  });
});

describe("SI view: NMR", () => {
  it("shows custom with a reset that sends spectra null", async () => {
    const ctx = await mount();
    const e = siEntry({ spectra_custom: true });
    await open(ctx, overview([e]));
    expect(row(ctx.root, "EX0001_01").querySelector(".si-nmr .si-badge")!.textContent).toBe("custom");
    button(ctx.root, "Reset to default").click();
    expect(ctx.client.last("set_si_entry").params).toEqual({ core_stereo_id: "EX0001_01", spectra: null });
    ctx.client.last("set_si_entry").resolve({ ok: true, result: { entry: siEntry(), changed: true } });
    await flush();
    expect(row(ctx.root, "EX0001_01").querySelector(".si-nmr .si-badge")!.textContent).toBe("default");
    expect(ctx.root.textContent).not.toContain("Reset to default");
  });
});

describe("SI view: export", () => {
  it("writes the SI: buttons disabled meanwhile, then folder, files, counts and warnings", async () => {
    const ctx = await mount();
    await open(ctx);
    button(ctx.root, "Export both").click();
    expect(ctx.client.last("export_si").params as ExportSiParams).toEqual({ format: "both", open: false });
    for (const b of ["Export Word", "Export LaTeX", "Export both"]) expect(button(ctx.root, b).disabled).toBe(true);
    const status = ctx.root.querySelector<HTMLElement>(".si-export-status")!;
    expect(status.hidden).toBe(false);
    expect(status.textContent).toContain("Writing the SI…");
    expect(status.textContent).toContain("ChemDraw and Word run in the background");
    button(ctx.root, "Export both").click();
    expect(ctx.client.callsOf("export_si")).toHaveLength(1);

    ctx.client.last("export_si").resolve({
      ok: true,
      result: exportResult({ office: { chemdraw: false, word: false }, warnings: ["si.docx was open in Word."] }),
    });
    await flush();
    for (const b of ["Export Word", "Export LaTeX", "Export both"]) expect(button(ctx.root, b).disabled).toBe(false);
    expect(status.hidden).toBe(true);
    const out = ctx.root.querySelector(".si-export-output")!;
    expect(out.querySelector(".si-export-folder")!.textContent).toContain("C:\\Registry\\SI");
    expect(out.querySelector(".si-export-counts")!.textContent).toBe("2 entries, 1 incomplete · schemes: 1 written, 1 kept, 2 rendered");
    expect(out.querySelector(".si-export-note")!.textContent).toContain("edited by you in ChemDraw, left as they are");
    expect(Array.from(out.querySelectorAll(".si-export-files li")).map((l) => l.textContent)).toEqual([
      "Word document: C:\\Registry\\SI\\SI.docx",
      "Scheme (ChemDraw): C:\\Registry\\SI\\schemes\\S1.cdxml",
    ]);
    expect(out.querySelectorAll(".si-office")).toHaveLength(2);
    expect(out.textContent).toContain("si.docx was open in Word.");
    button(out as HTMLElement, "Copy").click();
    await flush();
    expect(ctx.copyText).toHaveBeenCalledWith("C:\\Registry\\SI");
  });

  it.each([
    ["Export Word", "docx"],
    ["Export LaTeX", "latex"],
  ])("%s asks for %s", async (text, format) => {
    const ctx = await mount();
    await open(ctx);
    button(ctx.root, text).click();
    expect(ctx.client.last("export_si").params).toEqual({ format, open: false });
  });

  it("shows an error and enables the buttons again", async () => {
    const ctx = await mount();
    await open(ctx);
    button(ctx.root, "Export Word").click();
    ctx.client.last("export_si").resolve({ ok: false, error: { code: "host_timeout", message: "too slow" } });
    await flush();
    expect(ctx.root.querySelector(".si-export-output .banner.error")!.textContent).toContain("too slow");
    expect(button(ctx.root, "Export Word").disabled).toBe(false);
  });
});

// ------------------------------------------------------------------ compound page

const filesWith = (spectra: ReturnType<typeof spectrum>[]): CompoundFilesResult => ({
  core_stereo_id: "000042_01",
  folder: { path: "C:\\Registry\\compounds\\000042_01", exists: true },
  spectra,
  files: [],
  files_truncated: false,
  warnings: [],
});

async function openVariant(ctx: Ctx, spectra: ReturnType<typeof spectrum>[]) {
  ctx.client.last("compounds").resolve({ ok: true, result: compoundsResult({ items: [compoundItem({ variants: [compoundVariant()] })] }) });
  await flush();
  button(ctx.root, "Show stereo variants and details").click();
  ctx.client.last("find").resolve({ ok: true, result: coreFindResult({ variants: [foundVariant()] }) });
  await flush();
  ctx.client.last("compound_files").resolve({ ok: true, result: filesWith(spectra) });
  await flush();
}

async function mountCompounds() {
  const client = new FakeClient();
  const root = document.createElement("div");
  document.body.append(root);
  handle = mountCompoundsPage({ doc: document, root, client, copyText: async () => {}, createEditor: () => new NoEditor() });
  client.last("ping").resolve({ ok: true, result: pingResult() });
  await flush();
  return { client, root, copyText: vi.fn() } as Ctx;
}

const spectrumEntry = (over: Partial<SiEntry> = {}) =>
  siEntry({
    core_stereo_id: "000042_01",
    id: "000042_01_001",
    spectra: [
      spectrumChoice({ full_id: "000042_01_001", spectrum_key: "ABC-001 13C", nucleus: "13C", selected: true, default: true }),
      spectrumChoice({ full_id: "000042_01_001", spectrum_key: "ABC-001 1H", nucleus: "1H", selected: true, default: true }),
      spectrumChoice({ full_id: "000042_01_001", spectrum_key: "ABC-001 1H b", nucleus: "1H", selected: false, default: false }),
    ],
    ...over,
  });

const sp = (key: string, over = {}) => spectrum({ spectrum_key: key, report: "1H NMR ...", ...over });
const boxes = (root: HTMLElement) => Array.from(root.querySelectorAll<HTMLInputElement>(".files-section .si-choice input"));

describe("compound page: Use for publication", () => {
  it("asks si_entry for the variant once its spectra are shown", async () => {
    const ctx = await mountCompounds();
    await openVariant(ctx, [sp("ABC-001 1H")]);
    expect(ctx.client.last("si_entry").params).toEqual({ core_stereo_id: "000042_01" });
    expect(boxes(ctx.root)).toHaveLength(0);
  });

  it("does not ask for a variant without spectra", async () => {
    const ctx = await mountCompounds();
    await openVariant(ctx, []);
    expect(ctx.client.callsOf("si_entry")).toHaveLength(0);
  });

  it("entry null: nothing new is shown", async () => {
    const ctx = await mountCompounds();
    await openVariant(ctx, [sp("ABC-001 1H")]);
    ctx.client.last("si_entry").resolve({ ok: true, result: { entry: null, warnings: [] } });
    await flush();
    expect(boxes(ctx.root)).toHaveLength(0);
    expect(ctx.root.textContent).not.toContain("Use for publication");
  });

  it("gives a checkbox to the spectra of the entry only, with the default hint", async () => {
    const ctx = await mountCompounds();
    await openVariant(ctx, [sp("ABC-001 13C", { nucleus: "13C" }), sp("ABC-001 1H"), sp("ABC-001 1H b"), sp("ABC-001 2D", { dimensions: 2 })]);
    ctx.client.last("si_entry").resolve({ ok: true, result: { entry: spectrumEntry(), warnings: [] } });
    await flush();
    const list = boxes(ctx.root);
    expect(list).toHaveLength(3);
    expect(list.map((b) => b.checked)).toEqual([true, true, false]);
    const blocks = Array.from(ctx.root.querySelectorAll<HTMLElement>("li.spectrum"));
    expect(blocks).toHaveLength(4);
    expect(blocks[3]!.querySelector(".si-choice")).toBeNull();
    expect(blocks[0]!.querySelector(".si-default-hint")!.textContent).toBe("default");
    expect(blocks[2]!.querySelector(".si-default-hint")).toBeNull();
    expect(ctx.root.textContent).not.toContain("Back to default NMR choice");
  });

  it("changing a box sends the full list of selected spectra and re-renders from the answer", async () => {
    const ctx = await mountCompounds();
    await openVariant(ctx, [sp("ABC-001 13C", { nucleus: "13C" }), sp("ABC-001 1H"), sp("ABC-001 1H b")]);
    ctx.client.last("si_entry").resolve({ ok: true, result: { entry: spectrumEntry(), warnings: [] } });
    await flush();
    boxes(ctx.root)[2]!.checked = true;
    boxes(ctx.root)[2]!.dispatchEvent(new Event("change", { bubbles: true }));
    const call = ctx.client.last("set_si_entry");
    expect(call.params as SetSiEntryParams).toEqual({
      core_stereo_id: "000042_01",
      spectra: [
        { full_id: "000042_01_001", spectrum_key: "ABC-001 13C" },
        { full_id: "000042_01_001", spectrum_key: "ABC-001 1H" },
        { full_id: "000042_01_001", spectrum_key: "ABC-001 1H b" },
      ],
    });
    expect(boxes(ctx.root).every((b) => b.disabled)).toBe(true);
    const e = spectrumEntry({ spectra_custom: true });
    e.spectra[2]!.selected = true;
    call.resolve({ ok: true, result: { entry: e, changed: true } });
    await flush();
    expect(boxes(ctx.root).map((b) => b.checked)).toEqual([true, true, true]);
    expect(boxes(ctx.root).some((b) => b.disabled)).toBe(false);
    button(ctx.root, "Back to default NMR choice").click();
    expect(ctx.client.last("set_si_entry").params).toEqual({ core_stereo_id: "000042_01", spectra: null });
    ctx.client.last("set_si_entry").resolve({ ok: true, result: { entry: spectrumEntry(), changed: true } });
    await flush();
    expect(ctx.root.textContent).not.toContain("Back to default NMR choice");
    expect(boxes(ctx.root).map((b) => b.checked)).toEqual([true, true, false]);
  });

  it("a refused change keeps the old choice and shows the error", async () => {
    const ctx = await mountCompounds();
    await openVariant(ctx, [sp("ABC-001 13C", { nucleus: "13C" }), sp("ABC-001 1H"), sp("ABC-001 1H b")]);
    ctx.client.last("si_entry").resolve({ ok: true, result: { entry: spectrumEntry(), warnings: [] } });
    await flush();
    boxes(ctx.root)[0]!.checked = false;
    boxes(ctx.root)[0]!.dispatchEvent(new Event("change", { bubbles: true }));
    ctx.client.last("set_si_entry").resolve({ ok: false, error: { code: "invalid_argument", message: "no such spectrum" } });
    await flush();
    expect(boxes(ctx.root).map((b) => b.checked)).toEqual([true, true, false]);
    expect(ctx.root.querySelector(".files-section .banner.error")!.textContent).toContain("no such spectrum");
  });

  it("an si_entry error does not hide the spectra", async () => {
    const ctx = await mountCompounds();
    await openVariant(ctx, [sp("ABC-001 1H")]);
    ctx.client.last("si_entry").resolve({ ok: false, error: { code: "host_unavailable", message: "gone" } });
    await flush();
    expect(ctx.root.querySelectorAll("li.spectrum")).toHaveLength(1);
    expect(ctx.root.querySelector(".files-section .banner.error")).not.toBeNull();
  });
});
