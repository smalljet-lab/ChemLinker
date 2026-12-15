import { describe, expect, it } from "vitest";
import { isResultOf } from "../src/content/validate";
import { experimentLabel, experimentsText, filterRows, folderLabel, formatLocalTime, NmrController, noRowsText, parseAcronym, parseNewFolder, scanStatus, settingsComplete, solventsOf } from "../src/compounds/nmr";
import { MAX_NMR_FOLDER_TEXT, MAX_NMR_FOLDERS, NMR_POLL_MS, type BackgroundReply } from "../src/shared/protocol";
import { FakeClient, flush } from "./helpers";
import { nmrExperiment, nmrIndex, nmrRow, nmrScan, nmrScanFolder, nmrSettings } from "./nmr-fixtures";

describe("texts", () => {
  it("experiments as '1: 1H · 2: 13C · 3: 2D cosygpqf'", () => {
    expect(experimentsText(nmrRow())).toBe("1: 1H · 2: 13C · 3: 2D cosygpqf");
    expect(experimentLabel(nmrExperiment({ nucleus: null, pulse_program: "zg" }))).toBe("zg");
    expect(experimentLabel(nmrExperiment({ nucleus: null, pulse_program: null, experiment: null }))).toBe("?");
    expect(experimentLabel(nmrExperiment({ dimensions: 2, pulse_program: null, experiment: "HSQC" }))).toBe("2D HSQC");
    expect(experimentLabel(nmrExperiment({ dimensions: 2, pulse_program: null, experiment: null }))).toBe("2D");
  });
  it("solvents are listed once", () => {
    expect(solventsOf(nmrRow())).toEqual(["CDCl3", "DMSO"]);
    expect(solventsOf(nmrRow({ experiments: [nmrExperiment({ solvent: null })] }))).toEqual([]);
  });
  it("dates and folders", () => {
    expect(formatLocalTime("2026-12-10T09:05:33")).toBe("2026-12-10 09:05");
    expect(formatLocalTime(null)).toBe("");
    expect(formatLocalTime("yesterday")).toBe("yesterday");
    expect(folderLabel("N:\\nmr\\spectrometer\\data")).toBe("…\\spectrometer\\data");
    expect(folderLabel("\\\\server\\share\\nmr\\")).toBe("…\\share\\nmr");
    expect(folderLabel("N:\\nmr")).toBe("N:\\nmr");
  });
  it("empty text names the acronym", () => {
    expect(noRowsText("ABC")).toBe("No dataset with a ABC-… code found yet.");
  });
});

describe("filterRows", () => {
  const rows = [nmrRow(), nmrRow({ code: "ABC-018", dataset: "group500_.4000", title: "Other", path: "N:\\nmr\\x\\group500_.4000", batches: [] })];
  it("is case-insensitive over code, dataset, title, folder and batches", () => {
    expect(filterRows(rows, "")).toHaveLength(2);
    expect(filterRows(rows, "abc-018").map((r) => r.dataset)).toEqual(["group500_.4000"]);
    expect(filterRows(rows, "CHEM.048")).toHaveLength(1);
    expect(filterRows(rows, "nummer")).toHaveLength(1);
    expect(filterRows(rows, "SPECTROMETER")).toHaveLength(2);
    expect(filterRows(rows, "ex0001_01_001")).toHaveLength(1);
    expect(filterRows(rows, "ETHANOL")).toHaveLength(1);
    expect(filterRows(rows, "abc 018")).toHaveLength(1);
    expect(filterRows(rows, "nothing")).toHaveLength(0);
  });
});

describe("scanStatus", () => {
  it("running: per folder read and left", () => {
    const s = scanStatus(nmrScan({ state: "running", folders: [nmrScanFolder({ datasets: 12, pending: 30 }), nmrScanFolder({ path: "N:\\own", datasets: 3, pending: null })] }));
    expect(s.running).toBe(true);
    expect(s.text).toContain("12 read, 30 left");
    expect(s.text).toContain("N:\\own: 3 read");
    expect(s.text).not.toContain("3 read,");
  });
  it("idle: last checked; never scanned", () => {
    expect(scanStatus(nmrScan()).text).toBe("Last checked 2026-12-14 08:00");
    expect(scanStatus(nmrScan({ finished_at: null, folders: [nmrScanFolder({ checked_at: null })] })).text).toBe("Not scanned yet.");
    expect(scanStatus(nmrScan(), false).text).toBe("");
  });
  it("lists unreachable folders and the early stop", () => {
    const s = scanStatus(nmrScan({ folders: [nmrScanFolder({ reachable: false, error: "The network path was not found" }), nmrScanFolder({ path: "Z:\\gone", reachable: false })], error: "boom" }));
    expect(s.problems).toEqual(["N:\\nmr\\spectrometer\\data: The network path was not found", "Z:\\gone: not reachable", "The last scan stopped early: boom"]);
  });
});

describe("parseAcronym / parseNewFolder", () => {
  it("trims and upper-cases the acronym; blank unsets it", () => {
    expect(parseAcronym(" abc ")).toEqual({ ok: true, acronym: "ABC" });
    expect(parseAcronym("  ")).toEqual({ ok: true, acronym: null });
  });
  it("validates the acronym", () => {
    expect(parseAcronym("1ABC")).toMatchObject({ ok: false, error: expect.stringContaining("letter") });
    expect(parseAcronym("AB-C")).toMatchObject({ ok: false });
    expect(parseAcronym("ABCDEFGHIJK")).toMatchObject({ ok: false });
  });
  it("adds a trimmed folder (Explorer's quotes dropped) after the others", () => {
    expect(parseNewFolder("  N:\\b  ", ["N:\\a"])).toEqual({ ok: true, folders: ["N:\\a", "N:\\b"] });
    expect(parseNewFolder('"\\\\srv\\share\\nmr"', [])).toEqual({ ok: true, folders: ["\\\\srv\\share\\nmr"] });
    expect(parseNewFolder("C:/data/nmr", [])).toEqual({ ok: true, folders: ["C:/data/nmr"] });
    expect(parseNewFolder("/Volumes/NMR/data", [])).toEqual({ ok: true, folders: ["/Volumes/NMR/data"] });
  });
  it("refuses an empty, relative, duplicate or one-too-many folder", () => {
    expect(parseNewFolder("   ", [])).toMatchObject({ ok: false, error: expect.stringContaining("path") });
    expect(parseNewFolder("data\\nmr", [])).toMatchObject({ ok: false, error: expect.stringContaining("absolute") });
    expect(parseNewFolder("n:\\A\\", ["N:\\a"])).toMatchObject({ ok: false, error: expect.stringContaining("already") });
    const many = Array.from({ length: MAX_NMR_FOLDERS }, (_, i) => `N:\\f${i}`);
    expect(parseNewFolder("N:\\new", many)).toMatchObject({ ok: false, error: expect.stringContaining(String(MAX_NMR_FOLDERS)) });
    expect(parseNewFolder("N:\\" + "x".repeat(MAX_NMR_FOLDER_TEXT), [])).toMatchObject({ ok: false, error: expect.stringContaining("at most") });
  });
  it("settingsComplete needs acronym and a folder", () => {
    expect(settingsComplete(nmrSettings())).toBe(true);
    expect(settingsComplete(nmrSettings({ acronym: null }))).toBe(false);
    expect(settingsComplete(nmrSettings({ folders: [] }))).toBe(false);
  });
});

describe("result guards", () => {
  it("accept a well-formed index for both ops, refuse malformed ones", () => {
    expect(isResultOf("nmr_index", nmrIndex(), 1)).toBe(true);
    expect(isResultOf("set_nmr_settings", nmrIndex({ rows: [] }), 1)).toBe(true);
    expect(isResultOf("nmr_index", { ...nmrIndex(), rows: [{ ...nmrRow(), batches: [{ full_id: 1 }] }] }, 1)).toBe(false);
    expect(isResultOf("nmr_index", { ...nmrIndex(), scan: { ...nmrScan(), state: "paused" } }, 1)).toBe(false);
    expect(isResultOf("nmr_index", { ...nmrIndex(), rows: [nmrRow({ experiments: [{ ...nmrExperiment(), dimensions: 3 as never }] })] }, 1)).toBe(false);
    expect(isResultOf("nmr_index", { ...nmrIndex(), warnings: [1] }, 1)).toBe(false);
    expect(isResultOf("nmr_index", { rows: [] }, 1)).toBe(false);
  });
});

describe("NmrController polling", () => {
  function setup() {
    const client = new FakeClient();
    const timers: { fn: () => void; ms: number; cancelled: boolean }[] = [];
    const schedule = (fn: () => void, ms: number) => {
      const t: { fn: () => void; ms: number; cancelled: boolean } = { ms, cancelled: false, fn: () => { t.cancelled = true; fn(); } };
      timers.push(t);
      return () => {
        t.cancelled = true;
      };
    };
    const announced: string[] = [];
    const controller = new NmrController(client, { onChange: () => {}, announce: (m) => announced.push(m) }, schedule);
    const live = () => timers.filter((t) => !t.cancelled);
    const ok = (call: ReturnType<FakeClient["last"]>, result: unknown) => call.resolve({ ok: true, result } as BackgroundReply);
    return { client, controller, timers, live, announced, ok };
  }
  const running = () => nmrIndex({ scan: nmrScan({ state: "running", finished_at: null }) });

  it("start asks with scan:true; polls without scan while running; stops when idle", async () => {
    const { client, controller, live, ok, announced } = setup();
    controller.start();
    expect(client.last("nmr_index").params).toEqual({ scan: true });
    ok(client.last("nmr_index"), running());
    await flush();
    expect(live()).toHaveLength(1);
    expect(live()[0]!.ms).toBe(NMR_POLL_MS);
    live()[0]!.fn();
    expect(client.callsOf("nmr_index")).toHaveLength(2);
    expect(client.last("nmr_index").params).toEqual({});
    ok(client.last("nmr_index"), running());
    await flush();
    expect(live()).toHaveLength(1);
    live()[0]!.fn();
    ok(client.last("nmr_index"), nmrIndex());
    await flush();
    expect(client.callsOf("nmr_index")).toHaveLength(3);
    expect(controller.state.result?.scan.state).toBe("idle");
    expect(announced).toContain("The NMR scan finished.");
    expect(live()).toHaveLength(0);
    const before = client.calls.length;
    for (const t of live()) t.fn();
    expect(client.calls.length).toBe(before);
  });

  it("never has two requests in flight", async () => {
    const { client, controller, live, ok } = setup();
    controller.start();
    controller.refresh();
    controller.refresh();
    expect(client.callsOf("nmr_index")).toHaveLength(1);
    ok(client.last("nmr_index"), running());
    await flush();
    live()[0]!.fn();
    controller.refresh();
    expect(client.callsOf("nmr_index")).toHaveLength(2);
  });

  it("dispose stops polling and ignores late answers", async () => {
    const { client, controller, live, ok } = setup();
    controller.start();
    ok(client.last("nmr_index"), running());
    await flush();
    expect(live()).toHaveLength(1);
    controller.dispose();
    expect(live()).toHaveLength(0);
    controller.refresh();
    expect(client.callsOf("nmr_index")).toHaveLength(1);
    const c2 = setup();
    c2.controller.start();
    c2.controller.dispose();
    c2.ok(c2.client.last("nmr_index"), running());
    await flush();
    expect(c2.live()).toHaveLength(0);
    expect(c2.controller.state.result).toBeNull();
  });

  it("an error stops the polling and is kept in the state", async () => {
    const { client, controller, live } = setup();
    controller.start();
    client.last("nmr_index").resolve({ ok: false, error: { code: "host_timeout", message: "slow" } });
    await flush();
    expect(controller.state.error?.message).toBe("slow");
    expect(live()).toHaveLength(0);
  });

  it("save sends the params, replaces the state and scans when the folders changed", async () => {
    const { client, controller, ok } = setup();
    controller.start();
    ok(client.last("nmr_index"), nmrIndex({ settings: nmrSettings({ acronym: null, folders: [] }) }));
    await flush();
    const done = controller.save({ acronym: "ABC", folders: ["N:\\a"] });
    expect(client.last("set_nmr_settings").params).toEqual({ acronym: "ABC", folders: ["N:\\a"] });
    ok(client.last("set_nmr_settings"), nmrIndex({ settings: nmrSettings({ folders: ["N:\\a"] }) }));
    expect(await done).toBe(true);
    expect(controller.state.result?.settings.folders).toEqual(["N:\\a"]);
    expect(client.last("nmr_index").params).toEqual({ scan: true });
    // only the acronym changed: no scan
    const n = client.callsOf("nmr_index").length;
    ok(client.last("nmr_index"), nmrIndex({ settings: nmrSettings({ folders: ["N:\\a"] }) }));
    await flush();
    const again = controller.save({ acronym: "UVW" });
    ok(client.last("set_nmr_settings"), nmrIndex({ settings: nmrSettings({ acronym: "UVW", folders: ["N:\\a"] }) }));
    await again;
    expect(client.callsOf("nmr_index")).toHaveLength(n);
  });

  it("a failed save keeps the old result and reports the error", async () => {
    const { client, controller, ok } = setup();
    controller.start();
    ok(client.last("nmr_index"), nmrIndex());
    await flush();
    const done = controller.save({ acronym: "ABC" });
    client.last("set_nmr_settings").resolve({ ok: false, error: { code: "invalid_argument", message: "bad folder" } });
    expect(await done).toBe(false);
    expect(controller.state.saveError?.message).toBe("bad folder");
    expect(controller.state.result?.settings.acronym).toBe("ABC");
  });
});
