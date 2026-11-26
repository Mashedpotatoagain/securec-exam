/** Pure formatting helpers. Nothing here touches the DOM or the network. */

export const EMPTY = '—';

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

export interface DateFormatOptions {
  locale?: string;
  timeZone?: string;
}

export function formatDateTime(iso: string | null | undefined, options: DateFormatOptions = {}): string {
  const date = parse(iso);
  if (!date) return EMPTY;
  return new Intl.DateTimeFormat(options.locale, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: options.timeZone,
  }).format(date);
}

export function formatTime(iso: string | null | undefined, options: DateFormatOptions = {}): string {
  const date = parse(iso);
  if (!date) return EMPTY;
  return new Intl.DateTimeFormat(options.locale, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
    timeZone: options.timeZone,
  }).format(date);
}

/** "just now", "42 s ago", "5 min ago", "3 h ago", "2 d ago". */
export function formatRelative(iso: string | null | undefined, nowMs: number = Date.now()): string {
  const date = parse(iso);
  if (!date) return EMPTY;
  const seconds = Math.round((nowMs - date.getTime()) / 1000);
  if (seconds < 0) return 'just now';
  if (seconds < 5) return 'just now';
  if (seconds < 60) return `${seconds} s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

/** Seconds as "45 s", "12 min", "1 h 05 min". */
export function formatDuration(totalSeconds: number | null | undefined): string {
  if (totalSeconds === null || totalSeconds === undefined || !Number.isFinite(totalSeconds)) return EMPTY;
  const seconds = Math.max(0, Math.round(totalSeconds));
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return `${hours} h ${String(minutes % 60).padStart(2, '0')} min`;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return EMPTY;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatPercent(fraction: number | null | undefined): string {
  if (fraction === null || fraction === undefined || !Number.isFinite(fraction)) return EMPTY;
  return `${Math.round(fraction * 100)}%`;
}

/** "EXAM_FOCUS_LOST" or "exam.focus_lost" becomes "Exam focus lost". */
export function humanise(code: string | null | undefined): string {
  if (!code) return EMPTY;
  const words = code.replace(/[_.]+/g, ' ').trim().toLowerCase();
  return words ? words[0]!.toUpperCase() + words.slice(1) : EMPTY;
}

/** ISO instant to the value of an `<input type="datetime-local">`, in local time. */
export function toDateTimeLocal(iso: string | null | undefined): string {
  const date = parse(iso);
  if (!date) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** The value of an `<input type="datetime-local">` to an ISO instant, or null when empty. */
export function fromDateTimeLocal(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** A whole number from a form field, or null when the field is empty or not a number. */
export function parseInteger(value: string): number | null {
  const trimmed = value.trim();
  if (!/^-?\d+$/.test(trimmed)) return null;
  return Number.parseInt(trimmed, 10);
}

export function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : pluralForm}`;
}

/**
 * The non-zero entries of a table of counts from the server, labelled for display:
 * `{ security_events: 12, heartbeats: 0 }` becomes `[['Security events', 12]]`.
 */
export function countEntries(counts: Record<string, unknown> | null | undefined): [string, number][] {
  if (!counts) return [];
  return Object.entries(counts)
    .filter((entry): entry is [string, number] => typeof entry[1] === 'number' && Number.isFinite(entry[1]) && entry[1] > 0)
    .map(([key, value]) => [humanise(key), value]);
}

/** Render any server value as text for a details cell. Never interpreted as markup. */
export function stringifyDetails(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}
