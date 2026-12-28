// The code view of the Workspace: CodeMirror with the app's own colours, which come from tokens.css so
// that both themes work.
import { defaultKeymap, historyKeymap, indentWithTab } from "@codemirror/commands";
import { cpp } from "@codemirror/lang-cpp";
import { bracketMatching, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
import { EditorState, type Extension } from "@codemirror/state";
import { EditorView, highlightActiveLine, highlightActiveLineGutter, highlightSpecialChars, keymap, lineNumbers } from "@codemirror/view";
import { classHighlighter } from "@lezer/highlight";
import { isCFile, isMarkdown } from "./fileFacts";

const look = EditorView.theme({
  "&": { height: "100%", color: "var(--ink)", backgroundColor: "var(--code-bg)", fontSize: "13px" },
  "&.cm-focused": { outline: "none" },
  // no ligatures: "!=" and "->" must look like what is in the file
  ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "20px", fontVariantLigatures: "none" },
  ".cm-content": { padding: "8px 0 24px", caretColor: "var(--ink)" },
  ".cm-line": { padding: "0 16px 0 10px" },
  ".cm-line::selection, .cm-line ::selection": { backgroundColor: "var(--code-selection)" },
  ".cm-activeLine": { backgroundColor: "transparent" },
  "&.cm-focused .cm-activeLine": { backgroundColor: "var(--code-line)" },
  ".cm-gutters": { backgroundColor: "var(--code-bg)", color: "var(--faint)", border: "0" },
  "&.cm-editor .cm-gutters-before": { borderRightWidth: "0" },
  ".cm-lineNumbers .cm-gutterElement": { padding: "0 8px 0 14px", minWidth: "44px" },
  ".cm-activeLineGutter": { backgroundColor: "transparent" },
  "&.cm-focused .cm-activeLineGutter": { backgroundColor: "var(--code-line)", color: "var(--ink)" },
  ".cm-specialChar": { color: "var(--alert)" },
  "&.cm-focused .cm-matchingBracket": { backgroundColor: "var(--code-selection)", outline: "1px solid var(--line-strong)" },
  "&.cm-focused .cm-nonmatchingBracket": { backgroundColor: "transparent", color: "var(--alert)" },
  ".cm-selectionMatch": { backgroundColor: "var(--code-match)" },
  ".cm-searchMatch": { backgroundColor: "var(--code-found)" },
  ".cm-searchMatch-selected": { backgroundColor: "var(--code-found)", outline: "2px solid var(--amber)" },
  // the search panel, in the style of the other controls
  ".cm-panels": { backgroundColor: "var(--surface-solid)", color: "var(--ink)" },
  ".cm-panels-top": { borderBottom: "1px solid var(--line)" },
  ".cm-panel.cm-search": { padding: "6px 34px 6px 10px", font: "13px var(--font)" },
  ".cm-panel.cm-search label": { fontSize: "12px", color: "var(--ink-2)" },
  ".cm-panel.cm-search input[type=checkbox]": { verticalAlign: "-2px", accentColor: "var(--chart)" },
  ".cm-panel.cm-search [name=close]": { top: "5px", right: "8px", padding: "2px 7px", color: "var(--ink-2)", font: "18px var(--font)", cursor: "pointer" },
  ".cm-textfield": { font: "13px var(--mono)", color: "var(--ink)", backgroundColor: "var(--code-bg)", border: "1px solid var(--line-strong)", borderRadius: "5px", padding: "3px 7px" },
  ".cm-textfield:focus": { outline: "none", borderColor: "var(--chart)" },
  ".cm-button": { font: "500 12px var(--font)", color: "var(--ink)", background: "var(--surface-2)", border: "1px solid var(--line-strong)", borderRadius: "5px", padding: "3px 9px", cursor: "pointer" },
  ".cm-button:hover": { borderColor: "var(--ink-2)" },
  ".cm-button:active": { backgroundImage: "none", backgroundColor: "var(--chart-soft)" },
});

/** The words of the search panel. */
const words = EditorState.phrases.of({
  next: "Next", previous: "Previous", all: "Select all", "match case": "Match case", regexp: "Regular expression", "by word": "Whole words",
  replace: "Replace", "replace all": "Replace all", close: "Close",
});

/** What every code view shares: the look, line numbers, C/C++ colours, search in the file and the usual keys. */
export function codeView(path: string, text: string): Extension[] {
  return [
    look,
    lineNumbers(),
    highlightSpecialChars(),
    highlightActiveLine(),
    highlightActiveLineGutter(),
    highlightSelectionMatches(),
    bracketMatching(),
    syntaxHighlighting(classHighlighter),
    search({ top: true }),
    words,
    keymap.of([...searchKeymap, ...historyKeymap, ...defaultKeymap, indentWithTab]),
    EditorState.tabSize.of(4),
    indentUnit.of(indentOf(text)),
    isCFile(path) ? cpp() : [],
    isMarkdown(path) ? EditorView.lineWrapping : [],
    EditorView.contentAttributes.of({ "aria-label": path }),
    // A file dropped from Windows Explorer would paste its text into this one.
    EditorView.domEventHandlers({ drop: (e) => !!e.dataTransfer?.files.length }),
  ];
}

/** The indentation most lines of the text use: a tab, or 2, 4 or 8 spaces. */
export function indentOf(text: string): string {
  const indents = text.slice(0, 100_000).match(/^(\t| {2,})(?=\S|\t)/gm) ?? [];
  const spaces = indents.filter((i) => i !== "\t");
  if (spaces.length * 2 < indents.length) return "\t";
  const unit = [8, 4, 2].find((n) => spaces.filter((s) => s.length % n === 0).length >= spaces.length * 0.8);
  return " ".repeat(spaces.length && unit ? unit : 4);
}
