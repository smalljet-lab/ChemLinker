import { describe, expect, it } from "vitest";
import { isResultOf } from "../src/content/validate";
import { exportResult, siEntry } from "./si-fixtures";

describe("SI result guards", () => {
  it("accepts well-formed answers", () => {
    const e = siEntry();
    expect(isResultOf("si_overview", { entries: [e], folder: "C:\\SI", warnings: [] }, 1)).toBe(true);
    expect(isResultOf("si_overview", { entries: [], folder: "C:\\SI", warnings: ["w"] }, 1)).toBe(true);
    expect(isResultOf("si_entry", { entry: e, warnings: [] }, 1)).toBe(true);
    expect(isResultOf("si_entry", { entry: null, warnings: [] }, 1)).toBe(true);
    expect(isResultOf("set_si_entry", { entry: e, changed: true }, 1)).toBe(true);
    expect(isResultOf("set_si_entry", { entry: null, changed: false }, 1)).toBe(true);
    expect(isResultOf("export_si", exportResult(), 1)).toBe(true);
  });

  it("refuses malformed entries", () => {
    const bad = (patch: object) => isResultOf("si_overview", { entries: [{ ...siEntry(), ...patch }], folder: "x", warnings: [] }, 1);
    expect(bad({})).toBe(true);
    expect(bad({ position: "1" })).toBe(false);
    expect(bad({ label_custom: 0 })).toBe(false);
    expect(bad({ procedure_source: "web" })).toBe(false);
    expect(bad({ procedure_source: null })).toBe(true);
    expect(bad({ spectra: [{ full_id: "x" }] })).toBe(false);
    expect(bad({ lines: [{ key: "odd", text: "x" }] })).toBe(false);
    expect(bad({ missing: [{ key: "yield" }] })).toBe(false);
    expect(bad({ warnings: [1] })).toBe(false);
    expect(bad({ name: 5 })).toBe(false);
    expect(isResultOf("si_overview", { entries: [], warnings: [] }, 1)).toBe(false);
    expect(isResultOf("si_entry", { warnings: [] }, 1)).toBe(false);
    expect(isResultOf("set_si_entry", { entry: null }, 1)).toBe(false);
  });

  it("refuses malformed export answers", () => {
    expect(isResultOf("export_si", { ...exportResult(), files: [{ kind: "exe", path: "x" }] }, 1)).toBe(false);
    expect(isResultOf("export_si", { ...exportResult(), schemes: { written: 1 } }, 1)).toBe(false);
    expect(isResultOf("export_si", { ...exportResult(), office: { chemdraw: true } }, 1)).toBe(false);
    expect(isResultOf("export_si", { ...exportResult(), opened: "no" }, 1)).toBe(false);
    expect(isResultOf("export_si", { ...exportResult(), entries: -1 }, 1)).toBe(false);
  });
});
