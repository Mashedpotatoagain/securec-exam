import { useEffect, useRef } from 'react';

import { assessEdit, InsertionThrottle } from '../../security/insertionMonitor';
import type { GuardedField } from '../../security/pasteGuard';
import type { ExamRuntime } from '../exam/runtime';
import { editorOptions, enableBasicCompletion, monaco, monacoTheme, type ThemeName } from './monacoSetup';

interface Props {
  runtime: ExamRuntime;
  questionId: string;
  questionLabel: string;
  readOnly: boolean;
  theme: ThemeName;
  fontSize: number;
  allowCompletion: boolean;
  largeInsertThreshold: number;
  /** Gives the paste guard access to this editor. */
  onField: (field: GuardedField | null) => void;
}

/**
 * The C code editor. One Monaco model per question; switching questions swaps
 * the model and keeps each question's cursor and scroll position.
 */
export function EditorPane(props: Props) {
  const container = useRef<HTMLDivElement>(null);
  const editorRef = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const models = useRef(new Map<string, monaco.editor.ITextModel>());
  const viewStates = useRef(new Map<string, monaco.editor.ICodeEditorViewState | null>());
  const current = useRef(props.questionId);
  const internalPaste = useRef(false);
  const latest = useRef(props);
  latest.current = props;

  useEffect(() => {
    const element = container.current;
    if (!element) return undefined;
    let disposed = false;
    const throttle = new InsertionThrottle();
    const disposables: monaco.IDisposable[] = [];

    const create = async () => {
      if (latest.current.allowCompletion) await enableBasicCompletion();
      if (disposed) return;
      const editor = monaco.editor.create(element, {
        ...editorOptions({
          fontSize: latest.current.fontSize,
          theme: latest.current.theme,
          allowCompletion: latest.current.allowCompletion,
          label: `Code editor for ${latest.current.questionLabel}`,
        }),
        readOnly: latest.current.readOnly,
        model: null,
      });
      editorRef.current = editor;

      disposables.push(
        editor.onDidChangeModelContent((event) => {
          const questionId = current.current;
          const model = editor.getModel();
          if (!model) return;
          latest.current.runtime.onSourceChange(questionId, model.getValue());
          const unusual = assessEdit(
            event.changes.map((change) => ({ insertedLength: change.text.length, removedLength: change.rangeLength })),
            { isUndoing: event.isUndoing, isRedoing: event.isRedoing, isFlush: event.isFlush, isInternalPaste: internalPaste.current },
            latest.current.largeInsertThreshold,
          );
          if (unusual && throttle.shouldReport(questionId)) latest.current.runtime.reportUnusualEdit(questionId, unusual);
        }),
        editor.onDidChangeCursorPosition(() => latest.current.runtime.activity.noteEditorInteraction()),
        editor.onDidScrollChange(() => latest.current.runtime.activity.noteInterfaceInteraction()),
      );
      editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => void latest.current.runtime.save());

      const selections = () => editor.getSelections() ?? [];
      latest.current.onField({
        element,
        getCopyText() {
          const model = editor.getModel();
          if (!model) return '';
          // With nothing selected, copy takes the whole line, as editors usually do.
          return selections()
            .map((selection) =>
              selection.isEmpty()
                ? model.getLineContent(selection.startLineNumber) + model.getEOL()
                : model.getValueInRange(selection),
            )
            .join(selections().length > 1 ? model.getEOL() : '');
        },
        deleteSelection() {
          const model = editor.getModel();
          if (!model) return;
          editor.pushUndoStop();
          editor.executeEdits(
            'securec.cut',
            selections().map((selection) => {
              if (!selection.isEmpty()) return { range: selection, text: '' };
              const line = selection.startLineNumber;
              const range =
                line < model.getLineCount()
                  ? new monaco.Range(line, 1, line + 1, 1)
                  : new monaco.Range(line, 1, line, model.getLineMaxColumn(line));
              return { range, text: '' };
            }),
          );
          editor.pushUndoStop();
        },
        insertText(text: string) {
          internalPaste.current = true;
          try {
            editor.pushUndoStop();
            editor.executeEdits(
              'securec.internal-paste',
              selections().map((selection) => ({ range: selection, text, forceMoveMarkers: true })),
            );
            editor.pushUndoStop();
          } finally {
            internalPaste.current = false;
          }
        },
        isReadOnly: () => editor.getOption(monaco.editor.EditorOption.readOnly),
      });
      showModel(current.current);
      editor.focus();
    };

    const showModel = (questionId: string) => {
      const editor = editorRef.current;
      if (!editor) return;
      let model = models.current.get(questionId);
      if (!model) {
        model = monaco.editor.createModel(latest.current.runtime.revisions.getSource(questionId), 'c');
        model.setEOL(monaco.editor.EndOfLineSequence.LF);
        models.current.set(questionId, model);
      }
      editor.setModel(model);
      const state = viewStates.current.get(questionId);
      if (state) editor.restoreViewState(state);
    };
    (container.current as HTMLDivElement & { showModel?: (id: string) => void }).showModel = showModel;

    void create();
    return () => {
      disposed = true;
      latest.current.onField(null);
      for (const disposable of disposables) disposable.dispose();
      editorRef.current?.dispose();
      editorRef.current = null;
      for (const model of models.current.values()) model.dispose();
      models.current.clear();
    };
    // The editor is created once for the lifetime of the examination screen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Switch question: remember where the student was, then show the other model.
  useEffect(() => {
    const editor = editorRef.current;
    if (!editor || current.current === props.questionId) {
      current.current = props.questionId;
      return;
    }
    viewStates.current.set(current.current, editor.saveViewState());
    current.current = props.questionId;
    (container.current as (HTMLDivElement & { showModel?: (id: string) => void }) | null)?.showModel?.(props.questionId);
    editor.updateOptions({ ariaLabel: `Code editor for ${props.questionLabel}` });
    editor.focus();
  }, [props.questionId, props.questionLabel]);

  useEffect(() => {
    editorRef.current?.updateOptions({ readOnly: props.readOnly, fontSize: props.fontSize });
  }, [props.readOnly, props.fontSize]);

  useEffect(() => {
    monaco.editor.setTheme(monacoTheme(props.theme));
  }, [props.theme]);

  return <div ref={container} className="editor-host" data-testid="code-editor" />;
}
