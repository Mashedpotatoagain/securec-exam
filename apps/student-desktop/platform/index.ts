import type { Platform } from '@securec/shared-types';

import { createLinuxAdapter } from './linux';
import { createMacAdapter } from './macos';
import type { PlatformAdapter } from './types';
import { createWindowsAdapter } from './windows';

export interface AdapterContext {
  /** Process identifiers belonging to this application. */
  ownPids: () => number[];
  bundleId: string;
  appName: string;
}

export function currentPlatform(nodePlatform: NodeJS.Platform = process.platform): Platform | null {
  if (nodePlatform === 'win32') return 'windows';
  if (nodePlatform === 'darwin') return 'macos';
  if (nodePlatform === 'linux') return 'linux';
  return null;
}

export function createAdapter(context: AdapterContext, nodePlatform: NodeJS.Platform = process.platform): PlatformAdapter | null {
  switch (currentPlatform(nodePlatform)) {
    case 'windows':
      return createWindowsAdapter(context.ownPids);
    case 'macos':
      return createMacAdapter(context.bundleId, context.appName);
    case 'linux':
      return createLinuxAdapter(context.ownPids);
    default:
      return null;
  }
}

export type { ForegroundKind, ForegroundProbe, ForegroundSample, PlatformAdapter, ProbeResult, RunningMatch } from './types';
