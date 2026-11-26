/**
 * Paste and drop protection at the input layer.
 *
 * Listeners are registered on the document in the capture phase, so they run
 * before the editor sees anything. Paste, drop and the related `beforeinput`
 * types are cancelled there. Disabling buttons or menu items is not relied on.
 *
 * Internal copy and paste use an in-memory clipboard:
 *
 *   copy/cut  -> the selected text is kept in memory; the system clipboard
 *                receives only a random marker in a private format and an
 *                empty text, so examination code does not leave the application;
 *   paste     -> if the clipboard still carries that same marker, the in-memory
 *                text is inserted. Otherwise the paste is blocked and reported.
 *
 * The system clipboard is never trusted and its text is never inserted. The
 * only thing read from a blocked paste is the length of its text, which is
 * recorded as a number and discarded. Nothing is read from the clipboard at
 * any other time.
 */

import { randomId } from '@securec/shared-validation';

export const MARKER_TYPE = 'application/x-securec-exam-clipboard';

/** An input surface protected by the guard: the code editor or a plain text area. */
export interface GuardedField {
  /** The element containing the field's input target. */
  readonly element: HTMLElement;
  /** Text a copy should take (the selection, or the editor's notion of it). */
  getCopyText(): string;
  deleteSelection(): void;
  insertText(text: string): void;
  isReadOnly(): boolean;
}

export type PasteMechanism =
  | 'ctrl+v'
  | 'cmd+v'
  | 'shift+insert'
  | 'middle-click'
  | 'drag-and-drop'
  | 'paste-event'
  | 'beforeinput';

export interface BlockedPaste {
  mechanism: PasteMechanism;
  /** Length of the text the paste carried, when the event exposed it. Never the text. */
  length: number | null;
  /** How many attempts were merged into this report (held-down keys repeat quickly). */
  repeatCount: number;
  /** Which field was targeted: 'editor', 'input', or 'other'. */
  target: string;
}

export interface PasteGuardOptions {
  allowInternalClipboard: () => boolean;
  /** Called for every blocked paste or drop, after merging rapid repeats. */
  onBlocked: (info: BlockedPaste) => void;
  /** Called when text copied inside the examination is pasted inside it. */
  onInternalPaste?: (length: number) => void;
  /** Label for a field, used in reports. */
  describe?: (field: GuardedField | null) => string;
  /** Merge window for rapid repeats, in milliseconds. */
  coalesceMs?: number;
  now?: () => number;
}

interface MinimalClipboardEvent extends Event {
  clipboardData: DataTransfer | null;
}

const PASTE_INPUT_TYPES = new Set([
  'insertFromPaste',
  'insertFromPasteAsQuotation',
  'insertFromDrop',
  'insertFromYank',
]);

export interface PasteGuard {
  dispose(): void;
  /** True when text copied inside the examination is currently held. */
  hasInternalText(): boolean;
  /** Forget the in-memory clipboard (called when the examination ends). */
  clear(): void;
}

export function installPasteGuard(
  doc: Document,
  fields: () => readonly GuardedField[],
  options: PasteGuardOptions,
): PasteGuard {
  const now = options.now ?? (() => Date.now());
  const coalesceMs = options.coalesceMs ?? 400;
  let internalText: string | null = null;
  let marker = '';
  let trigger: { mechanism: PasteMechanism; at: number } | null = null;
  let lastHandledPasteAt = -Infinity;
  let pendingReport: { info: BlockedPaste; timer: ReturnType<typeof setTimeout> } | null = null;

  const fieldFor = (target: EventTarget | null): GuardedField | null => {
    if (!(target instanceof Node)) return null;
    return fields().find((field) => field.element.contains(target)) ?? null;
  };

  const flushReport = () => {
    if (!pendingReport) return;
    clearTimeout(pendingReport.timer);
    const { info } = pendingReport;
    pendingReport = null;
    options.onBlocked(info);
  };

  const report = (mechanism: PasteMechanism, length: number | null, field: GuardedField | null) => {
    const target = options.describe?.(field) ?? (field ? 'editor' : 'other');
    if (pendingReport && pendingReport.info.mechanism === mechanism && pendingReport.info.target === target) {
      pendingReport.info.repeatCount += 1;
      if (length !== null) pendingReport.info.length = Math.max(pendingReport.info.length ?? 0, length);
      return;
    }
    flushReport();
    const info: BlockedPaste = { mechanism, length, repeatCount: 1, target };
    pendingReport = { info, timer: setTimeout(flushReport, coalesceMs) };
  };

  const recentTrigger = (): PasteMechanism => {
    if (trigger && now() - trigger.at < 500) return trigger.mechanism;
    return 'paste-event';
  };

  const stop = (event: Event) => {
    event.preventDefault();
    event.stopImmediatePropagation();
  };

  const onCopyOrCut = (event: Event) => {
    const clipboardEvent = event as MinimalClipboardEvent;
    const field = fieldFor(event.target);
    // Outside a guarded field (for example the question text) nothing may be copied out.
    stop(event);
    if (!field || !options.allowInternalClipboard()) return;
    const text = field.getCopyText();
    if (!text) return;
    internalText = text;
    marker = randomId(32);
    try {
      clipboardEvent.clipboardData?.setData(MARKER_TYPE, marker);
      // Other applications receive an empty text, not the student's code.
      clipboardEvent.clipboardData?.setData('text/plain', '');
    } catch {
      // Without the marker on the clipboard a later paste cannot be recognised as internal.
      internalText = null;
    }
    if (event.type === 'cut' && !field.isReadOnly()) field.deleteSelection();
  };

  const onPaste = (event: Event) => {
    const clipboardEvent = event as MinimalClipboardEvent;
    const field = fieldFor(event.target);
    stop(event);
    lastHandledPasteAt = now();
    const data = clipboardEvent.clipboardData;
    let presented = '';
    let length: number | null = null;
    try {
      presented = data?.getData(MARKER_TYPE) ?? '';
      if (presented !== marker || !marker) {
        // Length only; the text itself is not kept.
        length = data ? data.getData('text/plain').length : null;
      }
    } catch {
      presented = '';
    }
    const internal = internalText !== null && marker !== '' && presented === marker && options.allowInternalClipboard();
    if (internal && field && !field.isReadOnly()) {
      field.insertText(internalText as string);
      options.onInternalPaste?.((internalText as string).length);
      return;
    }
    if (internal) return; // internal text aimed at something that is not an input: nothing to do
    report(recentTrigger(), length, field);
  };

  const onBeforeInput = (event: Event) => {
    const inputType = (event as InputEvent).inputType;
    if (!PASTE_INPUT_TYPES.has(inputType)) return;
    const field = fieldFor(event.target);
    stop(event);
    // The paste handler normally fires first and has already dealt with it.
    if (now() - lastHandledPasteAt > 100) {
      report(inputType === 'insertFromDrop' ? 'drag-and-drop' : 'beforeinput', null, field);
    }
  };

  const onDrop = (event: Event) => {
    const field = fieldFor(event.target);
    stop(event);
    report('drag-and-drop', null, field);
  };

  const onDragOver = (event: Event) => {
    event.preventDefault();
    const transfer = (event as DragEvent).dataTransfer;
    if (transfer) transfer.dropEffect = 'none';
  };

  const onKeyDown = (event: Event) => {
    const key = event as KeyboardEvent;
    const lower = key.key.toLowerCase();
    const isPasteChord = (key.ctrlKey || key.metaKey) && !key.altKey && lower === 'v';
    const isShiftInsert = key.shiftKey && !key.ctrlKey && !key.metaKey && key.key === 'Insert';
    if (!isPasteChord && !isShiftInsert) return;
    trigger = { mechanism: isShiftInsert ? 'shift+insert' : key.metaKey ? 'cmd+v' : 'ctrl+v', at: now() };
    if (fieldFor(event.target)) {
      // Keep the editor's own key handling out of it; the browser still raises `paste`,
      // which is where the decision is made.
      event.stopImmediatePropagation();
    }
  };

  const onMouse = (event: Event) => {
    const mouse = event as MouseEvent;
    if (mouse.button !== 1) return;
    // Middle click pastes the primary selection on Linux and starts auto-scroll elsewhere.
    trigger = { mechanism: 'middle-click', at: now() };
    event.preventDefault();
  };

  const onContextMenu = (event: Event) => {
    event.preventDefault();
  };

  const listeners: [string, (event: Event) => void][] = [
    ['copy', onCopyOrCut],
    ['cut', onCopyOrCut],
    ['paste', onPaste],
    ['beforeinput', onBeforeInput],
    ['drop', onDrop],
    ['dragover', onDragOver],
    ['dragenter', onDragOver],
    ['keydown', onKeyDown],
    ['mousedown', onMouse],
    ['auxclick', onMouse],
    ['contextmenu', onContextMenu],
  ];
  for (const [type, handler] of listeners) doc.addEventListener(type, handler, { capture: true });

  return {
    dispose() {
      for (const [type, handler] of listeners) doc.removeEventListener(type, handler, { capture: true });
      flushReport();
      internalText = null;
      marker = '';
    },
    hasInternalText: () => internalText !== null,
    clear() {
      internalText = null;
      marker = '';
    },
  };
}

/** Wrap a plain `<textarea>` or `<input>` as a guarded field. */
export function textAreaField(element: HTMLTextAreaElement | HTMLInputElement): GuardedField {
  return {
    element,
    getCopyText() {
      const start = element.selectionStart ?? 0;
      const end = element.selectionEnd ?? 0;
      return element.value.slice(Math.min(start, end), Math.max(start, end));
    },
    deleteSelection() {
      const start = element.selectionStart ?? 0;
      const end = element.selectionEnd ?? 0;
      if (start === end) return;
      element.setRangeText('', start, end, 'start');
      element.dispatchEvent(new Event('input', { bubbles: true }));
    },
    insertText(text: string) {
      const start = element.selectionStart ?? element.value.length;
      const end = element.selectionEnd ?? element.value.length;
      element.setRangeText(text, start, end, 'end');
      element.dispatchEvent(new Event('input', { bubbles: true }));
    },
    isReadOnly: () => element.readOnly || element.disabled,
  };
}
