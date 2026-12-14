/**
 * "for_publi" of one card: loads the state of the card's batch (`publication`),
 * sends the tick and the form's data (`set_publication`), and keeps the draft
 * the user types.
 *
 * No DOM. Rules:
 * - The state is loaded once per batch ID (`setBatch`); a new ID loads again.
 * - The draft is created once from the loaded data. Answers never overwrite
 *   it, so nothing typed meanwhile is lost.
 * - At most one `set_publication` runs at a time; what is wanted next is
 *   worked out when the answer arrives (the latest tick, the latest data).
 * - Data is sent (the whole object) only when the draft has no invalid field,
 *   `debounceMs` after the last edit, and at once on `flush` (change / blur).
 *   A failed save is not repeated until the user edits again.
 * - Ticking and unticking send `data: null`: the host keeps what is stored.
 */

import {
  BATCH_RETIRED,
  PUBLICATION_TAKEN,
  type BackgroundReply,
  type HostError,
  type PublicationHolder,
  type PublicationState,
  type SetPublicationParams,
} from "../shared/protocol";
import type { HostClient } from "./host-client";
import {
  addEluentRow,
  draftFromData,
  parseDraft,
  removeEluentRow,
  setDraftField,
  type Draft,
  type ParsedDraft,
} from "./publication-draft";

export const PUBLICATION_DEBOUNCE_MS = 800;

export interface PublicationUi {
  /** The batch this is about; null: the card has no batch. */
  id: string | null;
  load: "idle" | "loading" | "ready" | "error";
  loadError: HostError | null;
  /** What the host stored, as of its last answer. */
  server: PublicationState | null;
  draft: Draft | null;
  /** The tick the user asked for and the host has not confirmed yet. */
  wantSelected: boolean | null;
  /** Why the last tick failed (not `publication_taken`, which sets `taken`). */
  tickError: HostError | null;
  /** The batch that holds the stereo variant, after a `publication_taken` answer. */
  taken: PublicationHolder | null;
  /** The draft has edits that were not sent (or not confirmed) yet. */
  dirty: boolean;
  /** A `set_publication` is running. */
  saving: boolean;
  /** The last data save was confirmed and nothing was edited since. */
  saved: boolean;
  saveError: HostError | null;
}

export interface PublicationHooks {
  onChange(): void;
  announce?(message: string): void;
}

export interface PublicationOptions {
  schedule?: (fn: () => void, ms: number) => () => void;
  debounceMs?: number;
}

function defaultSchedule(fn: () => void, ms: number): () => void {
  const handle = setTimeout(fn, ms);
  return () => clearTimeout(handle);
}

const IDLE: PublicationUi = Object.freeze({
  id: null,
  load: "idle",
  loadError: null,
  server: null,
  draft: null,
  wantSelected: null,
  tickError: null,
  taken: null,
  dirty: false,
  saving: false,
  saved: false,
  saveError: null,
}) as PublicationUi;

function failure(error: unknown): { ok: false; error: HostError } {
  return { ok: false, error: { code: "internal_error", message: String(error) } };
}

export class PublicationController {
  private s: PublicationUi = IDLE;
  private readonly schedule: (fn: () => void, ms: number) => () => void;
  private readonly debounceMs: number;
  private loadSeq = 0;
  /** Counts edits; a save confirms only the edits it carried. */
  private rev = 0;
  /** The edit count of the last failed data save. */
  private failedRev = -1;
  private cancelTimer: (() => void) | null = null;
  private timerPending = false;
  private inflight = false;
  private disposed = false;
  /** True while the panel replaces the card's elements (a removed input must not count as a blur). */
  rendering = false;

  constructor(
    private readonly client: HostClient,
    private readonly hooks: PublicationHooks,
    options: PublicationOptions = {},
  ) {
    this.schedule = options.schedule ?? defaultSchedule;
    this.debounceMs = options.debounceMs ?? PUBLICATION_DEBOUNCE_MS;
  }

  get ui(): Readonly<PublicationUi> {
    return this.s;
  }

  /** The draft read with the contract's checks; null without a draft. */
  parsed(): ParsedDraft | null {
    return this.s.draft ? parseDraft(this.s.draft) : null;
  }

  /** The tick as shown: what the user asked for, else what the host stores. */
  get ticked(): boolean {
    return this.s.wantSelected ?? this.s.server?.selected ?? false;
  }

  /** Why the tick cannot be changed now; null when it can. */
  get tickBlocked(): "loading" | "retired" | "holder" | "error" | null {
    const { load, server } = this.s;
    if (load === "loading" || load === "idle") return "loading";
    if (load === "error" || !server) return "error";
    if (server.retired) return "retired";
    if (!server.selected && server.holder) return "holder";
    return null;
  }

  private update(patch: Partial<PublicationUi>): void {
    this.s = { ...this.s, ...patch };
    this.hooks.onChange();
  }

  /** Quietly (the caller is rendering): the ID of the card's batch, or null. Loads when it is a new one. */
  setBatch(id: string | null): void {
    if (this.disposed || id === this.s.id) return;
    this.cancelTimer?.();
    this.cancelTimer = null;
    this.timerPending = false;
    this.rev = 0;
    this.failedRev = -1;
    this.s = { ...IDLE, id };
    if (id !== null) void this.load(false);
  }

  /** Loads again (after an error or a refused tick). */
  reload(): void {
    if (this.s.id !== null) void this.load(true);
  }

  private async load(notify: boolean): Promise<void> {
    const id = this.s.id;
    if (id === null) return;
    const seq = ++this.loadSeq;
    // Without a state yet the form waits; with one (a reload) it stays as it is.
    if (!this.s.server) this.s = { ...this.s, load: "loading", loadError: null };
    if (notify) this.hooks.onChange();
    let reply: BackgroundReply<"publication">;
    try {
      reply = await this.client.request("publication", { id });
    } catch (error) {
      reply = failure(error);
    }
    if (this.disposed || seq !== this.loadSeq || this.s.id !== id) return;
    if (reply.ok) {
      const state = reply.result;
      const draft = this.s.draft ?? draftFromData(state.data, state.optical.status === "chiral");
      this.update({ load: "ready", loadError: null, server: state, draft });
    } else if (this.s.server) {
      this.update({ loadError: reply.error });
    } else {
      this.update({ load: "error", loadError: reply.error });
      this.hooks.announce?.(`The publication data could not be loaded: ${reply.error.message}`);
    }
  }

  /** The user ticks or unticks "for_publi". */
  tick(selected: boolean): void {
    const { server } = this.s;
    if (this.disposed || !server || this.tickBlocked !== null) return;
    this.s = { ...this.s, tickError: null, taken: null };
    const want = selected === server.selected ? null : selected;
    this.update({ wantSelected: want });
    this.pump(false);
  }

  /** The user changed one field. */
  edit(key: string, value: string | boolean): void {
    const draft = this.s.draft;
    if (!draft || this.disposed) return;
    const next = setDraftField(draft, key, value);
    if (next === draft) return;
    this.touch(next);
  }

  addSolvent(): void {
    const draft = this.s.draft;
    if (!draft) return;
    const next = addEluentRow(draft);
    if (next !== draft) this.touch(next);
  }

  removeSolvent(index: number): void {
    const draft = this.s.draft;
    if (!draft) return;
    this.touch(removeEluentRow(draft, index));
    this.flush();
  }

  private touch(draft: Draft): void {
    this.rev += 1;
    this.cancelTimer?.();
    this.timerPending = true;
    this.cancelTimer = this.schedule(() => {
      this.cancelTimer = null;
      this.timerPending = false;
      this.pump(true);
    }, this.debounceMs);
    this.update({ draft, dirty: true, saved: false, saveError: null });
  }

  /** Sends pending edits now (a select or tick box changed, or a field lost focus). */
  flush(): void {
    if (this.disposed) return;
    this.cancelTimer?.();
    this.cancelTimer = null;
    this.timerPending = false;
    this.pump(true);
  }

  /**
   * Sends what is wanted next, when nothing is running: first the latest tick
   * (data typed before an untick is sent first, so it is not lost), else the
   * data when `dataDue`.
   */
  private pump(dataDue: boolean): void {
    const { server, id, draft } = this.s;
    if (this.inflight || this.disposed || !server || id === null) return;
    const want = this.s.wantSelected;
    const edits = this.s.dirty && draft !== null && this.rev !== this.failedRev ? parseDraft(draft) : null;
    const valid = edits !== null && Object.keys(edits.errors).length === 0;
    if (want !== null && want !== server.selected) {
      if (server.selected && !want && valid) {
        void this.send({ id, selected: true, data: edits.data }, "data");
      } else {
        void this.send({ id, selected: want, data: null }, "tick");
      }
    } else if (dataDue && server.selected && !server.retired && valid) {
      void this.send({ id, selected: true, data: edits.data }, "data");
    }
  }

  private async send(params: SetPublicationParams, kind: "tick" | "data"): Promise<void> {
    const sentRev = this.rev;
    this.inflight = true;
    this.update({ saving: true, ...(kind === "data" ? { saveError: null } : {}) });
    let reply: BackgroundReply<"set_publication">;
    try {
      reply = await this.client.request("set_publication", params);
    } catch (error) {
      reply = failure(error);
    }
    this.inflight = false;
    if (this.disposed || this.s.id !== params.id) return;
    if (reply.ok) {
      const result = reply.result;
      const patch: Partial<PublicationUi> = { saving: false, server: result };
      if (kind === "tick") {
        patch.wantSelected = this.s.wantSelected === result.selected ? null : this.s.wantSelected;
        patch.tickError = null;
      } else if (this.rev === sentRev) {
        patch.dirty = false;
        patch.saved = true;
      }
      this.update(patch);
      this.hooks.announce?.(kind === "tick" ? (result.selected ? "Marked for publication." : "No longer marked for publication.") : "Saved.");
    } else {
      const error = reply.error;
      if (kind === "tick") {
        const patch: Partial<PublicationUi> = { saving: false, wantSelected: null };
        if (error.code === PUBLICATION_TAKEN) patch.taken = error.holder ?? null;
        else patch.tickError = error;
        this.update(patch);
        this.hooks.announce?.(`Could not change for_publi: ${error.message}`);
        if (error.code === PUBLICATION_TAKEN || error.code === BATCH_RETIRED) this.reload();
      } else {
        this.failedRev = sentRev;
        this.update({ saving: false, saveError: error });
        this.hooks.announce?.(`Could not save the publication data: ${error.message}`);
        if (error.code === BATCH_RETIRED) this.reload();
      }
    }
    this.pump(!this.timerPending);
  }

  /** Edits still waiting for the debounce are sent before the card goes away. */
  dispose(): void {
    if (!this.disposed && this.timerPending) this.flush();
    this.disposed = true;
    this.cancelTimer?.();
    this.cancelTimer = null;
  }
}
