/**
 * Windows adapter.
 *
 * Uses tools that ship with Windows: `tasklist`, and Windows PowerShell for a
 * CIM query and for the documented Win32 calls GetForegroundWindow,
 * GetWindowThreadProcessId and GetClassName. Nothing is installed and no
 * setting is changed.
 *
 * Verified on Windows 11 (see docs/TESTING_REPORT.md). Windows 10 has not been
 * tested on hardware.
 */

import { type ChildProcessWithoutNullStreams, spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

import {
  classifyMachineIdentity,
  classifyWindowsForeground,
  describeWindows,
  MIN_WINDOWS_BUILD,
  parseTasklistCsv,
  windowsBuild,
} from './detect';
import { run } from './exec';
import type { ForegroundProbe, PlatformAdapter, ProbeResult } from './types';

const SYSTEM_ROOT = process.env.SystemRoot ?? process.env.windir ?? 'C:\\Windows';
const POWERSHELL = path.join(SYSTEM_ROOT, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
const TASKLIST = path.join(SYSTEM_ROOT, 'System32', 'tasklist.exe');
const PS_FLAGS = ['-NoLogo', '-NoProfile', '-NonInteractive'];

// Manufacturer, model and BIOS vendor/version are enough to recognise the common guests.
// The serial number is deliberately not read: it identifies the machine and is not needed.
const IDENTITY_QUERY =
  "$c = Get-CimInstance Win32_ComputerSystem; $b = Get-CimInstance Win32_BIOS; " +
  "[pscustomobject]@{ manufacturer = $c.Manufacturer; model = $c.Model; hypervisor = [bool]$c.HypervisorPresent; " +
  "bios = ($b.Manufacturer + ' ' + $b.Version) } | ConvertTo-Json -Compress";

// A long-lived helper that answers "what is in the foreground?" one line per request.
// It reports the owning process name and the window class. It never reads a window title.
const FOREGROUND_HELPER = [
  "$ErrorActionPreference = 'Stop'",
  "$def = '[DllImport(\"user32.dll\")] public static extern System.IntPtr GetForegroundWindow();" +
    "[DllImport(\"user32.dll\")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint p);" +
    "[DllImport(\"user32.dll\", CharSet = CharSet.Unicode)] public static extern int GetClassName(System.IntPtr h, System.Text.StringBuilder s, int n);'",
  'Add-Type -Namespace SecureCExam -Name Foreground -MemberDefinition $def',
  "[Console]::Out.WriteLine('READY')",
  'while ($true) {',
  '  $line = [Console]::In.ReadLine()',
  "  if ($null -eq $line -or $line -eq 'q') { break }",
  '  $h = [SecureCExam.Foreground]::GetForegroundWindow()',
  '  $p = [uint32]0',
  '  [void][SecureCExam.Foreground]::GetWindowThreadProcessId($h, [ref]$p)',
  '  $sb = New-Object System.Text.StringBuilder 256',
  '  [void][SecureCExam.Foreground]::GetClassName($h, $sb, 256)',
  "  $n = ''",
  '  try { $n = (Get-Process -Id $p -ErrorAction Stop).ProcessName } catch { }',
  "  [Console]::Out.WriteLine(($p.ToString() + '|' + $n + '|' + $sb.ToString()))",
  '}',
].join('\n');

class WindowsForegroundProbe implements ForegroundProbe {
  readonly supported = true;
  readonly unsupportedReason = '';
  private child: ChildProcessWithoutNullStreams | null = null;
  private buffer = '';
  private waiters: ((line: string | null) => void)[] = [];
  private ready = false;

  constructor(private readonly ownPids: () => number[]) {}

  start(): Promise<void> {
    if (this.child) return Promise.resolve();
    return new Promise((resolve) => {
      let settled = false;
      const done = () => {
        if (!settled) {
          settled = true;
          resolve();
        }
      };
      try {
        const child = spawn(POWERSHELL, [...PS_FLAGS, '-Command', FOREGROUND_HELPER], { windowsHide: true });
        this.child = child;
        child.stdout.setEncoding('utf8');
        child.stdout.on('data', (chunk: string) => {
          this.buffer += chunk;
          let index = this.buffer.indexOf('\n');
          while (index >= 0) {
            const line = this.buffer.slice(0, index).trim();
            this.buffer = this.buffer.slice(index + 1);
            if (line === 'READY') {
              this.ready = true;
              done();
            } else {
              this.waiters.shift()?.(line);
            }
            index = this.buffer.indexOf('\n');
          }
        });
        child.stderr.on('data', () => undefined);
        const fail = () => {
          this.child = null;
          this.ready = false;
          for (const waiter of this.waiters.splice(0)) waiter(null);
          done();
        };
        child.on('error', fail);
        child.on('exit', fail);
        // Compiling the helper takes a moment; do not hold up examination entry for it.
        setTimeout(done, 8000);
      } catch {
        this.child = null;
        done();
      }
    });
  }

  async sample(): Promise<{ kind: ReturnType<typeof classifyWindowsForeground>; process: string }> {
    const child = this.child;
    if (!child || !this.ready) return { kind: 'unknown', process: '' };
    const line = await new Promise<string | null>((resolve) => {
      const timer = setTimeout(() => {
        const index = this.waiters.indexOf(waiter);
        if (index >= 0) this.waiters.splice(index, 1);
        resolve(null);
      }, 1500);
      const waiter = (value: string | null) => {
        clearTimeout(timer);
        resolve(value);
      };
      this.waiters.push(waiter);
      try {
        child.stdin.write('s\n');
      } catch {
        waiter(null);
      }
    });
    if (line === null) return { kind: 'unknown', process: '' };
    const [pidText = '0', name = '', windowClass = ''] = line.split('|');
    const pid = Number(pidText);
    const kind = classifyWindowsForeground(name, windowClass, pid > 0 && this.ownPids().includes(pid));
    return { kind, process: name.toLowerCase() };
  }

  stop(): void {
    const child = this.child;
    this.child = null;
    this.ready = false;
    if (!child) return;
    try {
      child.stdin.write('q\n');
      child.stdin.end();
    } catch {
      /* already gone */
    }
    setTimeout(() => {
      try {
        child.kill();
      } catch {
        /* already gone */
      }
    }, 500);
  }
}

export function createWindowsAdapter(ownPids: () => number[]): PlatformAdapter {
  return {
    platform: 'windows',

    async describe() {
      return describeWindows(os.release());
    },

    async operatingSystem(): Promise<ProbeResult> {
      const build = windowsBuild(os.release());
      const label = describeWindows(os.release());
      if (build === null) return { status: 'UNABLE_TO_VERIFY', detail: `Could not read the Windows build (${os.release()}).` };
      if (build < MIN_WINDOWS_BUILD) {
        return {
          status: 'CONFIRMED_CONDITION',
          detail: `${label} is older than the minimum supported build ${MIN_WINDOWS_BUILD} (Windows 10 version 2004).`,
          data: { build },
        };
      }
      return { status: 'SUPPORTED_ACTIVE', detail: label, data: { build } };
    },

    async virtualMachine(): Promise<ProbeResult> {
      const result = await run(POWERSHELL, [...PS_FLAGS, '-Command', IDENTITY_QUERY], 15000);
      if (!result.ok || !result.stdout.trim()) {
        return { status: 'UNABLE_TO_VERIFY', detail: 'The hardware identity query did not complete.' };
      }
      try {
        const parsed = JSON.parse(result.stdout) as { manufacturer?: string; model?: string; bios?: string; hypervisor?: boolean };
        return classifyMachineIdentity({
          manufacturer: parsed.manufacturer,
          model: parsed.model,
          bios: parsed.bios,
          hypervisorPresent: Boolean(parsed.hypervisor),
        });
      } catch {
        return { status: 'UNABLE_TO_VERIFY', detail: 'The hardware identity query returned unreadable data.' };
      }
    },

    async remoteSession(): Promise<ProbeResult> {
      const session = (process.env.SESSIONNAME ?? '').trim();
      if (/^rdp-/i.test(session)) {
        return {
          status: 'CONFIRMED_CONDITION',
          detail: 'This is a Remote Desktop session. Sign in at the computer itself.',
          data: { indicator: 'rdp_session' },
        };
      }
      if (/^console$/i.test(session)) {
        return { status: 'SUPPORTED_ACTIVE', detail: 'This is a local console session, not Remote Desktop.' };
      }
      return { status: 'UNABLE_TO_VERIFY', detail: 'Windows did not report the session type.' };
    },

    async runningProcessNames(): Promise<string[] | null> {
      const result = await run(TASKLIST, ['/FO', 'CSV', '/NH'], 15000);
      if (!result.ok) return null;
      const names = parseTasklistCsv(result.stdout);
      return names.length > 0 ? names : null;
    },

    createForegroundProbe(): ForegroundProbe {
      return new WindowsForegroundProbe(ownPids);
    },
  };
}
