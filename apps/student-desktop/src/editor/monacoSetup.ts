/**
 * Monaco, restricted to what a C examination needs.
 *
 * Monaco's features are opt-in modules. Only the ones imported here exist in
 * the application; the rest are not merely switched off, they are not bundled:
 *
 *   included: syntax highlighting for C, bracket matching, auto-indent,
 *             comment toggling, line and word operations, multi-cursor,
 *             undo/redo, find and replace, folding, go to line, word
 *             highlighting, and the Tab-focus toggle for keyboard users;
 *   absent:   clipboard actions, drag and drop, drop/paste-into, the context
 *             menu, suggestions, snippets, inline completions, parameter
 *             hints, code actions, links, the command palette, rename,
 *             references, formatting providers and every language service.
 *
 * Word-based completion is loaded only if the instructor's policy allows it.
 */

import 'monaco-editor/features/codeEditor/register';
import 'monaco-editor/features/tokenization/register';
import 'monaco-editor/features/bracketMatching/register';
import 'monaco-editor/features/comment/register';
import 'monaco-editor/features/indentation/register';
import 'monaco-editor/features/linesOperations/register';
import 'monaco-editor/features/wordOperations/register';
import 'monaco-editor/features/cursorUndo/register';
import 'monaco-editor/features/multicursor/register';
import 'monaco-editor/features/find/register';
import 'monaco-editor/features/folding/register';
import 'monaco-editor/features/gotoLine/register';
import 'monaco-editor/features/wordHighlighter/register';
import 'monaco-editor/features/toggleTabFocusMode/register';
import 'monaco-editor/features/readOnlyMessage/register';
import 'monaco-editor/languages/definitions/cpp/register';

import * as monaco from 'monaco-editor/editor';
import EditorWorker from 'monaco-editor/editor/editor.worker?worker';

(self as unknown as { MonacoEnvironment: monaco.Environment }).MonacoEnvironment = {
  getWorker: () => new EditorWorker(),
};

let completionLoaded = false;

/** Load word-based completion. Called only when the examination policy permits it. */
export async function enableBasicCompletion(): Promise<void> {
  if (completionLoaded) return;
  completionLoaded = true;
  await import('monaco-editor/features/suggest/register');
}

export type ThemeName = 'light' | 'dark' | 'contrast';

export function monacoTheme(theme: ThemeName): string {
  if (theme === 'dark') return 'vs-dark';
  if (theme === 'contrast') return 'hc-black';
  return 'vs';
}

export function editorOptions(settings: {
  fontSize: number;
  theme: ThemeName;
  allowCompletion: boolean;
  label: string;
}): monaco.editor.IStandaloneEditorConstructionOptions {
  const completion = settings.allowCompletion;
  return {
    language: 'c',
    theme: monacoTheme(settings.theme),
    fontSize: settings.fontSize,
    automaticLayout: true,
    tabSize: 4,
    insertSpaces: true,
    detectIndentation: false,
    autoIndent: 'full',
    autoClosingBrackets: 'languageDefined',
    autoClosingQuotes: 'languageDefined',
    matchBrackets: 'always',
    lineNumbers: 'on',
    minimap: { enabled: false },
    scrollBeyondLastLine: false,
    renderWhitespace: 'selection',
    fixedOverflowWidgets: true,
    ariaLabel: settings.label,
    accessibilitySupport: 'auto',
    // The classic hidden-textarea input path: clipboard events behave predictably for the paste guard.
    editContext: false,
    // No route for outside content.
    contextmenu: false,
    dragAndDrop: false,
    dropIntoEditor: { enabled: false },
    pasteAs: { enabled: false },
    selectionClipboard: false,
    copyWithSyntaxHighlighting: false,
    links: false,
    // No assistance beyond highlighting and indentation, unless the policy allows word completion.
    quickSuggestions: completion,
    wordBasedSuggestions: completion ? 'currentDocument' : 'off',
    suggestOnTriggerCharacters: false,
    acceptSuggestionOnEnter: completion ? 'on' : 'off',
    tabCompletion: 'off',
    snippetSuggestions: 'none',
    parameterHints: { enabled: false },
    inlineSuggest: { enabled: false },
    codeLens: false,
    hover: { enabled: 'off' },
    stickyScroll: { enabled: false },
  };
}

export { monaco };
