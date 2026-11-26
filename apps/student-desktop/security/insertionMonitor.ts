/**
 * Advisory detection of unusual editing.
 *
 * A single edit that inserts or replaces a large amount of text is noted, so
 * that a reviewer can look at the revision history around it. It proves
 * nothing: dictation, an input method, or a long line typed with auto-repeat
 * can all produce large edits, and the server never suspends or finalises on
 * this signal.
 *
 * Edits the examination itself causes are excluded: undo and redo, loading
 * starter code or restoring saved work, and pastes from the internal clipboard.
 */

export interface EditChange {
  insertedLength: number;
  removedLength: number;
}

export interface EditContext {
  isUndoing: boolean;
  isRedoing: boolean;
  /** The whole document was replaced programmatically (starter code, recovery). */
  isFlush: boolean;
  /** The edit was an internal-clipboard paste performed by the paste guard. */
  isInternalPaste: boolean;
}

export interface UnusualEdit {
  kind: 'large_insertion' | 'bulk_replacement';
  insertedChars: number;
  removedChars: number;
}

/** Decide whether one editor change event is unusual enough to note. */
export function assessEdit(changes: readonly EditChange[], context: EditContext, threshold: number): UnusualEdit | null {
  if (context.isUndoing || context.isRedoing || context.isFlush || context.isInternalPaste) return null;
  let inserted = 0;
  let removed = 0;
  let largestInsert = 0;
  for (const change of changes) {
    inserted += change.insertedLength;
    removed += change.removedLength;
    largestInsert = Math.max(largestInsert, change.insertedLength);
  }
  // Multi-cursor typing inserts one character at many places; judge the largest single piece.
  if (largestInsert >= threshold) {
    return { kind: removed >= threshold ? 'bulk_replacement' : 'large_insertion', insertedChars: inserted, removedChars: removed };
  }
  if (removed >= threshold * 2 && inserted >= threshold / 2) {
    return { kind: 'bulk_replacement', insertedChars: inserted, removedChars: removed };
  }
  return null;
}

/** Limits reports to one per question per interval, so a burst produces one advisory. */
export class InsertionThrottle {
  private readonly last = new Map<string, number>();

  constructor(
    private readonly intervalMs = 30_000,
    private readonly now: () => number = () => Date.now(),
  ) {}

  shouldReport(questionId: string): boolean {
    const time = this.now();
    const previous = this.last.get(questionId);
    if (previous !== undefined && time - previous < this.intervalMs) return false;
    this.last.set(questionId, time);
    return true;
  }
}
