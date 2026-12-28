// One open file of the Workspace: its editor, the version on disk that its text is based on, and what has
// happened to the file since. It lives outside React, so unsaved text survives a visit to another page.
import { history, isolateHistory } from "@codemirror/commands";
import { diff } from "@codemirror/merge";
import { ChangeSet, Compartment, EditorState, Text, Transaction, findClusterBreak, type StateEffect } from "@codemirror/state";
import { EditorView, type ViewUpdate } from "@codemirror/view";
import { ApiError } from "../api/client";
import { readDocument, saveDocument } from "../api/queries";
import { fileKey, type FileDocument, type FileRef, type FileState, type SaveConflict, type TextEncoding } from "../api/types";
import { codeView } from "./editor";
import { mainEnding, withOriginalEndings } from "./lineEndings";

export interface FileSnapshot {
  /** Facts of the version the text is based on; its content is in the editor. Null until it was read. */
  doc: Omit<FileDocument, "content"> | null;
  dirty: boolean;
  saving: boolean;
  /** Why the last read or save did not work. */
  problem: { of: "read" | "save"; error: unknown } | null;
  /** The file on disk as last seen. */
  disk: Omit<FileState, "path"> | null;
  /** Several checks in a row could not tell which version is on disk. */
  unsure: boolean;
  /** A newer version on disk, shown beside the text until the Owner chose between them. */
  compare: FileDocument | null;
}
const UNREAD: FileSnapshot = { doc: null, dirty: false, saving: false, problem: null, disk: null, unsure: false, compare: null };
/** A program that writes a file holds it for a moment. Only after this many checks without an answer is it said. */
const UNSURE_AFTER = 3;

export const isGone = (s: FileSnapshot) => s.disk?.exists === false;
export const isChanged = (s: FileSnapshot) => !!s.doc && !!s.disk?.exists && s.disk.digest !== s.doc.digest;

/** Whole lines of a text, counted from 1, the last one included. */
export interface Lines { first: number; last: number }

export class OpenFile {
  view: EditorView | null = null;
  /** Lines that something outside the editor refers to. They move with the text around them. */
  readonly lines = new Set<Lines>();
  private now = UNREAD;
  private readonly listeners = new Set<() => void>();
  private readonly readers = new Set<() => void>();
  private readonly readOnly = new Compartment();
  /** The text on disk, the same text as the editor counts it, and the ending that new lines get. */
  private base = { text: "", lines: Text.empty, eol: "\n" };
  /** Every edit since the base; `since` holds the ones typed while a save is running. */
  private changes = ChangeSet.empty(0);
  private since: ChangeSet | null = null;
  private running: Promise<boolean> | null = null;
  private place: StateEffect<unknown> | null = null;
  /** The newest read; the answer of an older one, or of a closed file, no longer counts. */
  private turn = 0;
  private settledAt = 0;
  /** Checks in a row without a digest. */
  private unanswered = 0;

  constructor(readonly ref: FileRef) {}

  readonly get = () => this.now;
  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };
  /** Tells when the text changed; the snapshot does not, so that typing redraws nothing else. */
  readonly onText = (reader: () => void) => {
    this.readers.add(reader);
    return () => void this.readers.delete(reader);
  };
  private set(next: Partial<FileSnapshot>) {
    this.now = { ...this.now, ...next };
    this.listeners.forEach((l) => l());
  }

  get started() { return this.turn > 0; }
  text() { return this.view?.state.doc.toString() ?? ""; }

  /** Puts the editor on the page. The returned function takes it off again and keeps its scroll position. */
  attach(host: HTMLElement) {
    const view = this.view;
    if (!view) return;
    host.append(view.dom);
    if (this.place) view.dispatch({ effects: this.place });
    return () => {
      this.place = view.scrollSnapshot();
      view.dom.remove();
    };
  }

  // ---- reading ---------------------------------------------------------------------------

  /** The version on disk, or null when it could not be read (`problem` says why) or no longer matters. */
  private async read(encoding: TextEncoding | undefined, orDetect = false): Promise<FileDocument | null> {
    const turn = ++this.turn;
    if (this.now.problem) this.set({ problem: null });
    try {
      const doc = await readDocument(this.ref, encoding).catch((error) => {
        if (orDetect && encoding && error instanceof ApiError && error.code === "encoding_mismatch") return readDocument(this.ref);
        throw error;
      });
      return turn === this.turn ? doc : null;
    } catch (error) {
      if (turn === this.turn) this.failed("read", error);
      return null;
    }
  }

  /** The newest version, read with the encoding the Owner chose for the older one, if it still fits. */
  private newest() {
    const { doc } = this.now;
    return this.read(doc?.encoding_source === "chosen" ? doc.encoding! : undefined, true);
  }

  private failed(of: "read" | "save", error: unknown) {
    if (error instanceof ApiError && error.status === 404) this.set({ disk: { exists: false, digest: null, writers: [] } });
    else this.set({ problem: { of, error } });
  }

  /** Reads the file for the first time, or again with another encoding (undefined: detect it). The text
   *  starts over, so the caller asks first when there are unsaved edits. When something was typed while the
   *  file was read, the text stays as it is and onEdited is called instead. */
  async open(encoding?: TextEncoding, onEdited?: () => void): Promise<boolean> {
    const before = this.view?.state.doc;
    const doc = await this.read(encoding);
    if (!doc) return false;
    if (before && this.view && !this.view.state.doc.eq(before)) {
      onEdited?.();
      return false;
    }
    this.start(doc);
    return true;
  }

  /** Shows this version in a new editor state: nothing of an earlier text or its history stays. */
  private start(doc: FileDocument) {
    if (doc.content === null) this.dropView();
    else {
      const state = EditorState.create({
        doc: doc.content,
        extensions: [
          codeView(this.ref.path, doc.content),
          history(),
          this.readOnly.of([]),
          EditorView.updateListener.of((u) => { if (u.docChanged) this.edited(u); }),
        ],
      });
      const end = state.doc.lines;
      for (const l of this.lines) Object.assign(l, { first: Math.min(l.first, end), last: Math.min(l.last, end) });
      if (this.view) this.view.setState(state);
      else this.view = new EditorView({ state });
      this.place = null;
    }
    this.rebase(doc);
  }

  /** Takes the version on disk when there are no unsaved edits. Undo skips it: it was not the Owner's edit. */
  async reload() {
    const doc = await this.newest();
    if (doc) this.settle(doc, () => this.replace(doc, Transaction.addToHistory.of(false)));
  }

  /** Shows the version on disk beside the text; `encoding` is for one whose encoding is only a guess. */
  async compare(encoding?: TextEncoding) {
    const doc = await (encoding ? this.read(encoding) : this.newest());
    if (doc) this.settle(doc);
  }

  /** Unsaved edits are never replaced without asking: they are shown beside the version on disk. */
  private settle(doc: FileDocument, replace?: () => void) {
    if (doc.content !== null && this.view?.state.doc.eq(textOf(doc.content))) this.rebase(doc);
    else if (replace && !this.now.dirty) replace();
    else this.set({ compare: doc });
  }

  /** The Owner takes the version on disk. One Undo brings the own text back. */
  take(doc: FileDocument) {
    this.replace(doc, isolateHistory.of("full"));
  }
  keepEditing() { this.set({ compare: null }); }
  dismissProblem() { this.set({ problem: null }); }

  private replace(doc: FileDocument, annotations: Parameters<EditorView["dispatch"]>[0]["annotations"]) {
    // It was, or became, a file without text.
    if (doc.content === null || !this.view) return this.start(doc);
    const text = doc.content.replace(/\r\n?/g, "\n");
    const changes = diff(this.text(), text, { scanLimit: 500 }).map((c) => ({ from: c.fromA, to: c.toA, insert: text.slice(c.fromB, c.toB) }));
    this.view.dispatch({ changes, annotations });
    this.rebase(doc);
  }

  /** From here on, this version of the file is what the text is compared with. */
  private rebase({ content, ...doc }: FileDocument) {
    if (this.view && content !== null) {
      this.base = { text: content, lines: this.view.state.doc, eol: mainEnding(content) };
      this.changes = ChangeSet.empty(this.base.lines.length);
      this.view.dispatch({ effects: this.readOnly.reconfigure(EditorState.readOnly.of(doc.read_only_reason !== null)) });
    }
    this.settledAt = performance.now();
    this.unanswered = 0;
    this.set({ doc, unsure: false, dirty: false, problem: null, compare: null, disk: { exists: true, digest: doc.digest, writers: doc.writers } });
    this.readers.forEach((r) => r());
  }

  private dropView() {
    this.view?.destroy();
    this.view = null;
  }

  // ---- editing and saving ----------------------------------------------------------------

  private edited({ changes, startState: { doc: was }, state: { doc: now } }: ViewUpdate) {
    for (const l of this.lines) {
      l.first = now.lineAt(changes.mapPos(was.line(l.first).from, -1)).number;
      l.last = now.lineAt(changes.mapPos(was.line(l.last).to, 1)).number;
    }
    this.changes = this.changes.compose(changes);
    if (this.since) this.since = this.since.compose(changes);
    const dirty = !this.view!.state.doc.eq(this.base.lines);
    // Undone completely: every line ending is again the original one.
    if (!dirty) this.changes = ChangeSet.empty(this.base.lines.length);
    if (dirty !== this.now.dirty) this.set({ dirty });
    this.readers.forEach((r) => r());
  }

  /** Writes the text, if the file on disk is still the version it is based on, or `over`: the newer version
   *  that the Owner saw and chose to replace. True when nothing is left to save. */
  save(over?: FileDocument): Promise<boolean> {
    // Asked again while a save is running: when that one worked, save what was typed since.
    if (this.running) return this.running.then((ok) => ok && this.save());
    this.running = this.write(over).finally(() => { this.running = null; });
    return this.running;
  }

  private async write(over?: FileDocument): Promise<boolean> {
    const { view, base } = this;
    // Written over a newer version, the file keeps the encoding that version has.
    const target = over ? factsOf(over) : this.now.doc;
    if (!view || !target?.digest || !target.encoding) return false;
    if (!this.now.dirty && !over) return true;
    const sent = view.state.doc;
    const content = withOriginalEndings(base.text, this.changes, base.eol);
    this.since = ChangeSet.empty(sent.length);
    this.set({ saving: true, problem: null });
    try {
      const saved = await saveDocument(this.ref, target.digest, { content, encoding: target.encoding, encoding_chosen: target.encoding_source === "chosen" });
      const dirty = !view.state.doc.eq(sent);
      this.base = { text: content, lines: sent, eol: base.eol };
      this.changes = dirty ? this.since : ChangeSet.empty(sent.length);
      this.settledAt = performance.now();
      this.unanswered = 0;
      this.set({ doc: { ...target, ...saved }, unsure: false, dirty, compare: null, disk: { exists: true, digest: saved.digest, writers: this.now.disk?.writers ?? [] } });
      return true;
    } catch (error) {
      const current = error instanceof ApiError ? (error.body as unknown as SaveConflict | null)?.current : undefined;
      if (current) {
        this.settledAt = performance.now();
        this.set({ disk: { exists: true, digest: current.digest, writers: current.writers } });
        this.settle(current);
      } else this.failed("save", error);
      return !this.now.dirty;
    } finally {
      this.since = null;
      this.set({ saving: false });
    }
  }

  // ---- watching --------------------------------------------------------------------------

  /** An answer of files/state. One that was asked before the last read or save was done is out of date. */
  seen({ exists, digest, writers }: FileState, askedAt: number) {
    const { doc, disk, saving } = this.now;
    if (!doc || !disk || saving || askedAt < this.settledAt) return;
    // Without a digest the version is unknown: a program holds the file, or it is too large now. A save finds out.
    const unknown = exists && !digest && !!doc.digest;
    const next = unknown ? { ...disk, writers } : { exists, digest, writers };
    this.unanswered = unknown ? this.unanswered + 1 : 0;
    const unsure = this.unanswered >= UNSURE_AFTER;
    if (unsure !== this.now.unsure || JSON.stringify(next) !== JSON.stringify(disk)) this.set({ disk: next, unsure });
  }

  /** Selects one character of the text. Lines and columns start at 1 and count as the editor does. */
  goTo(line: number, column: number) {
    const view = this.view;
    if (!view) return;
    const at = view.state.doc.line(Math.max(1, Math.min(line, view.state.doc.lines)));
    const i = Math.max(0, Math.min(column - 1, at.length)), from = at.from + i;
    view.dispatch({ selection: { anchor: from, head: at.from + findClusterBreak(at.text, i) }, effects: EditorView.scrollIntoView(from, { y: "center" }) });
    view.focus();
  }

  close() {
    this.turn++;
    this.dropView();
  }
}

/** The text as the editor counts it: every kind of line break is one. */
const textOf = (content: string) => Text.of(content.split(/\r\n?|\n/));
const factsOf = ({ content: _, ...facts }: FileDocument) => facts;

const files = new Map<string, OpenFile>();

/** The open file of a tab: made on first use, kept until the tab is closed. */
export function fileOf(tab: FileRef): OpenFile {
  const key = fileKey(tab);
  let file = files.get(key);
  if (!file) files.set(key, (file = new OpenFile({ project_id: tab.project_id, folder_id: tab.folder_id, path: tab.path })));
  return file;
}
export function closeFile(key: string) {
  files.get(key)?.close();
  files.delete(key);
}
export const isUnsaved = (key: string) => !!files.get(key)?.get().dirty;

// Leaving the page would drop unsaved edits without a word: the browser, or the desktop window, asks first.
window.addEventListener("beforeunload", (e) => {
  if (![...files.keys()].some(isUnsaved)) return;
  e.preventDefault();
  e.returnValue = true;
});
