/**
 * Local recovery store.
 *
 * Keeps the newest revision of each question on disk so that work survives a
 * crash, a closed window, a flat battery or a network outage. Each record is
 * encrypted with the operating system's credential storage (Electron
 * `safeStorage`: DPAPI on Windows, Keychain on macOS, the desktop keyring on
 * Linux) when that is available.
 *
 * This protects the file from casual reading by other users and programs. It
 * does not make the file tamper-proof against the laptop's owner, and it is
 * not presented as such: the server marks revisions restored from here as
 * unverified.
 *
 * Writes are atomic (temporary file, then rename) so an interrupted write
 * cannot destroy the previous copy.
 */

import { createHash } from 'node:crypto';
import { mkdir, readdir, readFile, rename, rm, stat, statfs, writeFile } from 'node:fs/promises';
import path from 'node:path';

const UUID = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
const MAGIC = Buffer.from('SCX1');
const EVENTS_FILE = 'events.rec';

export interface Cipher {
  /** True when records are protected by real operating-system encryption. */
  available(): boolean;
  encrypt(text: string): Buffer;
  decrypt(data: Buffer): string;
}

export interface RecoveryRecord {
  sessionId: string;
  questionId: string;
  revisionNo: number;
  source: string;
  sha256: string;
  createdAt: string;
  acknowledged: boolean;
}

export interface LoadedRecord extends RecoveryRecord {
  /** Highest revision number the server is known to have acknowledged. */
  acknowledgedRevisionNo: number;
}

export interface StoreHealth {
  writable: boolean;
  encrypted: boolean;
  freeBytes: number | null;
}

interface FilePayload {
  v: 1;
  latest: RecoveryRecord;
  acknowledgedRevisionNo: number;
}

function assertId(value: string, what: string): void {
  if (!UUID.test(value)) throw new Error(`invalid ${what}`);
}

function sha256(text: string): string {
  return createHash('sha256').update(text, 'utf8').digest('hex');
}

export class RecoveryStore {
  constructor(
    private readonly root: string,
    private readonly cipher: Cipher,
  ) {}

  private sessionDir(sessionId: string): string {
    assertId(sessionId, 'session identifier');
    return path.join(this.root, sessionId.toLowerCase());
  }

  private recordPath(sessionId: string, questionId: string): string {
    assertId(questionId, 'question identifier');
    return path.join(this.sessionDir(sessionId), `${questionId.toLowerCase()}.rec`);
  }

  private encode(payload: unknown): Buffer {
    const json = JSON.stringify(payload);
    if (this.cipher.available()) {
      return Buffer.concat([MAGIC, Buffer.from([1]), this.cipher.encrypt(json)]);
    }
    return Buffer.concat([MAGIC, Buffer.from([0]), Buffer.from(json, 'utf8')]);
  }

  private decode(data: Buffer): unknown {
    if (data.length < 5 || !data.subarray(0, 4).equals(MAGIC)) throw new Error('not a recovery record');
    const body = data.subarray(5);
    const text = data[4] === 1 ? this.cipher.decrypt(body) : body.toString('utf8');
    return JSON.parse(text);
  }

  private async writeAtomic(file: string, data: Buffer): Promise<void> {
    await mkdir(path.dirname(file), { recursive: true });
    const temporary = `${file}.${process.pid}.tmp`;
    await writeFile(temporary, data, { mode: 0o600 });
    await rename(temporary, file);
  }

  private async readPayload(file: string): Promise<FilePayload | null> {
    try {
      const payload = this.decode(await readFile(file)) as FilePayload;
      if (payload?.v !== 1 || typeof payload.latest?.source !== 'string') return null;
      // A record whose content does not match its checksum is corrupt; do not offer it.
      if (sha256(payload.latest.source) !== payload.latest.sha256) return null;
      return payload;
    } catch {
      return null;
    }
  }

  /** Store a revision. An older revision never overwrites a newer one. */
  async save(record: RecoveryRecord): Promise<void> {
    if (sha256(record.source) !== record.sha256) throw new Error('checksum does not match the source');
    const file = this.recordPath(record.sessionId, record.questionId);
    const existing = await this.readPayload(file);
    if (existing && existing.latest.revisionNo > record.revisionNo) return;
    const acknowledged = Math.max(existing?.acknowledgedRevisionNo ?? 0, record.acknowledged ? record.revisionNo : 0);
    await this.writeAtomic(file, this.encode({ v: 1, latest: record, acknowledgedRevisionNo: acknowledged } satisfies FilePayload));
  }

  async markAcknowledged(sessionId: string, questionId: string, revisionNo: number): Promise<void> {
    const file = this.recordPath(sessionId, questionId);
    const existing = await this.readPayload(file);
    if (!existing) return;
    const acknowledgedRevisionNo = Math.max(existing.acknowledgedRevisionNo, revisionNo);
    const latest = { ...existing.latest, acknowledged: existing.latest.revisionNo <= acknowledgedRevisionNo };
    await this.writeAtomic(file, this.encode({ v: 1, latest, acknowledgedRevisionNo } satisfies FilePayload));
  }

  /** The newest stored revision of each question for a session. Corrupt records are skipped. */
  async load(sessionId: string): Promise<LoadedRecord[]> {
    const dir = this.sessionDir(sessionId);
    let names: string[];
    try {
      names = await readdir(dir);
    } catch {
      return [];
    }
    const records: LoadedRecord[] = [];
    for (const name of names) {
      if (!name.endsWith('.rec') || name === EVENTS_FILE) continue;
      const payload = await this.readPayload(path.join(dir, name));
      if (payload && payload.latest.sessionId.toLowerCase() === sessionId.toLowerCase()) {
        records.push({ ...payload.latest, acknowledgedRevisionNo: payload.acknowledgedRevisionNo });
      }
    }
    return records;
  }

  /** Remove everything stored for a session (after a confirmed submission). */
  async clear(sessionId: string): Promise<void> {
    await rm(this.sessionDir(sessionId), { recursive: true, force: true });
  }

  /**
   * Remove the copies of sessions nothing has touched for `maxAgeMs`.
   *
   * A copy normally disappears when the server confirms the submission. It is
   * kept when a session ends another way (the examination was cancelled, the
   * application was never reopened), in case staff authorise a recovery. This
   * bounds how long such a copy stays on the student's computer. Returns the
   * number of sessions removed.
   */
  async purgeOlderThan(maxAgeMs: number, now = Date.now()): Promise<number> {
    let names: string[];
    try {
      names = await readdir(this.root);
    } catch {
      return 0;
    }
    let removed = 0;
    for (const name of names) {
      if (!UUID.test(name)) continue; // only this store's own session folders
      const dir = path.join(this.root, name);
      try {
        let newest = (await stat(dir)).mtimeMs;
        for (const file of await readdir(dir)) {
          newest = Math.max(newest, (await stat(path.join(dir, file))).mtimeMs);
        }
        if (now - newest > maxAgeMs) {
          await rm(dir, { recursive: true, force: true });
          removed += 1;
        }
      } catch {
        // Unreadable entries are left alone; they are tried again next time.
      }
    }
    return removed;
  }

  /** Persist security events that have not reached the server yet. */
  async saveEvents(sessionId: string, events: unknown[]): Promise<void> {
    const file = path.join(this.sessionDir(sessionId), EVENTS_FILE);
    if (events.length === 0) {
      await rm(file, { force: true });
      return;
    }
    await this.writeAtomic(file, this.encode({ v: 1, events }));
  }

  async loadEvents(sessionId: string): Promise<unknown[]> {
    try {
      const payload = this.decode(await readFile(path.join(this.sessionDir(sessionId), EVENTS_FILE))) as { events?: unknown };
      return Array.isArray(payload.events) ? payload.events : [];
    } catch {
      return [];
    }
  }

  /** Check that the store works: write, read back, compare, delete. */
  async health(): Promise<StoreHealth> {
    const probe = path.join(this.root, `.probe-${process.pid}.rec`);
    let writable = false;
    try {
      const token = `probe-${Date.now()}`;
      await this.writeAtomic(probe, this.encode({ v: 1, token }));
      const back = this.decode(await readFile(probe)) as { token?: string };
      writable = back.token === token;
    } catch {
      writable = false;
    } finally {
      await rm(probe, { force: true }).catch(() => undefined);
    }
    let freeBytes: number | null = null;
    try {
      const stats = await statfs(this.root);
      freeBytes = Number(stats.bavail) * Number(stats.bsize);
    } catch {
      freeBytes = null;
    }
    return { writable, encrypted: this.cipher.available(), freeBytes };
  }
}
