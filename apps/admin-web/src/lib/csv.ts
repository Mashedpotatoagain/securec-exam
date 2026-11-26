/**
 * CSV building for files generated in the browser.
 *
 * Values come from rosters that other people typed, so every cell is treated
 * as hostile to a spreadsheet: a cell that a spreadsheet would evaluate as a
 * formula is prefixed with an apostrophe, which spreadsheets show as text.
 */
import type { IssuedCredential } from '../types/api';

export type CsvCell = string | number | boolean | null | undefined;

const FORMULA_TRIGGERS = new Set(['=', '+', '-', '@', '\t', '\r']);

/** Neutralise a cell that would otherwise start a formula. */
export function neutraliseCell(value: string): string {
  return value.length > 0 && FORMULA_TRIGGERS.has(value[0] as string) ? `'${value}` : value;
}

export function escapeCell(value: CsvCell): string {
  if (value === null || value === undefined) return '';
  const text = neutraliseCell(String(value));
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

/** RFC 4180 output: CRLF line endings, quotes doubled, a trailing line break. */
export function buildCsv(headers: readonly string[], rows: readonly (readonly CsvCell[])[]): string {
  const lines = [headers, ...rows].map((row) => row.map(escapeCell).join(','));
  return `${lines.join('\r\n')}\r\n`;
}

export const CREDENTIAL_HEADERS = ['roll_number', 'name', 'email', 'credential'] as const;

export function buildCredentialsCsv(credentials: readonly IssuedCredential[]): string {
  return buildCsv(
    CREDENTIAL_HEADERS,
    credentials.map((row) => [row.roll_number, row.name, row.email, row.credential]),
  );
}

/** A file name that is safe on every platform and says what the file is. */
export function credentialsFileName(examName: string, now: Date = new Date()): string {
  const slug =
    examName
      .normalize('NFKD')
      .replace(/[^A-Za-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 40) || 'examination';
  const stamp = now.toISOString().slice(0, 16).replace(/[-:]/g, '').replace('T', '-');
  return `${slug}-credentials-${stamp}.csv`;
}
