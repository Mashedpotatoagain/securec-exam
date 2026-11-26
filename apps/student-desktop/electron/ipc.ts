/**
 * IPC handlers.
 *
 * Every call is checked twice before anything happens:
 *  1. the sender must be the top-level frame of the application's own window,
 *     showing the application's own page;
 *  2. the payload must match the schema for its channel exactly (unknown keys
 *     are rejected).
 */

import type { IpcMainInvokeEvent } from 'electron';
import { ipcMain } from 'electron';

import { type IpcChannel, type IpcPayload, parseIpc } from '@securec/shared-validation';

export class IpcDenied extends Error {
  constructor(reason: string) {
    super(`IPC refused: ${reason}`);
    this.name = 'IpcDenied';
  }
}

export interface SenderPolicy {
  /** The web contents id of the one window allowed to call in. */
  allowedWebContentsId: () => number | null;
  /** Whether a frame URL is one of the application's own pages. */
  isAppUrl: (url: string) => boolean;
}

export function assertTrustedSender(event: IpcMainInvokeEvent, policy: SenderPolicy): void {
  const frame = event.senderFrame;
  if (!frame) throw new IpcDenied('no sender frame');
  if (event.sender.id !== policy.allowedWebContentsId()) throw new IpcDenied('unknown window');
  if (frame !== event.sender.mainFrame) throw new IpcDenied('not the top-level frame');
  if (!policy.isAppUrl(frame.url)) throw new IpcDenied('unexpected page');
}

type Handler<C extends IpcChannel | null> = (
  payload: C extends IpcChannel ? IpcPayload<C> : undefined,
) => unknown | Promise<unknown>;

/**
 * Register a handler. `schema` names the validation schema for the payload, or
 * is null for calls that take no arguments (any argument is then refused).
 */
export function handle<C extends IpcChannel | null>(
  channel: string,
  schema: C,
  policy: SenderPolicy,
  handler: Handler<C>,
): void {
  ipcMain.handle(channel, async (event, payload: unknown) => {
    assertTrustedSender(event, policy);
    if (schema === null) {
      if (payload !== undefined && payload !== null) throw new IpcDenied('unexpected arguments');
      return (handler as Handler<null>)(undefined);
    }
    const parsed = parseIpc(schema as IpcChannel, payload);
    return (handler as (value: unknown) => unknown)(parsed);
  });
}
