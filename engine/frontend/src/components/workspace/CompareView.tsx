import { useLayoutEffect, useRef } from "react";
import { history } from "@codemirror/commands";
import { MergeView } from "@codemirror/merge";
import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import type { FileDocument } from "../../api/types";
import { codeView } from "../../lib/editor";
import type { OpenFile } from "../../lib/openFile";
import { Button } from "../ui";
import { GuessedEncoding } from "./FileNotices";

/** Amber is what is on disk, blue is the Owner's own text, as on the lamps of the tabs. */
const differences = EditorView.theme({
  "&.cm-merge-a .cm-changedLine, &.cm-merge-b .cm-changedLine": { backgroundColor: "var(--code-line)" },
  "&.cm-merge-a .cm-changedText, &.cm-merge-a .cm-deletedText": { background: "var(--code-found)" },
  "&.cm-merge-b .cm-changedText": { background: "var(--code-selection)" },
  "&.cm-merge-a .cm-changedLineGutter": { background: "var(--amber)" },
  "&.cm-merge-b .cm-changedLineGutter": { background: "var(--chart)" },
  ".cm-collapsedLines": { padding: "3px 12px", color: "var(--ink-2)", background: "var(--surface-2)", font: "12px var(--font)" },
  ".cm-mergeSpacer": { backgroundColor: "var(--code-line)" },
});
const wording = EditorState.phrases.of({ "$ unchanged lines": "Show $ unchanged lines" });
const name = (label: string) => EditorView.contentAttributes.of({ "aria-label": label });

/** The version on disk beside the Owner's text, after both changed. Nothing is written until the Owner chooses. */
export function CompareView({ file, disk, again, saving }: {
  file: OpenFile;
  disk: FileDocument;
  /** The file on disk changed once more since `disk` was read. */
  again: boolean;
  saving: boolean;
}) {
  const box = useRef<HTMLDivElement>(null), texts = useRef<HTMLDivElement>(null);
  const { path } = file.ref, theirs = disk.content;

  useLayoutEffect(() => {
    // The editor that had the focus has just left the page.
    if (document.activeElement === document.body) box.current?.focus();
    const mine = file.view;
    if (theirs === null || !mine) return;
    const shared = [codeView(path, theirs), EditorView.lineWrapping, differences, wording];
    const both = new MergeView({
      parent: texts.current!,
      a: { doc: theirs, extensions: [name("Version on disk"), EditorState.readOnly.of(true), shared] },
      b: {
        doc: mine.state.doc,
        // Every edit made here is made in the file's own editor too, so nothing depends on how this view closes.
        extensions: [name("Your version"), history(), shared, EditorView.updateListener.of((u) => { if (u.docChanged) mine.dispatch({ changes: u.changes }); })],
      },
      revertControls: "a-to-b",
      renderRevertControl: copyButton,
      collapseUnchanged: { margin: 3, minSize: 6 },
    });
    return () => both.destroy();
  }, [file, path, theirs]);

  return (
    <div ref={box} className="compare" role="region" aria-label="Compare versions" tabIndex={-1}>
      <div className="compare__bar">
        <p>
          {theirs === null
            ? <>The file on disk is now {disk.kind === "binary" ? "a binary file" : "larger than 5 MiB"}, so it cannot be shown here. Nothing was overwritten, and your text is still in this tab.</>
            : <>This file changed on disk after you opened it. Nothing was overwritten. An arrow copies one change from the disk into your version.</>}
        </p>
        <div className="row">
          {again && <Button onClick={() => void file.compare()}>It changed again: show the newest</Button>}
          {theirs !== null && <>
            <Button onClick={() => void file.save(disk)} disabled={saving || disk.encoding_source === "guessed"}>{saving ? "Saving..." : "Save my version over it"}</Button>
            <Button onClick={() => file.take(disk)} disabled={saving}>Take the version on disk</Button>
          </>}
          <Button onClick={() => file.keepEditing()} disabled={saving}>Keep editing</Button>
        </div>
      </div>
      <GuessedEncoding doc={disk} onEncoding={(e) => void file.compare(e)}>The encoding of the version on disk is a guess. Check that its text looks right before you save over it.</GuessedEncoding>
      {theirs !== null && <div className="compare__names" aria-hidden="true"><b>Version on disk</b><b>Your version</b></div>}
      <div ref={texts} className="compare__texts" />
    </div>
  );
}

function copyButton(): HTMLElement {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = "\u2192";
  b.title = "Copy this change into your version";
  b.setAttribute("aria-label", b.title);
  // The merge view listens for the mouse only. A key press arrives as a click without a mouse button.
  b.addEventListener("click", (e) => { if (!e.detail) b.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); });
  return b;
}
