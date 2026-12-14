/**
 * The "for_publi" form as typed: a draft of plain texts, and its reading into
 * a `PublicationData` with the contract's ranges (protocol.py, "Publication
 * data"). No DOM. Numbers are read leniently ("0,35" is 0.35); a text that is
 * not a number or is out of range is an error and blocks saving.
 */

import {
  APPEARANCE_COLORS,
  APPEARANCE_STATES,
  HRMS_ION_KEYS,
  HRMS_METHODS,
  MAX_ELUENT_SOLVENTS,
  MAX_IR_TEXT,
  MAX_MZ,
  MAX_PUBLICATION_TEXT,
  MAX_ROTATION,
  type AppearanceColor,
  type AppearanceState,
  type EluentRow,
  type HrmsIonKey,
  type HrmsMethod,
  type PublicationData,
} from "../shared/protocol";
import { DEFAULT_ION_BY_METHOD } from "../shared/publication";

export interface DraftEluentRow {
  solvent: string;
  ratio: string;
}

/** Every field of the form, as the text in its input. */
export interface Draft {
  method: string;
  ion: string;
  found: string;
  rfValue: string;
  eluent: DraftEluentRow[];
  ir: string;
  rotValue: string;
  rotTemp: string;
  rotConc: string;
  rotSolvent: string;
  state: string;
  color: string;
  mpFrom: string;
  mpTo: string;
  decomposes: boolean;
}

/** The temperature the optical rotation is usually measured at. */
export const DEFAULT_ROTATION_TEMPERATURE = "20";

const text = (n: number | null): string => (n === null ? "" : String(n));

/** A draft from stored data (null: an empty form). `chiral`: the temperature is prefilled with 20 when empty. */
export function draftFromData(data: PublicationData | null, chiral: boolean): Draft {
  const eluent = (data?.rf.eluent ?? []).map((r) => ({ solvent: r.solvent, ratio: text(r.ratio) }));
  const draft: Draft = {
    method: data?.hrms.method ?? "",
    ion: data?.hrms.ion ?? "",
    found: text(data?.hrms.found ?? null),
    rfValue: text(data?.rf.value ?? null),
    eluent: eluent.length > 0 ? eluent : [{ solvent: "", ratio: "" }],
    ir: data?.ir ?? "",
    rotValue: text(data?.rotation.value ?? null),
    rotTemp: text(data?.rotation.temperature ?? null),
    rotConc: text(data?.rotation.concentration ?? null),
    rotSolvent: data?.rotation.solvent ?? "",
    state: data?.appearance.state ?? "",
    color: data?.appearance.color ?? "",
    mpFrom: text(data?.melting_point.from ?? null),
    mpTo: text(data?.melting_point.to ?? null),
    decomposes: data?.melting_point.decomposes ?? false,
  };
  if (chiral && draft.rotTemp.trim() === "") draft.rotTemp = DEFAULT_ROTATION_TEMPERATURE;
  return draft;
}

// ------------------------------------------------------------------ fields

const NUMBER_RE = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/;

/** A number as a person types it: "0,35", "−12.3", " 5 ". Null when it is not a number. */
export function parseNumberText(value: string): number | null {
  const t = value.trim().replace(",", ".").replace(/−/g, "-");
  if (!NUMBER_RE.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

const SIMPLE_KEYS = {
  "hrms-method": "method",
  "hrms-ion": "ion",
  "hrms-found": "found",
  "rf-value": "rfValue",
  ir: "ir",
  "rot-value": "rotValue",
  "rot-temp": "rotTemp",
  "rot-conc": "rotConc",
  "rot-solvent": "rotSolvent",
  "app-state": "state",
  "app-color": "color",
  "mp-from": "mpFrom",
  "mp-to": "mpTo",
} as const satisfies Record<string, keyof Draft>;

const ROW_KEY = /^rf-(solvent|ratio)-(\d+)$/;

/** Every key of a field of the form (also the focus key without its "pub-" prefix). */
export function isFieldKey(key: string): boolean {
  return key in SIMPLE_KEYS || key === "mp-dec" || ROW_KEY.test(key);
}

/** The draft after the field `key` got `value`; choosing a method preselects its usual ion. */
export function setDraftField(draft: Draft, key: string, value: string | boolean): Draft {
  if (key === "mp-dec") return { ...draft, decomposes: value === true };
  const str = typeof value === "string" ? value : "";
  const row = ROW_KEY.exec(key);
  if (row) {
    const index = Number(row[2]);
    if (index >= draft.eluent.length) return draft;
    const eluent = draft.eluent.map((r, i) => (i === index ? { ...r, [row[1] as string]: str } : r));
    return { ...draft, eluent };
  }
  if (key in SIMPLE_KEYS) {
    const field = SIMPLE_KEYS[key as keyof typeof SIMPLE_KEYS];
    const next = { ...draft, [field]: str };
    if (key === "hrms-method" && str !== "" && draft.ion === "" && (HRMS_METHODS as readonly string[]).includes(str)) {
      next.ion = DEFAULT_ION_BY_METHOD[str as HrmsMethod];
    }
    return next;
  }
  return draft;
}

export function addEluentRow(draft: Draft): Draft {
  if (draft.eluent.length >= MAX_ELUENT_SOLVENTS) return draft;
  return { ...draft, eluent: [...draft.eluent, { solvent: "", ratio: "" }] };
}

export function removeEluentRow(draft: Draft, index: number): Draft {
  return { ...draft, eluent: draft.eluent.filter((_, i) => i !== index) };
}

// ------------------------------------------------------------------ reading

export interface ParsedDraft {
  data: PublicationData;
  /** Field key -> short message. Empty: the draft can be saved. */
  errors: Record<string, string>;
}

const BAD_NUMBER = "Enter a number";

/** Reads the draft into the object `set_publication` takes, with the contract's checks. */
export function parseDraft(draft: Draft): ParsedDraft {
  const errors: Record<string, string> = {};

  /** Empty -> null; not a number -> error (null); outside the range -> error. */
  function num(key: string, value: string, ok: (n: number) => boolean, rule: string): number | null {
    if (value.trim() === "") return null;
    const n = parseNumberText(value);
    if (n === null) {
      errors[key] = BAD_NUMBER;
      return null;
    }
    if (!ok(n)) {
      errors[key] = rule;
      return null;
    }
    return n;
  }

  function line(key: string, value: string, max: number): string | null {
    const t = value.trim();
    if (t.length > max) {
      errors[key] = `At most ${max} characters`;
      return null;
    }
    return t === "" ? null : t;
  }

  const method = (HRMS_METHODS as readonly string[]).includes(draft.method) ? (draft.method as HrmsMethod) : null;
  const ion = (HRMS_ION_KEYS as readonly string[]).includes(draft.ion) ? (draft.ion as HrmsIonKey) : null;
  const found = num("hrms-found", draft.found, (n) => n > 0 && n <= MAX_MZ, `Between 0 and ${MAX_MZ}`);

  const rfValue = num("rf-value", draft.rfValue, (n) => n > 0 && n <= 1, "Between 0 and 1");
  const eluent: EluentRow[] = [];
  const seen = new Set<string>();
  draft.eluent.forEach((row, i) => {
    const solvent = line(`rf-solvent-${i}`, row.solvent, MAX_PUBLICATION_TEXT);
    const ratio = num(`rf-ratio-${i}`, row.ratio, (n) => n > 0 && n <= 1000, "Between 0 and 1000");
    if (solvent === null) {
      if (row.ratio.trim() !== "" && !errors[`rf-solvent-${i}`]) errors[`rf-solvent-${i}`] = "Name the solvent";
      return;
    }
    const lower = solvent.toLowerCase();
    if (seen.has(lower)) errors[`rf-solvent-${i}`] = "Each solvent only once";
    seen.add(lower);
    eluent.push({ solvent, ratio });
  });
  if (eluent.length > MAX_ELUENT_SOLVENTS) errors["rf-solvent-0"] = `At most ${MAX_ELUENT_SOLVENTS} solvents`;

  const ir = line("ir", draft.ir, MAX_IR_TEXT);

  const rotValue = num("rot-value", draft.rotValue, (n) => Math.abs(n) <= MAX_ROTATION, `At most ${MAX_ROTATION} in size`);
  const rotTemp = num("rot-temp", draft.rotTemp, (n) => n >= -100 && n <= 200, "Between -100 and 200");
  const rotConc = num("rot-conc", draft.rotConc, (n) => n > 0 && n <= 100, "Between 0 and 100");
  const rotSolvent = line("rot-solvent", draft.rotSolvent, MAX_PUBLICATION_TEXT);

  const state = (APPEARANCE_STATES as readonly string[]).includes(draft.state) ? (draft.state as AppearanceState) : null;
  const color = (APPEARANCE_COLORS as readonly string[]).includes(draft.color) ? (draft.color as AppearanceColor) : null;

  const mpFrom = num("mp-from", draft.mpFrom, (n) => n >= -100 && n <= 600, "Between -100 and 600");
  const mpTo = num("mp-to", draft.mpTo, (n) => n >= -100 && n <= 600, "Between -100 and 600");
  if (mpFrom !== null && mpTo !== null && mpTo < mpFrom && !errors["mp-to"]) errors["mp-to"] = "Not below the first value";

  return {
    data: {
      hrms: { method, ion, found },
      rf: { value: rfValue, eluent },
      ir,
      rotation: { value: rotValue, temperature: rotTemp, concentration: rotConc, solvent: rotSolvent },
      appearance: { state, color },
      melting_point: { from: mpFrom, to: mpTo, decomposes: draft.decomposes },
    },
    errors,
  };
}
