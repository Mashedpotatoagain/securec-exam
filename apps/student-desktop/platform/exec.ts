/**
 * Run a fixed system tool with a timeout.
 *
 * Commands and arguments are constants in this code base. Nothing from the
 * renderer, the server or a file ever becomes part of a command line, and no
 * shell is involved.
 */

import { execFile } from 'node:child_process';

export interface ExecResult {
  ok: boolean;
  stdout: string;
  stderr: string;
  code: number | null;
}

export function run(command: string, args: readonly string[], timeoutMs = 8000): Promise<ExecResult> {
  return new Promise((resolve) => {
    try {
      execFile(
        command,
        [...args],
        { timeout: timeoutMs, windowsHide: true, maxBuffer: 4 * 1024 * 1024, encoding: 'utf8' },
        (error, stdout, stderr) => {
          const code = error && typeof (error as NodeJS.ErrnoException & { code?: unknown }).code === 'number'
            ? ((error as unknown as { code: number }).code)
            : error
              ? null
              : 0;
          resolve({ ok: !error, stdout: String(stdout ?? ''), stderr: String(stderr ?? ''), code });
        },
      );
    } catch {
      resolve({ ok: false, stdout: '', stderr: '', code: null });
    }
  });
}

/** Lower-cased executable name without directory or a trailing ".exe" / ".app". */
export function normaliseProcessName(raw: string): string {
  const base = raw.trim().replace(/^.*[\\/]/, '').toLowerCase();
  return base.replace(/\.(exe|app)$/, '');
}
