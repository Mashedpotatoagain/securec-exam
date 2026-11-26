/**
 * Linux adapter (Ubuntu, Debian, Fedora; X11 and Wayland).
 *
 * Uses `systemd-detect-virt`, DMI files under /sys, `ps`, and on X11 `xprop`.
 *
 * Wayland deliberately prevents one application from learning which other
 * application has focus. On Wayland the foreground probe reports itself as
 * unsupported, focus losses are classified as "unknown", and the policy engine
 * therefore suspends for human review instead of concluding anything.
 * Students are never asked to switch to X11.
 *
 * STATUS: written from the tools' documented behaviour; NOT executed on Linux
 * (no Linux machine was available during development). Parsing rules are
 * unit-tested with recorded sample output.
 */

import { readFile } from 'node:fs/promises';

import {
  classifyLinuxForeground,
  classifyMachineIdentity,
  classifySystemdDetectVirt,
  parseActiveWindowId,
  parseOsRelease,
  parsePsComm,
  parseXprop,
  SUPPORTED_LINUX_IDS,
} from './detect';
import { run } from './exec';
import type { ForegroundProbe, PlatformAdapter, ProbeResult } from './types';

export function sessionType(env: NodeJS.ProcessEnv = process.env): 'x11' | 'wayland' | 'unknown' {
  const declared = (env.XDG_SESSION_TYPE ?? '').toLowerCase();
  if (declared === 'wayland' || env.WAYLAND_DISPLAY) return 'wayland';
  if (declared === 'x11' || env.DISPLAY) return 'x11';
  return 'unknown';
}

async function readText(path: string): Promise<string> {
  try {
    return (await readFile(path, 'utf8')).trim();
  } catch {
    return '';
  }
}

export function createLinuxAdapter(ownPids: () => number[]): PlatformAdapter {
  return {
    platform: 'linux',

    async describe() {
      const release = parseOsRelease(await readText('/etc/os-release'));
      return `${release.name || 'Linux'} (${sessionType()})`;
    },

    async operatingSystem(): Promise<ProbeResult> {
      const release = parseOsRelease(await readText('/etc/os-release'));
      const label = `${release.name || 'Linux'}, ${sessionType()} session`;
      if (!release.id) return { status: 'UNABLE_TO_VERIFY', detail: 'Could not read /etc/os-release.' };
      if (!SUPPORTED_LINUX_IDS.has(release.id)) {
        return {
          status: 'UNABLE_TO_VERIFY',
          detail: `${label}. This distribution has not been tested; Ubuntu, Debian and Fedora are supported.`,
          data: { id: release.id, session: sessionType() },
        };
      }
      return { status: 'SUPPORTED_ACTIVE', detail: label, data: { id: release.id, session: sessionType() } };
    },

    async virtualMachine(): Promise<ProbeResult> {
      const detect = await run('systemd-detect-virt', []);
      // systemd-detect-virt exits non-zero when it prints "none"; the output is what matters.
      const bySystemd = classifySystemdDetectVirt(detect.stdout);
      if (bySystemd) return bySystemd;
      const [vendor, product] = await Promise.all([
        readText('/sys/class/dmi/id/sys_vendor'),
        readText('/sys/class/dmi/id/product_name'),
      ]);
      return classifyMachineIdentity({ manufacturer: vendor, model: product });
    },

    async remoteSession(): Promise<ProbeResult> {
      const env = process.env;
      if (env.XRDP_SESSION || env.XRDP_SOCKET_PATH) {
        return {
          status: 'CONFIRMED_CONDITION',
          detail: 'This is an xrdp remote session. Sign in at the computer itself.',
          data: { indicator: 'xrdp_session' },
        };
      }
      if (env.SSH_CONNECTION && /^localhost:\d|^127\.0\.0\.1:\d/.test(env.DISPLAY ?? '')) {
        return {
          status: 'POTENTIAL_VIOLATION',
          detail: 'The display is forwarded over SSH. Run the application on the local display.',
          data: { indicator: 'ssh_x_forwarding' },
        };
      }
      return { status: 'UNABLE_TO_VERIFY', detail: 'Linux does not report whether a remote session is active.' };
    },

    async runningProcessNames(): Promise<string[] | null> {
      const result = await run('ps', ['-eo', 'comm=']);
      if (!result.ok) return null;
      const names = parsePsComm(result.stdout);
      return names.length > 0 ? names : null;
    },

    createForegroundProbe(): ForegroundProbe {
      const session = sessionType();
      let available = session === 'x11';
      return {
        get supported() {
          return available;
        },
        unsupportedReason:
          session === 'wayland'
            ? 'Wayland does not let an application see which other application has focus.'
            : 'The xprop tool is needed to identify the focused application on X11.',
        async start() {
          if (!available) return;
          const check = await run('xprop', ['-root', '_NET_ACTIVE_WINDOW'], 1500);
          available = check.ok;
        },
        async sample() {
          if (!available) return { kind: 'unknown' as const, process: '' };
          const root = await run('xprop', ['-root', '_NET_ACTIVE_WINDOW'], 1500);
          const id = root.ok ? parseActiveWindowId(root.stdout) : null;
          if (!id) return { kind: 'unknown' as const, process: '' };
          const info = await run('xprop', ['-id', id, 'WM_CLASS', '_NET_WM_PID'], 1500);
          if (!info.ok) return { kind: 'unknown' as const, process: '' };
          const { wmClass, pid } = parseXprop(info.stdout);
          const isSelf = pid !== null && ownPids().includes(pid);
          return { kind: classifyLinuxForeground(wmClass, isSelf), process: wmClass };
        },
        stop() {
          /* nothing to release */
        },
      };
    },
  };
}
