/**
 * Delivery of security events to the server.
 *
 * Events are given an identifier when they are created, persisted locally, and
 * sent until the server acknowledges them. The identifier makes resending
 * harmless: the server applies each event once. Events that the server
 * rejects as invalid are dropped rather than retried forever.
 *
 * The queue carries metadata only (category, confidence, counts, lengths).
 */

import type { EventOutcome, EventsResponse, SecurityEventReport } from '@securec/shared-types';
import { randomId } from '@securec/shared-validation';

export type NewEvent = Omit<SecurityEventReport, 'client_event_id' | 'occurred_at'> & { occurred_at?: string };

export interface EventQueueDeps {
  /** Send a batch. Must reject with `{ isNetwork: true }`-style errors when the server was unreachable. */
  send(events: SecurityEventReport[]): Promise<EventsResponse>;
  persist(events: SecurityEventReport[]): Promise<void>;
  onOutcome(outcome: EventOutcome, response: EventsResponse): void;
  /**
   * Called with every event that has left the queue for good: the server answered the batch
   * (as new events or as duplicates), refused it, or the event was pushed out because the queue
   * was full. Anything that waits on an event must be released here and not in `onOutcome`:
   * the server's answer for a duplicate carries no category, and a refused or evicted event has
   * no outcome at all.
   */
  onSettled?(events: SecurityEventReport[]): void;
  nowIso(): string;
  /** Decide whether a failure is worth retrying (network trouble, rate limit) or permanent. */
  isRetryable(error: unknown): boolean;
}

const BATCH = 25;
const MAX_QUEUE = 500;

export class EventQueue {
  private queue: SecurityEventReport[] = [];
  private flushing: Promise<boolean> | null = null;

  constructor(private readonly deps: EventQueueDeps) {}

  get size(): number {
    return this.queue.length;
  }

  /** Reload events that were waiting when the application last closed. */
  restore(events: unknown[]): void {
    for (const event of events) {
      const candidate = event as SecurityEventReport;
      if (candidate && typeof candidate.client_event_id === 'string' && typeof candidate.category === 'string') {
        if (!this.queue.some((e) => e.client_event_id === candidate.client_event_id)) this.queue.push(candidate);
      }
    }
  }

  enqueue(event: NewEvent): string {
    const report: SecurityEventReport = {
      ...event,
      client_event_id: randomId(24),
      occurred_at: event.occurred_at ?? this.deps.nowIso(),
    };
    this.queue.push(report);
    if (this.queue.length > MAX_QUEUE) {
      const evicted = this.queue.splice(0, this.queue.length - MAX_QUEUE);
      this.deps.onSettled?.(evicted);
    }
    void this.deps.persist([...this.queue]).catch(() => undefined);
    return report.client_event_id;
  }

  /** Send everything waiting. Returns true when the queue is empty afterwards. */
  flush(): Promise<boolean> {
    if (this.flushing) return this.flushing;
    this.flushing = this.run().finally(() => {
      this.flushing = null;
    });
    return this.flushing;
  }

  private async run(): Promise<boolean> {
    while (this.queue.length > 0) {
      const batch = this.queue.slice(0, BATCH);
      let response: EventsResponse;
      try {
        response = await this.deps.send(batch);
      } catch (error) {
        if (this.deps.isRetryable(error)) return false;
        // The server refuses these events as they stand. Retrying cannot help.
        this.remove(batch);
        await this.deps.persist([...this.queue]).catch(() => undefined);
        this.deps.onSettled?.(batch);
        continue;
      }
      this.remove(batch);
      await this.deps.persist([...this.queue]).catch(() => undefined);
      for (const outcome of response.results) this.deps.onOutcome(outcome, response);
      // After the outcomes, so that a suspension or warning they carry is in place first.
      this.deps.onSettled?.(batch);
    }
    return true;
  }

  private remove(batch: SecurityEventReport[]): void {
    const sent = new Set(batch.map((event) => event.client_event_id));
    this.queue = this.queue.filter((event) => !sent.has(event.client_event_id));
  }
}
