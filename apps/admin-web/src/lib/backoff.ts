/** Exponential backoff with jitter for reconnecting the monitoring socket. */

export interface BackoffOptions {
  baseMs?: number;
  maxMs?: number;
  /** Fraction of the delay that is randomised, 0 to 1. Spreads reconnects after a server restart. */
  jitter?: number;
}

/**
 * Delay before reconnect attempt number `attempt` (1 for the first retry):
 * 1 s, 2 s, 4 s ... capped at 30 s, each shortened by up to `jitter`.
 */
export function backoffDelay(attempt: number, options: BackoffOptions = {}, random: () => number = Math.random): number {
  const { baseMs = 1000, maxMs = 30_000, jitter = 0.3 } = options;
  const exponent = Math.min(Math.max(0, Math.floor(attempt) - 1), 20);
  const ceiling = Math.min(maxMs, baseMs * 2 ** exponent);
  const spread = Math.min(Math.max(jitter, 0), 1);
  return Math.round(ceiling * (1 - spread * random()));
}
