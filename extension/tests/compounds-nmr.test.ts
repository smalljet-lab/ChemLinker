// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import type { StructureEditor } from "../src/compounds/editor";
import { mountCompoundsPage, type CompoundsPageHandle } from "../src/compounds/page";
import { NMR_POLL_MS, type NmrIndexResult } from "../src/shared/protocol";
import { FakeClient, compoundsResult, flush, pingResult } from "./helpers";
import { nmrExperiment, nmrIndex, nmrRow, nmrScan, nmrScanFolder, nmrSettings } from "./nmr-fixtures";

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
  const timers: { fn: () => void; ms: number; done: boolean }[] = [];
  const nmrSchedule = (fn: () => void, ms: number) => {
    const t = { ms, done: false, fn: () => {} };
    t.fn = () => {
      if (t.done) return;
      t.done = true;
      fn();
    };
    timers.push(t);
    return () => {
      t.done = true;
    };
  };
  handle = mountCompoundsPage({ doc: document, root, client, copyText, nmrSchedule, createEditor: () => new NoEditor() });
  client.last("ping").resolve({ ok: true, result: pingResult() });
  client.last("compounds").resolve({ ok: true, result: compoundsResult() });
  await flush();
  const pending = () => timers.filter((t) => !t.done);
  return { client, root, copyText, pending };
}
type Ctx = Awaited<ReturnType<typeof mount>>;

function button(scope: ParentNode, text: string | RegExp): HTMLButtonElement {
  const all = Array.from(scope.querySelectorAll<HTMLButtonElement>("button"));
  const found = all.find((b) => (typeof text === "string" ? b.textContent === text : text.test(b.textContent ?? "")));
  if (!found) throw new Error(`no button ${text}; have: ${all.map((b) => b.textContent).join(" | ")}`);
  return found;
}

/** The page opens and the host answers the scan request (the tab stays as it is: the view renders while hidden too). */
async function openWith(ctx: Ctx, result: NmrIndexResult = nmrIndex()) {
  ctx.client.last("nmr_index").resolve({ ok: true, result });
  await flush();
}
const section = (ctx: Ctx) => ctx.root.querySelector<HTMLElement>("#view-nmr")!;
const rows = (ctx: Ctx) => Array.from(section(ctx).querySelectorAll<HTMLTableRowElement>("tbody tr.nmr-row"));
const cellText = (row: HTMLElement, cls: string) => row.querySelector(`td.${cls}`)!.textContent;
const settingsBox = (ctx: Ctx) => section(ctx).querySelector<HTMLDetailsElement>("details.nmr-settings")!;
const acronym = (ctx: Ctx) => section(ctx).querySelector<HTMLInputElement>("#nmr-acronym")!;
const folderField = (ctx: Ctx) => section(ctx).querySelector<HTMLInputElement>("#nmr-folder-add")!;
const type = (input: HTMLInputElement | HTMLTextAreaElement, value: string) => {
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
};
const scanCalls = (ctx: Ctx) => ctx.client.callsOf("nmr_index").filter((c) => (c.params as { scan?: boolean }).scan === true);

describe("NMR tab: the scan at page open", () => {
  it("asks nmr_index with scan:true once when the page opens, whatever tab is shown", async () => {
    const ctx = await mount();
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(1);
    expect(ctx.client.last("nmr_index").params).toEqual({ scan: true });
    expect(section(ctx).hidden).toBe(true);
  });

  it("has a NMR button after SI with aria-pressed and aria-controls", async () => {
    const ctx = await mount();
    const labels = Array.from(ctx.root.querySelectorAll("nav.view-switch button")).map((b) => b.textContent);
    expect(labels.indexOf("NMR")).toBe(labels.indexOf("SI") + 1);
    const tab = button(ctx.root, "NMR");
    expect(tab.getAttribute("aria-controls")).toBe("view-nmr");
    expect(tab.getAttribute("aria-pressed")).toBe("false");
    tab.click();
    expect(tab.getAttribute("aria-pressed")).toBe("true");
    expect(section(ctx).hidden).toBe(false);
    expect(ctx.root.querySelector<HTMLElement>("#view-compounds")!.hidden).toBe(true);
  });

  it("switching tabs back and forth refreshes without a new scan", async () => {
    const ctx = await mount();
    await openWith(ctx);
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(1);
    button(ctx.root, "NMR").click();
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(2);
    expect(ctx.client.last("nmr_index").params).toEqual({});
    ctx.client.last("nmr_index").resolve({ ok: true, result: nmrIndex() });
    await flush();
    button(ctx.root, "SI").click();
    button(ctx.root, "NMR").click();
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(3);
    expect(ctx.client.last("nmr_index").params).toEqual({});
    expect(scanCalls(ctx)).toHaveLength(1);
  });

  it("a tab visit while a request is out sends no second request", async () => {
    const ctx = await mount();
    button(ctx.root, "NMR").click();
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(1);
  });
});

describe("NMR tab: polling", () => {
  it("polls without scan every NMR_POLL_MS while running, shows progress, stops at idle", async () => {
    const ctx = await mount();
    const run = (datasets: number, pending: number) =>
      nmrIndex({ scan: nmrScan({ state: "running", finished_at: null, folders: [nmrScanFolder({ datasets, pending })] }), rows: [] });
    await openWith(ctx, run(5, 40));
    expect(section(ctx).querySelector(".nmr-status")!.textContent).toContain("5 read, 40 left");
    expect(ctx.pending()).toHaveLength(1);
    expect(ctx.pending()[0]!.ms).toBe(NMR_POLL_MS);
    ctx.pending()[0]!.fn();
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(2);
    expect(ctx.client.last("nmr_index").params).toEqual({});
    ctx.client.last("nmr_index").resolve({ ok: true, result: run(20, 25) });
    await flush();
    expect(section(ctx).querySelector(".nmr-status")!.textContent).toContain("20 read, 25 left");
    ctx.pending()[0]!.fn();
    ctx.client.last("nmr_index").resolve({ ok: true, result: nmrIndex() });
    await flush();
    expect(ctx.pending()).toHaveLength(0);
    expect(section(ctx).querySelector(".nmr-status")!.textContent).toBe("Last checked 2026-12-14 08:00");
    expect(rows(ctx)).toHaveLength(2);
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(3);
    expect(scanCalls(ctx)).toHaveLength(1);
  });

  it("a poll that brings the same rows keeps the table nodes (and a focused button)", async () => {
    const ctx = await mount();
    const run = () => nmrIndex({ scan: nmrScan({ state: "running", finished_at: null }) });
    await openWith(ctx, run());
    const first = rows(ctx)[0]!;
    ctx.pending()[0]!.fn();
    ctx.client.last("nmr_index").resolve({ ok: true, result: run() });
    await flush();
    expect(rows(ctx)[0]).toBe(first);
  });

  it("leaving the page stops the polling", async () => {
    const ctx = await mount();
    await openWith(ctx, nmrIndex({ scan: nmrScan({ state: "running" }) }));
    expect(ctx.pending()).toHaveLength(1);
    window.dispatchEvent(new Event("pagehide"));
    expect(ctx.pending()).toHaveLength(0);
  });
});

describe("NMR tab: the table", () => {
  it("shows the rows in the host's order with experiments, solvents, dates, folder and title", async () => {
    const ctx = await mount();
    await openWith(ctx);
    const rs = rows(ctx);
    expect(rs.map((r) => cellText(r, "nmr-code"))).toEqual(["ABC-017", "ABC-018"]);
    const r = rs[0]!;
    expect(cellText(r, "nmr-dataset")).toBe("chem.048");
    expect(cellText(r, "nmr-spectra")).toBe("1: 1H · 2: 13C · 3: 2D cosygpqf");
    expect(cellText(r, "nmr-solvent")).toBe("CDCl3, DMSO");
    expect(cellText(r, "nmr-acquired")).toBe("2026-12-10 09:05");
    expect(cellText(r, "nmr-folder")).toBe("…\\spectrometer\\data");
    expect(r.querySelector("td.nmr-folder")!.getAttribute("title")).toBe("N:\\nmr\\spectrometer\\data\\chem.048");
    expect(cellText(r, "nmr-title")).toBe("Nummer ABC-017-FC2-A1-8");
    expect(Array.from(section(ctx).querySelectorAll("thead th")).map((h) => h.textContent)).toEqual([
      "ELN experiment", "Dataset", "Spectra", "Folder", "Solvent", "Measured", "Title", "Compounds", "",
    ]);
    expect(section(ctx).querySelector(".nmr-count")!.textContent).toBe("2 datasets");
    expect(cellText(rs[1]!, "nmr-compounds")).toBe("none");
  });

  it("renders host text as text only", async () => {
    const ctx = await mount();
    await openWith(ctx, nmrIndex({ rows: [nmrRow({ title: "<img src=x onerror=alert(1)>" })] }));
    expect(section(ctx).querySelector("tbody img")).toBeNull();
    expect(cellText(rows(ctx)[0]!, "nmr-title")).toBe("<img src=x onerror=alert(1)>");
  });

  it("a compound link shows the compound in the catalogue", async () => {
    const ctx = await mount();
    await openWith(ctx);
    const link = rows(ctx)[0]!.querySelector<HTMLButtonElement>("td.nmr-compounds button")!;
    expect(link.textContent).toBe("EX0001_01_001");
    link.click();
    expect(ctx.root.querySelector<HTMLElement>("#view-compounds")!.hidden).toBe(false);
    expect(section(ctx).hidden).toBe(true);
    expect(ctx.client.last("compounds").params).toMatchObject({ text: "EX0001_01" });
  });

  it("Copy path copies the dataset's full path", async () => {
    const ctx = await mount();
    await openWith(ctx);
    button(rows(ctx)[0]!, "Copy path").click();
    expect(ctx.copyText).toHaveBeenCalledWith("N:\\nmr\\spectrometer\\data\\chem.048");
    await flush();
    expect(rows(ctx)[0]!.querySelector(".copy-feedback")!.textContent).toBe("Copied.");
  });

  it("the search box filters the rows (case-insensitive) and keeps the counts", async () => {
    const ctx = await mount();
    await openWith(ctx);
    const input = section(ctx).querySelector<HTMLInputElement>("#nmr-filter")!;
    type(input, "abc-018");
    expect(rows(ctx).map((r) => cellText(r, "nmr-code"))).toEqual(["ABC-018"]);
    expect(section(ctx).querySelector(".nmr-count")!.textContent).toBe("1 of 2 datasets");
    type(input, "ETHANOL");
    expect(rows(ctx).map((r) => cellText(r, "nmr-code"))).toEqual(["ABC-017"]);
    type(input, "zzz");
    expect(rows(ctx)).toHaveLength(0);
    expect(section(ctx).textContent).toContain("No dataset matches the search.");
    type(input, "");
    expect(rows(ctx)).toHaveLength(2);
  });
});

describe("NMR tab: empty states and messages", () => {
  it("no acronym and no folders: asks to fill the settings, settings are open", async () => {
    const ctx = await mount();
    await openWith(ctx, nmrIndex({ settings: nmrSettings({ acronym: null, suggested_acronym: null, folders: [] }), rows: [], scan: nmrScan({ finished_at: null, folders: [] }) }));
    expect(section(ctx).querySelector(".nmr-messages")!.textContent).toContain("Save your ELN acronym");
    expect(settingsBox(ctx).open).toBe(true);
    expect(section(ctx).querySelector(".nmr-status")!.textContent).toBe("");
  });

  it("first scan running with no rows yet", async () => {
    const ctx = await mount();
    await openWith(ctx, nmrIndex({ rows: [], scan: nmrScan({ state: "running", finished_at: null }) }));
    expect(section(ctx).querySelector(".nmr-messages")!.textContent).toBe("Reading the NMR folders… (the first time takes long)");
  });

  it("no rows after a scan: names the acronym", async () => {
    const ctx = await mount();
    await openWith(ctx, nmrIndex({ rows: [] }));
    expect(section(ctx).querySelector(".nmr-messages")!.textContent).toBe("No dataset with a ABC-… code found yet.");
    expect(section(ctx).querySelector("table")!.hidden).toBe(true);
  });

  it("settings are collapsed once complete", async () => {
    const ctx = await mount();
    await openWith(ctx);
    expect(settingsBox(ctx).open).toBe(false);
    expect(acronym(ctx).value).toBe("ABC");
    expect(Array.from(section(ctx).querySelectorAll(".nmr-folder-path")).map((e) => e.textContent)).toEqual(["N:\\nmr\\spectrometer\\data"]);
  });

  it("shows unreachable folders and warnings", async () => {
    const ctx = await mount();
    await openWith(
      ctx,
      nmrIndex({ scan: nmrScan({ folders: [nmrScanFolder({ reachable: false, error: "The network path was not found" })] }), warnings: ["More than 5000 rows exist."] }),
    );
    expect(section(ctx).querySelector(".nmr-problems")!.textContent).toContain("N:\\nmr\\spectrometer\\data: The network path was not found");
    expect(section(ctx).querySelector(".nmr-warnings")!.textContent).toContain("More than 5000 rows exist.");
  });

  it("an error answer is shown, with Retry that refreshes without scan", async () => {
    const ctx = await mount();
    ctx.client.last("nmr_index").resolve({ ok: false, error: { code: "host_timeout", message: "The host did not answer." } });
    await flush();
    button(ctx.root, "NMR").click();
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(2);
    ctx.client.last("nmr_index").resolve({ ok: false, error: { code: "host_timeout", message: "The host did not answer." } });
    await flush();
    expect(section(ctx).querySelector(".nmr-messages [role=alert]")!.textContent).toContain("The host did not answer.");
    button(section(ctx), "Retry").click();
    expect(ctx.client.callsOf("nmr_index")).toHaveLength(3);
    expect(ctx.client.last("nmr_index").params).toEqual({});
  });
});

describe("NMR tab: settings", () => {
  const fresh = () => nmrIndex({ settings: nmrSettings({ acronym: null, suggested_acronym: "ABC", folders: [] }), rows: [], scan: nmrScan({ finished_at: null, folders: [] }) });
  const withFolders = (folders: string[], acronymValue: string | null = "ABC") =>
    nmrIndex({ settings: nmrSettings({ acronym: acronymValue, folders }), rows: [], scan: nmrScan({ finished_at: null, folders: [] }) });
  const listed = (ctx: Ctx) => Array.from(section(ctx).querySelectorAll(".nmr-folder-item .nmr-folder-path")).map((e) => e.textContent);

  it("no folder is set by default: the list says so and the form is open", async () => {
    const ctx = await mount();
    await openWith(ctx, fresh());
    expect(listed(ctx)).toEqual([]);
    expect(section(ctx).querySelector(".nmr-folder-none")!.textContent).toContain("No folder yet");
    expect(settingsBox(ctx).open).toBe(true);
    expect(section(ctx).querySelector("textarea")).toBeNull();
  });

  it("pre-fills the suggested acronym and says it is not saved", async () => {
    const ctx = await mount();
    await openWith(ctx, fresh());
    expect(acronym(ctx).value).toBe("ABC");
    expect(section(ctx).querySelector("#nmr-acronym-hint")!.textContent).toContain("Suggested");
    expect(section(ctx).querySelector("#nmr-acronym-hint")!.textContent).toContain("not saved");
  });

  it("Save sends only the upper-cased acronym", async () => {
    const ctx = await mount();
    await openWith(ctx, fresh());
    type(acronym(ctx), " abc ");
    button(section(ctx), "Save").click();
    expect(ctx.client.last("set_nmr_settings").params).toEqual({ acronym: "ABC" });
    expect(button(section(ctx), "Save").disabled).toBe(true);
    expect(button(section(ctx), "Add folder").disabled).toBe(true);
    ctx.client.last("set_nmr_settings").resolve({ ok: true, result: withFolders([]) });
    await flush();
    expect(button(section(ctx), "Save").disabled).toBe(false);
    expect(section(ctx).querySelector("#nmr-acronym-hint")!.textContent).toBe("");
    // the acronym alone reads nothing new: no scan
    expect(scanCalls(ctx)).toHaveLength(1);
  });

  it("an empty acronym is sent as null (unset)", async () => {
    const ctx = await mount();
    await openWith(ctx, nmrIndex());
    settingsBox(ctx).open = true;
    type(acronym(ctx), "");
    button(section(ctx), "Save").click();
    expect(ctx.client.last("set_nmr_settings").params).toEqual({ acronym: null });
  });

  it("a bad acronym sends nothing and is marked", async () => {
    const ctx = await mount();
    await openWith(ctx, fresh());
    type(acronym(ctx), "1x");
    button(section(ctx), "Save").click();
    expect(ctx.client.callsOf("set_nmr_settings")).toHaveLength(0);
    expect(section(ctx).querySelector("#nmr-acronym-error")!.textContent).toContain("starts with a letter");
    expect(acronym(ctx).getAttribute("aria-invalid")).toBe("true");
    type(acronym(ctx), "ABC");
    button(section(ctx), "Save").click();
    expect(section(ctx).querySelector("#nmr-acronym-error")!.textContent).toBe("");
    expect(acronym(ctx).hasAttribute("aria-invalid")).toBe(false);
    expect(ctx.client.callsOf("set_nmr_settings")).toHaveLength(1);
  });

  it("Add folder saves the list with the new folder at once, clears the field and asks for a scan", async () => {
    const ctx = await mount();
    await openWith(ctx, withFolders(["N:\\a"]));
    type(folderField(ctx), '  "\\\\srv\\share\\nmr"  ');
    button(section(ctx), "Add folder").click();
    expect(ctx.client.last("set_nmr_settings").params).toEqual({ folders: ["N:\\a", "\\\\srv\\share\\nmr"] });
    ctx.client.last("set_nmr_settings").resolve({ ok: true, result: withFolders(["N:\\a", "\\\\srv\\share\\nmr"]) });
    await flush();
    expect(listed(ctx)).toEqual(["N:\\a", "\\\\srv\\share\\nmr"]);
    expect(folderField(ctx).value).toBe("");
    expect(ctx.client.last("nmr_index").params).toEqual({ scan: true });
  });

  it("the settings stay open while folders are added (no collapse once complete)", async () => {
    const ctx = await mount();
    await openWith(ctx, withFolders([]));
    expect(settingsBox(ctx).open).toBe(true);
    type(folderField(ctx), "N:\\mine");
    button(section(ctx), "Add folder").click();
    ctx.client.last("set_nmr_settings").resolve({ ok: true, result: withFolders(["N:\\mine"]) });
    await flush();
    expect(settingsBox(ctx).open).toBe(true);
  });

  it("Enter in the folder field adds it", async () => {
    const ctx = await mount();
    await openWith(ctx, withFolders([]));
    type(folderField(ctx), "N:\\mine");
    folderField(ctx).dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(ctx.client.last("set_nmr_settings").params).toEqual({ folders: ["N:\\mine"] });
  });

  it("a relative or duplicate folder sends nothing and says why", async () => {
    const ctx = await mount();
    await openWith(ctx, withFolders(["N:\\a"]));
    type(folderField(ctx), "data\\nmr");
    button(section(ctx), "Add folder").click();
    expect(section(ctx).querySelector("#nmr-folders-error")!.textContent).toContain("absolute");
    expect(folderField(ctx).getAttribute("aria-invalid")).toBe("true");
    type(folderField(ctx), "n:\\A");
    button(section(ctx), "Add folder").click();
    expect(section(ctx).querySelector("#nmr-folders-error")!.textContent).toContain("already");
    expect(ctx.client.callsOf("set_nmr_settings")).toHaveLength(0);
  });

  it("Remove saves the list without that folder", async () => {
    const ctx = await mount();
    await openWith(ctx, withFolders(["N:\\a", "N:\\b"]));
    settingsBox(ctx).open = true;
    const remove = Array.from(section(ctx).querySelectorAll<HTMLButtonElement>("button")).find((b) => b.getAttribute("aria-label") === "Remove the folder N:\\a")!;
    remove.click();
    expect(ctx.client.last("set_nmr_settings").params).toEqual({ folders: ["N:\\b"] });
    ctx.client.last("set_nmr_settings").resolve({ ok: true, result: withFolders(["N:\\b"]) });
    await flush();
    expect(listed(ctx)).toEqual(["N:\\b"]);
  });

  it("typing in the folder field survives a poll that brings the same settings", async () => {
    const ctx = await mount();
    const run = () => ({ ...fresh(), scan: nmrScan({ state: "running", finished_at: null, folders: [] }) });
    await openWith(ctx, run());
    type(folderField(ctx), "N:\\half typed");
    ctx.pending()[0]!.fn();
    ctx.client.last("nmr_index").resolve({ ok: true, result: run() });
    await flush();
    expect(folderField(ctx).value).toBe("N:\\half typed");
  });

  it("a rejected add shows the host's error and keeps the typed path", async () => {
    const ctx = await mount();
    await openWith(ctx, fresh());
    type(folderField(ctx), "N:\\ok");
    button(section(ctx), "Add folder").click();
    ctx.client.last("set_nmr_settings").resolve({ ok: false, error: { code: "invalid_argument", message: "'N:\\ok' is not a folder." } });
    await flush();
    expect(section(ctx).querySelector(".nmr-settings [role=alert]")!.textContent).toContain("is not a folder");
    expect(folderField(ctx).value).toBe("N:\\ok");
  });
});

describe("NMR tab: row details", () => {
  it("2D and unnamed experiments", async () => {
    const ctx = await mount();
    await openWith(ctx, nmrIndex({ rows: [nmrRow({ experiments: [nmrExperiment({ expno: 10, nucleus: null, pulse_program: null, experiment: null })] })] }));
    expect(cellText(rows(ctx)[0]!, "nmr-spectra")).toBe("10: ?");
  });
});
