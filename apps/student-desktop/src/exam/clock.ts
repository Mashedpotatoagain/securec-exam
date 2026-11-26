/**
 * The examination clock, as the client sees it.
 *
 * The server's clock is the one that counts. Each heartbeat brings the server's
 * time; between heartbeats the client advances it with a monotonic timer
 * (`performance.now()`), not the wall clock. Changing the laptop's date or time
 * therefore neither speeds up nor slows down the countdown, and even a client
 * that showed the wrong countdown would gain nothing: the server enforces the
 * deadline itself.
 */

export class ServerClock {
  private serverMs: number | null = null;
  private monotonicAt = 0;
  private lastOffsetMs: number | null = null;

  constructor(
    private readonly monotonic: () => number = () => performance.now(),
    private readonly wall: () => number = () => Date.now(),
  ) {}

  /**
   * Record a server timestamp. `sentAt` and `receivedAt` are monotonic readings
   * taken around the request; the server time is assumed to be from the midpoint.
   */
  sync(serverTimeIso: string, sentAt: number, receivedAt: number): void {
    const parsed = Date.parse(serverTimeIso);
    if (!Number.isFinite(parsed)) return;
    const latency = Math.max(0, receivedAt - sentAt);
    this.serverMs = parsed + latency / 2;
    this.monotonicAt = receivedAt;
    this.lastOffsetMs = this.wall() - this.serverMs;
  }

  get synced(): boolean {
    return this.serverMs !== null;
  }

  /** Current server time in milliseconds since the epoch, or null before the first sync. */
  now(): number | null {
    if (this.serverMs === null) return null;
    return this.serverMs + (this.monotonic() - this.monotonicAt);
  }

  /** Seconds until `deadlineIso`, never negative; null if unknown. */
  remainingSeconds(deadlineIso: string | null): number | null {
    const now = this.now();
    if (now === null || !deadlineIso) return null;
    const deadline = Date.parse(deadlineIso);
    if (!Number.isFinite(deadline)) return null;
    return Math.max(0, Math.floor((deadline - now) / 1000));
  }

  /** How far the laptop's wall clock is from the server's, in milliseconds (positive = laptop ahead). */
  localOffsetMs(): number | null {
    return this.lastOffsetMs;
  }
}
