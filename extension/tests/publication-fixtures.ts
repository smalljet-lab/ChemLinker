/** Invented "for_publi" answers shared by the panel and catalogue tests. Add new fixtures in your own test file. */
import type { PublicationData, PublicationRow, PublicationState } from "../src/shared/protocol";
import { emptyPublicationData } from "../src/shared/publication";

export function fullPublicationData(): PublicationData {
  return {
    hrms: { method: "ESI", ion: "M+H", found: 122.0965 },
    rf: { value: 0.35, eluent: [{ solvent: "hexane", ratio: 4 }, { solvent: "EtOAc", ratio: 1 }] },
    ir: "2957, 1601, 1462, 1363 cm-1",
    rotation: { value: -12.3, temperature: 20, concentration: 1, solvent: "CHCl3" },
    appearance: { state: "crystalline solid", color: "white" },
    melting_point: { from: 123, to: 125, decomposes: false },
  };
}

export function publicationState(patch: Partial<PublicationState> = {}): PublicationState {
  return {
    id: "EX0001_01_001",
    core_stereo_id: "EX0001_01",
    experiment_ref: "4180",
    experiment_code: "ABC-001",
    experiment_url: "https://eln.example.org/x?pk=4180",
    product_index: 1,
    retired: false,
    selected: false,
    data: null,
    updated_at: null,
    status: {
      complete: false,
      groups: { hrms: "missing", rf: "missing", ir: "missing", rotation: "missing", appearance: "missing", melting_point: "missing" },
      missing: [
        { key: "hrms.method", group: "hrms", label: "HRMS method" },
        { key: "hrms.ion", group: "hrms", label: "HRMS ion type" },
        { key: "hrms.found", group: "hrms", label: "HRMS found m/z" },
        { key: "rf.value", group: "rf", label: "Rf value" },
        { key: "rf.eluent", group: "rf", label: "Rf eluent" },
        { key: "ir", group: "ir", label: "IR peaks" },
        { key: "rotation.value", group: "rotation", label: "Optical rotation value" },
        { key: "rotation.temperature", group: "rotation", label: "Optical rotation temperature" },
        { key: "rotation.concentration", group: "rotation", label: "Optical rotation concentration" },
        { key: "rotation.solvent", group: "rotation", label: "Optical rotation solvent" },
        { key: "appearance.state", group: "appearance", label: "Physical state" },
        { key: "appearance.color", group: "appearance", label: "Color" },
        { key: "melting_point", group: "melting_point", label: "Melting point" },
      ],
    },
    optical: { status: "chiral", label: "chiral" },
    neutral: { formula: "C8H11N", monoisotopic_mass: 121.0891, charge: 0, fragments: 1 },
    holder: null,
    warnings: [],
    ...patch,
  };
}

/** A selected batch with everything entered. */
export function completePublicationState(patch: Partial<PublicationState> = {}): PublicationState {
  return publicationState({
    selected: true,
    data: fullPublicationData(),
    updated_at: "2026-12-14T10:00:00Z",
    status: {
      complete: true,
      groups: { hrms: "ok", rf: "ok", ir: "ok", rotation: "ok", appearance: "ok", melting_point: "ok" },
      missing: [],
    },
    ...patch,
  });
}

export function publicationRow(state: PublicationState, name: string | null = null): PublicationRow {
  const { holder: _holder, ...rest } = state;
  return { ...rest, name };
}

export { emptyPublicationData };
