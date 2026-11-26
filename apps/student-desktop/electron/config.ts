/**
 * Client configuration: installation identity and the examination server address.
 *
 * The server address comes from, in order:
 *  1. `securec.config.json` next to the packaged application's resources, when
 *     the institution ships a pre-configured installer. This locks the address.
 *  2. `SECUREC_SERVER_URL` in a development build.
 *  3. The address the student entered, kept in the user's settings.
 */

import { randomBytes } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

import { checkServerUrl } from '@securec/shared-validation';

export interface ProvisionedConfig {
  serverUrl?: string;
  /** Permit plain HTTP to a non-loopback address (isolated campus LAN only). */
  allowInsecureHttp?: boolean;
}

function readJson<T>(file: string): T | null {
  try {
    return JSON.parse(readFileSync(file, 'utf8')) as T;
  } catch {
    return null;
  }
}

function newId(): string {
  return randomBytes(18).toString('base64url').replace(/[^A-Za-z0-9]/g, 'x');
}

export class ClientConfig {
  readonly launchId = newId();
  readonly instanceId: string;
  readonly allowInsecureHttp: boolean;
  readonly serverLocked: boolean;
  private origin = '';

  constructor(
    private readonly userDataDir: string,
    resourcesDir: string,
    private readonly isPackaged: boolean,
    env: NodeJS.ProcessEnv = process.env,
  ) {
    mkdirSync(userDataDir, { recursive: true });
    const identityFile = path.join(userDataDir, 'instance.json');
    const identity = readJson<{ instanceId?: string }>(identityFile);
    if (identity?.instanceId && /^[A-Za-z0-9_-]{16,64}$/.test(identity.instanceId)) {
      this.instanceId = identity.instanceId;
    } else {
      this.instanceId = newId();
      writeFileSync(identityFile, JSON.stringify({ instanceId: this.instanceId }), { mode: 0o600 });
    }

    const provisionedFile = path.join(resourcesDir, 'securec.config.json');
    const provisioned = existsSync(provisionedFile) ? readJson<ProvisionedConfig>(provisionedFile) : null;
    // Outside a packaged build, plain HTTP to another host is allowed so a developer can reach a LAN server.
    this.allowInsecureHttp = Boolean(provisioned?.allowInsecureHttp) || (!isPackaged && env.SECUREC_ALLOW_INSECURE_HTTP === '1');

    const candidates: [string | undefined, boolean][] = [
      [provisioned?.serverUrl, true],
      [isPackaged ? undefined : env.SECUREC_SERVER_URL, false],
      [readJson<{ serverUrl?: string }>(this.settingsFile)?.serverUrl, false],
    ];
    let locked = false;
    for (const [candidate, locks] of candidates) {
      if (!candidate) continue;
      const check = checkServerUrl(candidate, this.allowInsecureHttp);
      if (check.ok) {
        this.origin = check.origin;
        locked = locks;
        break;
      }
    }
    this.serverLocked = locked;
  }

  private get settingsFile(): string {
    return path.join(this.userDataDir, 'settings.json');
  }

  get serverOrigin(): string {
    return this.origin;
  }

  /** Remember a server address the student entered and the main process verified. */
  setServerOrigin(origin: string): void {
    if (this.serverLocked) throw new Error('the server address is fixed by the installer');
    const check = checkServerUrl(origin, this.allowInsecureHttp);
    if (!check.ok) throw new Error(check.reason);
    this.origin = check.origin;
    writeFileSync(this.settingsFile, JSON.stringify({ serverUrl: check.origin }), { mode: 0o600 });
  }
}
