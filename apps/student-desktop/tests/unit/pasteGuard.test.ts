// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { assessEdit, InsertionThrottle } from '../../security/insertionMonitor';
import {
  type BlockedPaste,
  type GuardedField,
  installPasteGuard,
  MARKER_TYPE,
  type PasteGuard,
  textAreaField,
} from '../../security/pasteGuard';

/** A stand-in for the clipboard carried by copy and paste events. */
class FakeTransfer {
  store = new Map<string, string>();
  dropEffect = 'copy';
  get types(): string[] {
    return [...this.store.keys()];
  }
  getData(type: string): string {
    return this.store.get(type) ?? '';
  }
  setData(type: string, value: string): void {
    this.store.set(type, value);
  }
}

function clipboardEvent(type: 'copy' | 'cut' | 'paste', transfer: FakeTransfer): Event {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'clipboardData', { value: transfer });
  return event;
}

/** A minimal editor: a focusable element with text and a selection. */
function fakeEditor(initial = '') {
  const element = document.createElement('div');
  element.tabIndex = 0;
  document.body.appendChild(element);
  const state = { text: initial, selection: '', readOnly: false, inserted: [] as string[] };
  const field: GuardedField = {
    element,
    getCopyText: () => state.selection,
    deleteSelection: () => {
      state.text = state.text.replace(state.selection, '');
      state.selection = '';
    },
    insertText: (text) => {
      state.text += text;
      state.inserted.push(text);
    },
    isReadOnly: () => state.readOnly,
  };
  return { element, field, state };
}

describe('paste guard', () => {
  let editor: ReturnType<typeof fakeEditor>;
  let blocked: BlockedPaste[];
  let internalPastes: number[];
  let allowInternal: boolean;
  let guard: PasteGuard;
  /** The simulated system clipboard: survives between events like the real one. */
  let system: FakeTransfer;

  beforeEach(() => {
    vi.useFakeTimers();
    document.body.innerHTML = '';
    editor = fakeEditor('int main(void) { return 0; }');
    blocked = [];
    internalPastes = [];
    allowInternal = true;
    system = new FakeTransfer();
    guard = installPasteGuard(document, () => [editor.field], {
      allowInternalClipboard: () => allowInternal,
      onBlocked: (info) => blocked.push(info),
      onInternalPaste: (length) => internalPastes.push(length),
      coalesceMs: 400,
    });
  });

  afterEach(() => {
    guard.dispose();
    vi.useRealTimers();
  });

  const flush = () => vi.advanceTimersByTime(500);
  const key = (init: KeyboardEventInit) => editor.element.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }));
  const paste = (transfer: FakeTransfer = system) => {
    const event = clipboardEvent('paste', transfer);
    editor.element.dispatchEvent(event);
    return event;
  };

  it('blocks a paste of external text and reports its length, not its content', () => {
    system.setData('text/plain', 'int stolen_from_the_web(void) { return 42; }');
    const event = paste();
    flush();
    expect(event.defaultPrevented).toBe(true);
    expect(editor.state.inserted).toEqual([]);
    expect(blocked).toEqual([{ mechanism: 'paste-event', length: 44, repeatCount: 1, target: 'editor' }]);
    expect(JSON.stringify(blocked)).not.toContain('stolen');
  });

  it.each([
    [{ key: 'v', ctrlKey: true }, 'ctrl+v'],
    [{ key: 'V', ctrlKey: true, shiftKey: true }, 'ctrl+v'],
    [{ key: 'v', metaKey: true }, 'cmd+v'],
    [{ key: 'Insert', shiftKey: true }, 'shift+insert'],
  ] as const)('names the mechanism for %o', (init, mechanism) => {
    system.setData('text/plain', 'external');
    key(init);
    paste();
    flush();
    expect(blocked).toHaveLength(1);
    expect(blocked[0]?.mechanism).toBe(mechanism);
    expect(editor.state.inserted).toEqual([]);
  });

  it('stops the paste event before any handler the editor registered can see it', () => {
    const editorHandler = vi.fn();
    editor.element.addEventListener('paste', editorHandler);
    document.addEventListener('paste', editorHandler); // bubble phase, as an editor would use
    system.setData('text/plain', 'external');
    paste();
    expect(editorHandler).not.toHaveBeenCalled();
    document.removeEventListener('paste', editorHandler);
  });

  it('keeps the paste keystroke away from the editor key handling but lets the browser raise paste', () => {
    const editorKeydown = vi.fn();
    editor.element.addEventListener('keydown', editorKeydown);
    const event = new KeyboardEvent('keydown', { key: 'v', ctrlKey: true, bubbles: true, cancelable: true });
    editor.element.dispatchEvent(event);
    expect(editorKeydown).not.toHaveBeenCalled();
    expect(event.defaultPrevented).toBe(false);
    // Ordinary typing is untouched.
    editor.element.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true }));
    expect(editorKeydown).toHaveBeenCalledTimes(1);
  });

  it('blocks drag and drop of files or text, on the editor and anywhere else', () => {
    const onEditor = new Event('drop', { bubbles: true, cancelable: true });
    editor.element.dispatchEvent(onEditor);
    const elsewhere = new Event('drop', { bubbles: true, cancelable: true });
    document.body.dispatchEvent(elsewhere);
    flush();
    expect(onEditor.defaultPrevented && elsewhere.defaultPrevented).toBe(true);
    expect(blocked.map((b) => [b.mechanism, b.target])).toEqual([['drag-and-drop', 'editor'], ['drag-and-drop', 'other']]);
    const over = new Event('dragover', { bubbles: true, cancelable: true });
    Object.defineProperty(over, 'dataTransfer', { value: new FakeTransfer() });
    editor.element.dispatchEvent(over);
    expect(over.defaultPrevented).toBe(true);
    expect((over as unknown as { dataTransfer: FakeTransfer }).dataTransfer.dropEffect).toBe('none');
  });

  it('blocks middle-click paste (Linux primary selection)', () => {
    const down = new MouseEvent('mousedown', { button: 1, bubbles: true, cancelable: true });
    editor.element.dispatchEvent(down);
    expect(down.defaultPrevented).toBe(true);
    system.setData('text/plain', 'primary selection text');
    paste();
    flush();
    expect(blocked[0]).toMatchObject({ mechanism: 'middle-click', length: 22 });
    // A normal left click is not interfered with.
    const left = new MouseEvent('mousedown', { button: 0, bubbles: true, cancelable: true });
    editor.element.dispatchEvent(left);
    expect(left.defaultPrevented).toBe(false);
  });

  it.each(['insertFromPaste', 'insertFromDrop', 'insertFromYank', 'insertFromPasteAsQuotation'])(
    'cancels beforeinput of type %s as a backstop',
    (inputType) => {
      const event = new InputEvent('beforeinput', { inputType, bubbles: true, cancelable: true });
      editor.element.dispatchEvent(event);
      flush();
      expect(event.defaultPrevented).toBe(true);
      expect(blocked).toHaveLength(1);
    },
  );

  it('does not interfere with typing', () => {
    const typing = new InputEvent('beforeinput', { inputType: 'insertText', data: 'x', bubbles: true, cancelable: true });
    editor.element.dispatchEvent(typing);
    const composing = new InputEvent('beforeinput', { inputType: 'insertCompositionText', data: '日本', bubbles: true, cancelable: true });
    editor.element.dispatchEvent(composing);
    flush();
    expect(typing.defaultPrevented).toBe(false);
    expect(composing.defaultPrevented).toBe(false);
    expect(blocked).toEqual([]);
  });

  it('suppresses the context menu', () => {
    const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true });
    editor.element.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
  });

  it('allows copy and paste of text that originated in the editor', () => {
    editor.state.selection = 'return 0;';
    editor.element.dispatchEvent(clipboardEvent('copy', system));
    expect(guard.hasInternalText()).toBe(true);
    // Other applications get an empty text, not the code.
    expect(system.getData('text/plain')).toBe('');
    expect(system.getData(MARKER_TYPE)).toMatch(/^[a-z0-9]{32}$/);

    paste();
    flush();
    expect(editor.state.inserted).toEqual(['return 0;']);
    expect(internalPastes).toEqual([9]);
    expect(blocked).toEqual([]);
  });

  it('cut removes the selection and keeps it for an internal paste', () => {
    editor.state.selection = 'return 0;';
    editor.element.dispatchEvent(clipboardEvent('cut', system));
    expect(editor.state.text).toBe('int main(void) {  }');
    paste();
    expect(editor.state.inserted).toEqual(['return 0;']);
  });

  it('treats the clipboard as external again once another application has copied something', () => {
    editor.state.selection = 'return 0;';
    editor.element.dispatchEvent(clipboardEvent('copy', system));
    // The student switches away and copies from a browser: the system clipboard is replaced.
    system = new FakeTransfer();
    system.setData('text/plain', 'answer copied from a website');
    paste();
    flush();
    expect(editor.state.inserted).toEqual([]);
    expect(blocked).toEqual([{ mechanism: 'paste-event', length: 28, repeatCount: 1, target: 'editor' }]);
  });

  it('is not fooled by another application forging the marker format', () => {
    editor.state.selection = 'x';
    editor.element.dispatchEvent(clipboardEvent('copy', system));
    const forged = new FakeTransfer();
    forged.setData(MARKER_TYPE, 'guessed-marker-value');
    forged.setData('text/plain', 'payload');
    paste(forged);
    flush();
    expect(editor.state.inserted).toEqual([]);
    expect(blocked).toHaveLength(1);
  });

  it('never inserts the text the system clipboard carries, even alongside a valid marker', () => {
    editor.state.selection = 'safe';
    editor.element.dispatchEvent(clipboardEvent('copy', system));
    system.setData('text/plain', 'TAMPERED');
    paste();
    expect(editor.state.inserted).toEqual(['safe']);
  });

  it('with the internal clipboard disabled by policy, copy keeps nothing and every paste is blocked', () => {
    allowInternal = false;
    editor.state.selection = 'return 0;';
    const copy = clipboardEvent('copy', system);
    editor.element.dispatchEvent(copy);
    expect(copy.defaultPrevented).toBe(true);
    expect(guard.hasInternalText()).toBe(false);
    expect(system.types).toEqual([]);
    paste();
    flush();
    expect(editor.state.inserted).toEqual([]);
    expect(blocked).toHaveLength(1);
  });

  it('does not let question text be copied out of the application', () => {
    const question = document.createElement('p');
    question.textContent = 'Question 1: read n integers...';
    document.body.appendChild(question);
    const copy = clipboardEvent('copy', system);
    question.dispatchEvent(copy);
    expect(copy.defaultPrevented).toBe(true);
    expect(system.types).toEqual([]);
    expect(guard.hasInternalText()).toBe(false);
  });

  it('does not paste into a read-only editor', () => {
    editor.state.selection = 'abc';
    editor.element.dispatchEvent(clipboardEvent('copy', system));
    editor.state.readOnly = true;
    paste();
    expect(editor.state.inserted).toEqual([]);
  });

  it('merges a burst of repeated attempts into one report', () => {
    system.setData('text/plain', 'external');
    for (let i = 0; i < 12; i += 1) paste();
    flush();
    expect(blocked).toEqual([{ mechanism: 'paste-event', length: 8, repeatCount: 12, target: 'editor' }]);
    paste();
    flush();
    expect(blocked).toHaveLength(2);
  });

  it('stops guarding and forgets the internal clipboard when disposed', () => {
    editor.state.selection = 'abc';
    editor.element.dispatchEvent(clipboardEvent('copy', system));
    guard.dispose();
    expect(guard.hasInternalText()).toBe(false);
    const event = paste();
    expect(event.defaultPrevented).toBe(false);
  });

  it('guards a plain text area (the standard-input box) the same way', () => {
    const area = document.createElement('textarea');
    document.body.appendChild(area);
    area.value = '5\n1 2 3 4 5\n';
    const field = textAreaField(area);
    guard.dispose();
    guard = installPasteGuard(document, () => [editor.field, field], {
      allowInternalClipboard: () => true,
      onBlocked: (info) => blocked.push(info),
      describe: (f) => (f === field ? 'input' : f ? 'editor' : 'other'),
    });
    system.setData('text/plain', 'external input data');
    area.dispatchEvent(clipboardEvent('paste', system));
    flush();
    expect(area.value).toBe('5\n1 2 3 4 5\n');
    expect(blocked[0]).toMatchObject({ target: 'input', length: 19 });

    // Internal: copy "1 2 3" from the text area into the editor.
    area.setSelectionRange(2, 7);
    area.dispatchEvent(clipboardEvent('copy', system));
    paste();
    expect(editor.state.inserted).toEqual(['1 2 3']);
    // And from the editor into the text area, at the caret.
    area.setSelectionRange(0, 1);
    area.dispatchEvent(clipboardEvent('paste', system));
    expect(area.value).toBe('1 2 3\n1 2 3 4 5\n');
  });
});

describe('unusual insertion detection', () => {
  const normal = { isUndoing: false, isRedoing: false, isFlush: false, isInternalPaste: false };

  it('notes one large insertion and one bulk replacement', () => {
    expect(assessEdit([{ insertedLength: 600, removedLength: 0 }], normal, 400)).toEqual({
      kind: 'large_insertion', insertedChars: 600, removedChars: 0,
    });
    expect(assessEdit([{ insertedLength: 500, removedLength: 450 }], normal, 400)?.kind).toBe('bulk_replacement');
    expect(assessEdit([{ insertedLength: 250, removedLength: 900 }], normal, 400)?.kind).toBe('bulk_replacement');
  });

  it('ignores ordinary typing, including multi-cursor edits and deletions', () => {
    expect(assessEdit([{ insertedLength: 1, removedLength: 0 }], normal, 400)).toBeNull();
    expect(assessEdit(Array.from({ length: 500 }, () => ({ insertedLength: 1, removedLength: 0 })), normal, 400)).toBeNull();
    expect(assessEdit([{ insertedLength: 0, removedLength: 5000 }], normal, 400)).toBeNull();
    expect(assessEdit([{ insertedLength: 399, removedLength: 0 }], normal, 400)).toBeNull();
  });

  it('excludes undo, redo, starter code and internal pastes', () => {
    const big = [{ insertedLength: 5000, removedLength: 5000 }];
    for (const key of ['isUndoing', 'isRedoing', 'isFlush', 'isInternalPaste'] as const) {
      expect(assessEdit(big, { ...normal, [key]: true }, 400), key).toBeNull();
    }
  });

  it('reports at most once per question per interval', () => {
    let now = 0;
    const throttle = new InsertionThrottle(30_000, () => now);
    expect(throttle.shouldReport('q1')).toBe(true);
    expect(throttle.shouldReport('q1')).toBe(false);
    expect(throttle.shouldReport('q2')).toBe(true);
    now = 30_001;
    expect(throttle.shouldReport('q1')).toBe(true);
  });
});
