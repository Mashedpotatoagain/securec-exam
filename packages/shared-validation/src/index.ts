/**
 * Runtime validation and pure helpers shared by the clients.
 *
 * Everything here is free of DOM, Node and Electron dependencies so it can run
 * in the Electron main process, the sandboxed renderer and unit tests alike.
 */

import { z } from 'zod';

// ----- server address --------------------------------------------------------

const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);

export interface ServerUrlCheck {
  ok: boolean;
  origin: string;
  reason: string;
}

/**
 * Validate and normalise an examination server address.
 *
 * HTTPS is required. Plain HTTP is accepted only for a loopback address, or
 * when `allowInsecure` is set (development builds and isolated campus LANs
 * that an institution has explicitly configured).
 */
export function checkServerUrl(input: string, allowInsecure = false): ServerUrlCheck {
  let url: URL;
  try {
    url = new URL(input.trim());
  } catch {
    return { ok: false, origin: '', reason: 'This is not a valid address.' };
  }
  if (url.username || url.password) {
    return { ok: false, origin: '', reason: 'The address must not contain a user name or password.' };
  }
  if (url.protocol === 'https:') {
    return { ok: true, origin: url.origin, reason: '' };
  }
  if (url.protocol === 'http:') {
    if (LOOPBACK_HOSTS.has(url.hostname) || allowInsecure) {
      return { ok: true, origin: url.origin, reason: '' };
    }
    return { ok: false, origin: '', reason: 'The examination server must use https.' };
  }
  return { ok: false, origin: '', reason: 'The address must start with https://' };
}

/** True when `target` is an http(s) or ws(s) URL on exactly the allowed origin. */
export function isSameOrigin(target: string, allowedOrigin: string): boolean {
  try {
    const url = new URL(target);
    const allowed = new URL(allowedOrigin);
    const scheme = url.protocol === 'wss:' ? 'https:' : url.protocol === 'ws:' ? 'http:' : url.protocol;
    return scheme === allowed.protocol && url.host === allowed.host;
  } catch {
    return false;
  }
}

// ----- versions --------------------------------------------------------------

export function parseVersion(value: string): number[] {
  const parts: number[] = [];
  for (const piece of value.trim().split(/[.+-]/)) {
    if (!/^\d+$/.test(piece)) break;
    parts.push(Number(piece));
  }
  return parts.length ? parts : [0];
}

/** Negative when a < b, zero when equal, positive when a > b. */
export function compareVersions(a: string, b: string): number {
  const left = parseVersion(a);
  const right = parseVersion(b);
  for (let i = 0; i < Math.max(left.length, right.length); i += 1) {
    const diff = (left[i] ?? 0) - (right[i] ?? 0);
    if (diff !== 0) return diff;
  }
  return 0;
}

// ----- time ------------------------------------------------------------------

/** Format a number of seconds as H:MM:SS (or MM:SS under an hour). */
export function formatCountdown(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/**
 * Exponential backoff with jitter for reconnection.
 * attempt 0 -> ~1 s, 1 -> ~2 s, ... capped at `maxMs`.
 */
export function backoffDelay(attempt: number, baseMs = 1000, maxMs = 30000, random: () => number = Math.random): number {
  const exponential = Math.min(maxMs, baseMs * 2 ** Math.min(attempt, 16));
  return Math.round(exponential / 2 + (exponential / 2) * random());
}

// ----- identifiers -----------------------------------------------------------

const ID_ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789';

/** Random identifier safe for the API's `^[A-Za-z0-9_-]+$` fields. */
export function randomId(length = 24, random: (max: number) => number = defaultRandom): string {
  let out = '';
  for (let i = 0; i < length; i += 1) out += ID_ALPHABET[random(ID_ALPHABET.length)];
  return out;
}

function defaultRandom(max: number): number {
  const cryptoObject = (globalThis as { crypto?: Crypto }).crypto;
  if (cryptoObject?.getRandomValues) {
    const buffer = new Uint32Array(1);
    // Rejection sampling keeps the distribution uniform.
    const limit = Math.floor(0xffffffff / max) * max;
    for (;;) {
      cryptoObject.getRandomValues(buffer);
      const value = buffer[0] ?? 0;
      if (value < limit) return value % max;
    }
  }
  return Math.floor(Math.random() * max);
}

/** SHA-256 of a string as lower-case hex, using Web Crypto. */
export async function sha256Hex(text: string): Promise<string> {
  const data = new TextEncoder().encode(text);
  const digest = await globalThis.crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export function utf8Length(text: string): number {
  return new TextEncoder().encode(text).length;
}

// ----- IPC payload schemas (desktop renderer -> main process) ------------------

const shortId = z.string().regex(/^[A-Za-z0-9_-]{1,80}$/);
const uuid = z.string().regex(/^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/);

export const ipcSchemas = {
  setServerUrl: z.object({ url: z.string().min(8).max(300) }).strict(),
  enterExamMode: z
    .object({
      sessionId: uuid,
      contentProtection: z.boolean(),
      focusConfirmMs: z.number().int().min(250).max(10000),
      recordForegroundProcess: z.boolean(),
      prohibitedCategories: z.array(z.string().max(40)).max(20),
      maxDisplays: z.number().int().min(1).max(6),
    })
    .strict(),
  runPreflight: z
    .object({
      prohibitedCategories: z.array(z.string().max(40)).max(20),
      maxDisplays: z.number().int().min(1).max(6),
    })
    .strict(),
  recoverySave: z
    .object({
      sessionId: uuid,
      questionId: uuid,
      revisionNo: z.number().int().min(1).max(1_000_000),
      source: z.string().max(300_000),
      sha256: z.string().regex(/^[0-9a-f]{64}$/),
      createdAt: z.string().max(40),
      acknowledged: z.boolean(),
    })
    .strict(),
  recoveryLoad: z.object({ sessionId: uuid }).strict(),
  recoveryMarkAcknowledged: z
    .object({ sessionId: uuid, questionId: uuid, revisionNo: z.number().int().min(1).max(1_000_000) })
    .strict(),
  recoveryClear: z.object({ sessionId: uuid }).strict(),
  eventQueueSave: z
    .object({
      sessionId: uuid,
      events: z
        .array(z.object({ client_event_id: shortId }).passthrough())
        .max(500),
    })
    .strict(),
  eventQueueLoad: z.object({ sessionId: uuid }).strict(),
  startOidc: z.object({}).strict(),
  setFontZoom: z.object({ factor: z.number().min(0.75).max(2.5) }).strict(),
} as const;

export type IpcChannel = keyof typeof ipcSchemas;
export type IpcPayload<C extends IpcChannel> = z.infer<(typeof ipcSchemas)[C]>;

export class IpcValidationError extends Error {
  constructor(
    public readonly channel: string,
    message: string,
  ) {
    super(`Invalid arguments for ${channel}: ${message}`);
    this.name = 'IpcValidationError';
  }
}

/** Parse an IPC payload or throw. Unknown keys are rejected. */
export function parseIpc<C extends IpcChannel>(channel: C, payload: unknown): IpcPayload<C> {
  const result = ipcSchemas[channel].safeParse(payload);
  if (!result.success) {
    const first = result.error.issues[0];
    throw new IpcValidationError(channel, first ? `${first.path.join('.') || '(root)'}: ${first.message}` : 'invalid');
  }
  return result.data as IpcPayload<C>;
}
