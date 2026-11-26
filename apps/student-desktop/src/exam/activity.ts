/**
 * Activity measurement for the invigilator's summary.
 *
 * Active editing time is the total length of fixed five-second intervals in
 * which at least one editor interaction happened. Only the fact that an
 * interaction occurred in an interval is kept: no keys, no characters, no
 * timing between keystrokes. Idle time is the time since the last interaction
 * with the examination interface.
 *
 * Neither figure says anything about integrity. Students read, think and plan.
 */

export const BUCKET_MS = 5000;

export class ActivityTracker {
  private lastBucket = -1;
  private unreportedBuckets = 0;
  private lastInteractionAt: number;

  constructor(private readonly now: () => number = () => performance.now()) {
    this.lastInteractionAt = this.now();
  }

  /** An edit or cursor movement in the code editor. */
  noteEditorInteraction(): void {
    const time = this.now();
    this.lastInteractionAt = time;
    const bucket = Math.floor(time / BUCKET_MS);
    if (bucket !== this.lastBucket) {
      this.lastBucket = bucket;
      this.unreportedBuckets += 1;
    }
  }

  /** Any interaction with the examination interface (reading, scrolling, clicking). */
  noteInterfaceInteraction(): void {
    this.lastInteractionAt = this.now();
  }

  /** Active milliseconds since the last call; resets the counter. */
  takeActiveMs(): number {
    const active = this.unreportedBuckets * BUCKET_MS;
    this.unreportedBuckets = 0;
    return active;
  }

  /** Put back active time that could not be delivered, so it is reported next time. */
  restoreActiveMs(ms: number): void {
    this.unreportedBuckets += Math.round(ms / BUCKET_MS);
  }

  idleMs(): number {
    return Math.max(0, Math.round(this.now() - this.lastInteractionAt));
  }
}
