/**
 * Autosave and revision bookkeeping.
 *
 * Two copies of the student's work are kept:
 *  - a local, encrypted recovery copy, written shortly after every change;
 *  - the server copy, sent while unsynchronised changes exist.
 *
 * A revision counts as saved only when the server has acknowledged it. The
 * status shown to the student ("Saved", "Saving", "Not yet synchronised")
 * follows the acknowledgements, not the attempts.
 *
 * This class has no timers. The caller decides when to call `saveLocal()` and
 * `sync()`, which keeps the rules here testable.
 */

import type { RevisionAck, RevisionUpload } from '@securec/shared-types';

export interface LocalRecord {
  questionId: string;
  revisionNo: number;
  source: string;
  sha256: string;
  createdAt: string;
  acknowledged: boolean;
}

export interface AutosaveDeps {
  saveLocal(record: LocalRecord): Promise<void>;
  markLocalAcknowledged(questionId: string, revisionNo: number): Promise<void>;
  /** Upload revisions. Must reject when the server could not be reached. */
  upload(items: RevisionUpload[]): Promise<RevisionAck[]>;
  hash(text: string): Promise<string>;
  nowIso(): string;
  /** False while the connection to the server is known to be down. */
  isOnline(): boolean;
}

export type SaveState = 'saved' | 'unsaved' | 'unsynced' | 'offline' | 'held' | 'error';

export interface SaveStatus {
  state: SaveState;
  /** Questions with changes the server has not acknowledged. */
  pending: number;
  lastSyncedAt: string | null;
  message: string;
}

interface Pending {
  revisionNo: number;
  source: string;
  sha256: string;
  createdAt: string;
  offline: boolean;
}

interface Doc {
  source: string;
  dirty: boolean;
  /** Checksum of the newest revision written locally. */
  localSha: string | null;
  /** Checksum of the newest revision the server acknowledged. */
  syncedSha: string | null;
  lastRevisionNo: number;
  pending: Pending | null;
}

export interface InitialDocument {
  source: string;
  /** Highest revision number already used for this question (0 if none). */
  lastRevisionNo: number;
  /** True when `source` is exactly what the server already holds. */
  synced: boolean;
  /** A locally recovered revision the server has not acknowledged. */
  unsynced?: { revisionNo: number; createdAt: string };
}

export class RevisionManager {
  private readonly docs = new Map<string, Doc>();
  private lastSyncedAt: string | null = null;
  private lastError = '';
  private held = false;
  private syncing: Promise<boolean> | null = null;
  private readonly listeners = new Set<(status: SaveStatus) => void>();

  constructor(private readonly deps: AutosaveDeps) {}

  async init(questionId: string, initial: InitialDocument): Promise<void> {
    const sha = await this.deps.hash(initial.source);
    const doc: Doc = {
      source: initial.source,
      dirty: false,
      localSha: sha,
      syncedSha: initial.synced ? sha : null,
      lastRevisionNo: initial.lastRevisionNo,
      pending: null,
    };
    if (initial.unsynced) {
      // Work recovered from this computer that never reached the server.
      doc.pending = {
        revisionNo: initial.unsynced.revisionNo,
        source: initial.source,
        sha256: sha,
        createdAt: initial.unsynced.createdAt,
        offline: true,
      };
      doc.lastRevisionNo = Math.max(doc.lastRevisionNo, initial.unsynced.revisionNo);
    }
    this.docs.set(questionId, doc);
    this.emit();
  }

  has(questionId: string): boolean {
    return this.docs.has(questionId);
  }

  getSource(questionId: string): string {
    return this.docs.get(questionId)?.source ?? '';
  }

  /** Record the editor's current text. Cheap; call on every change. */
  setSource(questionId: string, source: string): void {
    const doc = this.docs.get(questionId);
    if (!doc || doc.source === source) return;
    doc.source = source;
    doc.dirty = true;
    this.emit();
  }

  /** Write every changed document to the local recovery store as a new revision. */
  async saveLocal(): Promise<void> {
    for (const [questionId, doc] of this.docs) {
      if (!doc.dirty) continue;
      const source = doc.source;
      const sha = await this.deps.hash(source);
      if (doc.source !== source) continue; // changed while hashing; the next pass picks it up
      doc.dirty = false;
      if (sha === doc.localSha) continue;
      const pending: Pending = {
        revisionNo: doc.lastRevisionNo + 1,
        source,
        sha256: sha,
        createdAt: this.deps.nowIso(),
        offline: !this.deps.isOnline(),
      };
      try {
        await this.deps.saveLocal({ questionId, ...pending, acknowledged: false });
      } catch {
        // The local copy failed; keep trying to reach the server, and say so.
        this.lastError = 'The local recovery copy could not be written.';
      }
      doc.lastRevisionNo = pending.revisionNo;
      doc.localSha = sha;
      doc.pending = sha === doc.syncedSha ? null : pending;
    }
    this.emit();
  }

  /**
   * Send unsynchronised revisions to the server. Returns true when nothing is
   * left to send. Concurrent calls share one upload.
   */
  sync(): Promise<boolean> {
    if (this.syncing) return this.syncing;
    this.syncing = this.runSync().finally(() => {
      this.syncing = null;
    });
    return this.syncing;
  }

  private async runSync(): Promise<boolean> {
    const batch: { questionId: string; pending: Pending }[] = [];
    for (const [questionId, doc] of this.docs) {
      if (doc.pending) batch.push({ questionId, pending: doc.pending });
    }
    if (batch.length === 0) return true;
    let acks: RevisionAck[];
    try {
      acks = await this.deps.upload(
        batch.map(({ questionId, pending }) => ({
          question_id: questionId,
          revision_no: pending.revisionNo,
          source: pending.source,
          sha256: pending.sha256,
          client_created_at: pending.createdAt,
          origin: pending.offline ? 'OFFLINE_BUFFERED' : 'ONLINE',
        })),
      );
    } catch (error) {
      this.lastError = error instanceof Error ? error.message : 'Synchronisation failed.';
      this.emit();
      return false;
    }
    this.lastError = '';
    this.held = false;
    for (const ack of acks) {
      const doc = this.docs.get(ack.question_id);
      const sent = batch.find((item) => item.questionId === ack.question_id)?.pending;
      if (!doc || !sent) continue;
      if (ack.status === 'STORED' || ack.status === 'DUPLICATE' || ack.status === 'UNCHANGED') {
        doc.syncedSha = sent.sha256;
        this.lastSyncedAt = this.deps.nowIso();
        // A newer revision may have been created while this one was in flight.
        if (doc.pending && doc.pending.revisionNo === sent.revisionNo) doc.pending = null;
        await this.deps.markLocalAcknowledged(ack.question_id, sent.revisionNo).catch(() => undefined);
      } else if (ack.status === 'QUARANTINED') {
        // The session is suspended, awaiting recovery or over. The server kept the copy for staff
        // review but will not use it. Stop offering it; the local copy stays.
        this.held = true;
        if (doc.pending && doc.pending.revisionNo === sent.revisionNo) doc.pending = null;
      } else if (ack.reason === 'REVISION_CONFLICT') {
        // The number is taken by different content (for example after a reinstall). Renumber and resend.
        const next = Math.max(ack.latest_revision_no ?? 0, doc.lastRevisionNo) + 1;
        doc.lastRevisionNo = next;
        if (doc.pending && doc.pending.revisionNo === sent.revisionNo) doc.pending = { ...sent, revisionNo: next };
      } else {
        this.lastError = `The server did not accept the latest save (${ack.reason ?? 'rejected'}).`;
        if (ack.reason !== 'SESSION_NOT_STARTED' && doc.pending && doc.pending.revisionNo === sent.revisionNo) doc.pending = null;
      }
    }
    this.emit();
    return this.pendingCount() === 0;
  }

  /**
   * Offer again, as new revisions, whatever the server holds only as a held copy.
   *
   * While a session is suspended or awaiting recovery the server keeps what it is sent for staff
   * to review and does not use it. That is where work recovered after a crash ends up, because the
   * application uploads it before an invigilator has authorised the session to continue. Without
   * this step that work would reach the examination only if the student happened to edit the same
   * question again; a question finished before the crash would be submitted in its older version.
   *
   * Call when the session becomes active again. Returns the number of questions offered again.
   */
  async reofferHeld(): Promise<number> {
    if (!this.held) return 0;
    let offered = 0;
    for (const [questionId, doc] of this.docs) {
      if (doc.pending || doc.dirty || doc.localSha === null || doc.localSha === doc.syncedSha) continue;
      const pending: Pending = {
        revisionNo: doc.lastRevisionNo + 1,
        source: doc.source,
        sha256: doc.localSha,
        createdAt: this.deps.nowIso(),
        // Marked as work that was not synchronised when it was written, which is what it is.
        offline: true,
      };
      await this.deps.saveLocal({ questionId, ...pending, acknowledged: false }).catch(() => undefined);
      doc.lastRevisionNo = pending.revisionNo;
      doc.pending = pending;
      offered += 1;
    }
    this.held = false;
    this.emit();
    return offered;
  }

  /** Save locally, then synchronise. Used before compiling, submitting, and on any incident. */
  async flush(): Promise<boolean> {
    await this.saveLocal();
    return this.sync();
  }

  /**
   * The revision to attach to a compile request or a final submission: the
   * current text, under the number of its newest local revision.
   */
  async snapshot(questionId: string): Promise<RevisionUpload | null> {
    await this.saveLocal();
    const doc = this.docs.get(questionId);
    if (!doc) return null;
    const revisionNo = Math.max(1, doc.pending?.revisionNo ?? doc.lastRevisionNo);
    if (doc.lastRevisionNo === 0) doc.lastRevisionNo = 1;
    return {
      question_id: questionId,
      revision_no: revisionNo,
      source: doc.source,
      sha256: doc.localSha ?? (await this.deps.hash(doc.source)),
      client_created_at: doc.pending?.createdAt ?? this.deps.nowIso(),
    };
  }

  /** Note that the server stored a revision through another request (compile, submit). */
  async confirmSynced(questionId: string, revisionNo: number, sha256: string): Promise<void> {
    const doc = this.docs.get(questionId);
    if (!doc) return;
    doc.syncedSha = sha256;
    doc.lastRevisionNo = Math.max(doc.lastRevisionNo, revisionNo);
    if (doc.pending && doc.pending.sha256 === sha256) doc.pending = null;
    this.lastSyncedAt = this.deps.nowIso();
    await this.deps.markLocalAcknowledged(questionId, revisionNo).catch(() => undefined);
    this.emit();
  }

  /** Current text of every question, for the final submission. */
  async finalSources(): Promise<RevisionUpload[]> {
    const items: RevisionUpload[] = [];
    for (const questionId of this.docs.keys()) {
      const item = await this.snapshot(questionId);
      if (item) items.push(item);
    }
    return items;
  }

  pendingCount(): number {
    let count = 0;
    for (const doc of this.docs.values()) if (doc.pending || doc.dirty) count += 1;
    return count;
  }

  status(): SaveStatus {
    const pending = this.pendingCount();
    const dirty = [...this.docs.values()].some((doc) => doc.dirty);
    let state: SaveState;
    let message: string;
    if (pending === 0) {
      state = this.held ? 'held' : 'saved';
      message = this.held ? 'Saved on this computer. The session is not accepting changes.' : 'All changes saved';
    } else if (!this.deps.isOnline()) {
      state = 'offline';
      message = 'Offline: saved on this computer, not yet on the server';
    } else if (this.lastError) {
      state = 'error';
      message = this.lastError;
    } else if (dirty) {
      state = 'unsaved';
      message = 'Saving';
    } else {
      state = 'unsynced';
      message = 'Saved on this computer; sending to the server';
    }
    return { state, pending, lastSyncedAt: this.lastSyncedAt, message };
  }

  subscribe(listener: (status: SaveStatus) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private emit(): void {
    const status = this.status();
    for (const listener of this.listeners) listener(status);
  }
}
