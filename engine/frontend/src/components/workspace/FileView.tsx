import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type MutableRefObject } from "react";
import { flushSync } from "react-dom";
import { fileKey, type FileRef, type TextEncoding } from "../../api/types";
import { ENCODINGS, isMarkdown } from "../../lib/fileFacts";
import { fileOf, isGone, type FileSnapshot, type OpenFile } from "../../lib/openFile";
import { RichMarkdown, showHeading } from "../../lib/richMarkdown";
import { setTab, type MarkdownView, type OpenTab } from "../../lib/workspace";
import { Button, ErrorNote } from "../ui";
import { ChatIcon } from "./chat/icons";
import { CompareView } from "./CompareView";
import { Dialog } from "./Dialog";
import { FileNotices } from "./FileNotices";
import { FileStatus } from "./FileStatus";
import { panelId, tabId } from "./FileTabs";

/** What to do in a file that was just opened, once its text is on the page. */
export interface Goal { key: string; focus?: boolean; anchor?: string; line?: number }

const VIEWS: [MarkdownView, string][] = [["preview", "Preview"], ["source", "Source"], ["side", "Side by side"]];

/** One open file: where it is, what the Owner should know about it, its text, and its facts below. It stays on
 *  the page while another tab is in front, and keeps its undo history, scroll position and selection. */
export function FileView({ tab, folder, shown, goal, onOpen, onChat, onMenu }: {
  tab: OpenTab;
  /** Name of the folder the file is in. */
  folder: string;
  shown: boolean;
  goal: MutableRefObject<Goal | null>;
  /** A link in the preview leads to another file. */
  onOpen: (file: FileRef, anchor?: string) => void;
  /** Adds the selected lines, or the whole file, to the question in the chat. */
  onChat: () => void;
  /** A right click, or the menu key, on selected lines. */
  onMenu: (x: number, y: number) => void;
}) {
  const key = fileKey(tab), file = fileOf(tab);
  const s = useSyncExternalStore(file.subscribe, file.get);
  useEffect(() => { if (!file.started) void file.open(tab.encoding); }, [file, tab.encoding]);
  // The tab remembers an encoding the Owner chose, for as long as it fits the file.
  const chosen = s.doc?.encoding_source === "chosen" ? s.doc.encoding! : undefined, read = !!s.doc;
  useEffect(() => { if (read && chosen !== tab.encoding) setTab(key, { encoding: chosen }); }, [read, chosen, tab.encoding, key]);

  const view = isMarkdown(tab.path) ? tab.view ?? "preview" : "source";

  const body = useRef<HTMLDivElement>(null);
  const focusText = () => (body.current?.querySelector<HTMLElement>(".cm-content, .file__preview") ?? body.current)?.focus();
  useEffect(() => {
    const next = goal.current;
    if (next?.key !== key || !shown || !s.doc || document.querySelector("dialog[open]")) return;
    // A line is in the source, so a Markdown file shows that beside its page first.
    if (next.line && view === "preview") return setTab(key, { view: "side" });
    goal.current = null;
    if (next.focus) focusText();
    if (next.anchor) showHeading(panelId(key), next.anchor);
    if (next.line) file.goTo(next.line, 1);
  });
  // The Owner chose between two versions: go on in the text.
  const comparing = !!s.compare, compared = useRef(false);
  useEffect(() => {
    if (compared.current && !comparing && document.activeElement === document.body) focusText();
    compared.current = comparing;
  }, [comparing]);

  /** Another encoding means reading the file again, so unsaved edits are asked about first. */
  const [asking, setAsking] = useState<{ encoding?: TextEncoding } | null>(null);
  const choose = (encoding?: TextEncoding) => (file.get().dirty ? setAsking({ encoding }) : readAgain(encoding));
  const readAgain = (encoding?: TextEncoding) => void file.open(encoding, () => choose(encoding));

  const goToPlace = (line: number, column: number) => {
    flushSync(() => {
      if (comparing) file.keepEditing();
      if (view === "preview") setTab(key, { view: "side" });
    });
    file.goTo(line, column);
  };

  const dir = [folder, ...tab.path.split("/").slice(0, -1)];
  return (
    <section id={panelId(key)} role="tabpanel" aria-labelledby={tabId(key)} className={shown ? "file file--on" : "file"}>
      <header className="file__bar">
        <p className="file__path">{dir.map((d, i) => <span key={i}>{d}<i>/</i></span>)}<b>{tab.path.split("/").pop()}</b></p>
        {s.doc?.kind === "text" && isMarkdown(tab.path) && (
          <div className="file__views" role="group" aria-label="Show as">
            {VIEWS.map(([v, label]) => <button key={v} type="button" aria-pressed={v === view} onClick={() => setTab(key, { view: v })}>{label}</button>)}
          </div>
        )}
        {s.doc?.kind === "text" && <Button variant="ghost" className="file__chat" title="Add the selected lines, or the whole file, to your question (Ctrl+L)" aria-label="Add to chat" onClick={onChat}><ChatIcon name="add" /><span>Add to chat</span></Button>}
        {s.doc?.kind === "text" && !s.doc.read_only_reason && (
          <Button className="file__save" variant={s.dirty ? "primary" : undefined} title="Save (Ctrl+S)" disabled={!s.dirty || s.saving || comparing || isGone(s)} onClick={() => void file.save()}>
            {s.saving ? "Saving..." : "Save"}
          </Button>
        )}
      </header>
      <FileNotices file={file} s={s} onEncoding={choose} onPlace={goToPlace} />
      <div ref={body} className="file__body" tabIndex={-1} onContextMenu={(e) => {
        // Without a selection, or with Shift, this is the usual menu, which can paste.
        if (e.shiftKey || !file.view || file.view.state.selection.main.empty || !(e.target as Element).closest(".file__code .cm-content")) return;
        e.preventDefault();
        onMenu(e.clientX, e.clientY);
      }}>
        {!s.doc ? <Unread file={file} s={s} encoding={tab.encoding} />
          : s.compare ? <CompareView key={s.compare.digest} file={file} disk={s.compare} again={!!s.disk?.exists && s.disk.digest !== s.compare.digest} saving={s.saving} />
          : s.doc.kind === "text" ? <>
              {view !== "preview" && <Editor file={file} />}
              {view !== "source" && <Preview file={file} id={panelId(key)} onOpen={onOpen} />}
            </>
          : <p className="file__empty">{s.doc.kind === "binary" ? "This is a binary file, so there is no text to show." : "This file is larger than 5 MiB. The Workspace does not open files of this size."}</p>}
      </div>
      {s.doc && <FileStatus doc={s.doc} disk={s.disk} onEncoding={choose} />}
      {asking && (
        <Dialog title="Read the file again?" onCancel={() => setAsking(null)}>
          <p>{asking.encoding ? `To show the text as ${ENCODINGS[asking.encoding]}` : "To detect the encoding"}, MAS reads the file again from disk. Your unsaved edits would be lost.</p>
          <div className="row">
            <Button variant="primary" onClick={() => setAsking(null)}>Keep my edits</Button>
            <Button variant="danger" onClick={() => { setAsking(null); readAgain(asking.encoding); }}>Discard them and read again</Button>
          </div>
        </Dialog>
      )}
    </section>
  );
}

/** Before the first read worked. */
function Unread({ file, s, encoding }: { file: OpenFile; s: FileSnapshot; encoding?: TextEncoding }) {
  if (!s.problem && !isGone(s)) return <p className="file__empty file__empty--late" role="status">Loading...</p>;
  return (
    <div className="file__empty">
      {isGone(s) ? <p>MAS cannot find this file any more. It may have been moved or deleted.</p> : <ErrorNote error={s.problem?.error} />}
      <div className="row">
        <Button onClick={() => void file.open(encoding)}>Try again</Button>
        {encoding && !isGone(s) && <Button onClick={() => void file.open()}>Detect the encoding</Button>}
      </div>
    </div>
  );
}

/** The place on the page where the file's own editor is shown. */
function Editor({ file }: { file: OpenFile }) {
  const host = useRef<HTMLDivElement>(null), view = file.view;
  useLayoutEffect(() => file.attach(host.current!), [file, view]);
  return <div ref={host} className="file__code" />;
}

/** The Markdown as a page. It follows the edits, a moment after the last key. */
function Preview({ file, id, onOpen }: { file: OpenFile; id: string; onOpen: (file: FileRef, anchor?: string) => void }) {
  const [text, setText] = useState(() => file.text());
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    setText(file.text());
    const stop = file.onText(() => {
      clearTimeout(timer);
      timer = setTimeout(() => setText(file.text()), 200);
    });
    return () => { stop(); clearTimeout(timer); };
  }, [file]);
  return (
    <div className="file__preview" role="region" aria-label="Preview" tabIndex={0}>
      <RichMarkdown text={text} file={file.ref} id={id} onOpen={onOpen} />
    </div>
  );
}
