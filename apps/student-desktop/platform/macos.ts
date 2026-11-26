/**
 * macOS adapter.
 *
 * Uses `sysctl`, `sw_vers`, `ps` and `lsappinfo`, all part of macOS. None needs
 * a privacy permission.
 *
 * STATUS: written from Apple's documentation and tool behaviour; NOT executed on
 * a Mac (none was available during development). The parsing rules are covered
 * by unit tests with recorded sample output. Validate on Intel and Apple Silicon
 * hardware before relying on it.
 *
 * Not implemented: Automatic Assessment Configuration, which would prevent
 * application switching outright. It needs the
 * `com.apple.developer.automatic-assessment-configuration` entitlement and a
 * native module. See docs/PLATFORM_COMPATIBILITY.md.
 */

import {
  classifyMacForeground,
  classifyMachineIdentity,
  MIN_MACOS_MAJOR,
  parseLsappinfo,
  parsePsComm,
} from './detect';
import { run } from './exec';
import type { ForegroundProbe, PlatformAdapter, ProbeResult } from './types';

const SYSCTL = '/usr/sbin/sysctl';
const SW_VERS = '/usr/bin/sw_vers';
const PS = '/bin/ps';
const LSAPPINFO = '/usr/bin/lsappinfo';

async function productVersion(): Promise<string> {
  const result = await run(SW_VERS, ['-productVersion']);
  return result.ok ? result.stdout.trim() : '';
}

export function createMacAdapter(ownBundleId: string, ownName: string): PlatformAdapter {
  return {
    platform: 'macos',

    async describe() {
      const version = await productVersion();
      return version ? `macOS ${version} (${process.arch})` : `macOS (${process.arch})`;
    },

    async operatingSystem(): Promise<ProbeResult> {
      const version = await productVersion();
      const major = Number(version.split('.')[0]);
      if (!version || !Number.isFinite(major)) {
        return { status: 'UNABLE_TO_VERIFY', detail: 'Could not read the macOS version.' };
      }
      if (major < MIN_MACOS_MAJOR) {
        return {
          status: 'CONFIRMED_CONDITION',
          detail: `macOS ${version} is older than the minimum supported version ${MIN_MACOS_MAJOR}.`,
          data: { version },
        };
      }
      return { status: 'SUPPORTED_ACTIVE', detail: `macOS ${version} (${process.arch})`, data: { version } };
    },

    async virtualMachine(): Promise<ProbeResult> {
      const flag = await run(SYSCTL, ['-n', 'kern.hv_vmm_present']);
      const model = await run(SYSCTL, ['-n', 'hw.model']);
      if (flag.ok && flag.stdout.trim() === '1') {
        return {
          status: 'CONFIRMED_CONDITION',
          detail: 'macOS reports that it is running under a hypervisor (kern.hv_vmm_present).',
          data: { indicator: 'hv_vmm_present' },
        };
      }
      if (model.ok && model.stdout.trim()) {
        const byModel = classifyMachineIdentity({ model: model.stdout.trim() });
        if (byModel.status === 'CONFIRMED_CONDITION') return byModel;
      }
      if (flag.ok && flag.stdout.trim() === '0') {
        return { status: 'SUPPORTED_ACTIVE', detail: 'macOS reports physical hardware.', data: { indicator: null } };
      }
      return { status: 'UNABLE_TO_VERIFY', detail: 'macOS did not report whether it is virtualised.' };
    },

    async remoteSession(): Promise<ProbeResult> {
      // macOS offers no supported query for "is a Screen Sharing session active".
      // The process check reports the screensharingd helper separately.
      return {
        status: 'UNABLE_TO_VERIFY',
        detail: 'macOS does not report whether a remote session is active.',
      };
    },

    async runningProcessNames(): Promise<string[] | null> {
      const result = await run(PS, ['-axo', 'comm=']);
      if (!result.ok) return null;
      const names = parsePsComm(result.stdout);
      return names.length > 0 ? names : null;
    },

    createForegroundProbe(): ForegroundProbe {
      return {
        supported: true,
        unsupportedReason: '',
        async start() {
          /* nothing to prepare */
        },
        async sample() {
          const front = await run(LSAPPINFO, ['front'], 1500);
          const asn = front.stdout.trim();
          if (!front.ok || !asn) return { kind: 'unknown' as const, process: '' };
          const info = await run(LSAPPINFO, ['info', '-only', 'name', '-only', 'bundleid', asn], 1500);
          if (!info.ok) return { kind: 'unknown' as const, process: '' };
          const { name, bundleId } = parseLsappinfo(info.stdout);
          return { kind: classifyMacForeground(bundleId, name, ownBundleId, ownName), process: (bundleId || name).toLowerCase() };
        },
        stop() {
          /* nothing to release */
        },
      };
    },
  };
}
