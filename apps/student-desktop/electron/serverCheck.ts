/**
 * Verifying a server address the student typed.
 *
 * The application's request filter (lockdown.ts) cancels every request that is not to the
 * application itself or to the configured examination server, and requests the main process
 * makes pass through that filter as well. An address that is still being verified is not the
 * configured server yet, so its health check would be cancelled by the application's own filter
 * and no address could ever be accepted. The check therefore announces the origin it is
 * verifying; the filter admits exactly that origin's health check, from the main process only,
 * until the check ends.
 */

import { checkServerUrl } from '@securec/shared-validation';

import type { ServerCheckResult } from './channels';
import { SERVER_HEALTH_PATH } from './lockdown';

export interface ServerCheckDeps {
  /** True when the installer fixed the address: nothing may change it. */
  serverLocked: boolean;
  /** Whether plain http to a host other than this computer is permitted (provisioned builds only). */
  allowInsecureHttp: boolean;
  fetch: (url: string, init: RequestInit) => Promise<Response>;
  /** Tell the request filter which origin is being verified, or '' when none is. */
  setPendingOrigin: (origin: string) => void;
  /** Remember an address that answered as a SecureC Exam server. */
  accept: (origin: string) => void;
}

export async function checkServer(url: string, deps: ServerCheckDeps): Promise<ServerCheckResult> {
  const fail = (reason: string): ServerCheckResult => ({ ok: false, origin: '', institution: '', minClientVersion: '', reason });
  if (deps.serverLocked) return fail('The server address is set by your institution and cannot be changed.');
  const check = checkServerUrl(url, deps.allowInsecureHttp);
  if (!check.ok) return fail(check.reason);
  deps.setPendingOrigin(check.origin);
  try {
    const response = await deps.fetch(`${check.origin}${SERVER_HEALTH_PATH}`, { redirect: 'error', signal: AbortSignal.timeout(8000) });
    if (!response.ok) return fail(`The server answered with status ${response.status}.`);
    const body = (await response.json()) as { data?: { service?: string; institution?: string; min_client_version?: string } };
    if (body.data?.service !== 'securec-exam') return fail('That address is not a SecureC Exam server.');
    deps.accept(check.origin);
    return {
      ok: true,
      origin: check.origin,
      institution: body.data.institution ?? '',
      minClientVersion: body.data.min_client_version ?? '',
      reason: '',
    };
  } catch {
    return fail('The server could not be reached. Check the address and your network connection.');
  } finally {
    // Whatever happened, the address is no longer being verified: the exception closes with the check.
    deps.setPendingOrigin('');
  }
}
