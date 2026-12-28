// What the chat pane shows, what was chosen last, and the questions that are not sent yet. This browser
// remembers the first two. A question, and the file text that goes with it, stays in the memory of the page.
import { useSyncExternalStore } from "react";
import type { EditorState, Text } from "@codemirror/state";
import type { Question } from "../../../api/chats";
import { onDatabase } from "../../../api/client";
import { folderKey, type FileRef, type FolderRef } from "../../../api/types";
import { fileOf, type Lines, type OpenFile } from "../../../lib/openFile";
import { MOST_ATTACHMENTS, type Part } from "./compose";

/** What a folder's pane shows when it is not a chat. An id never starts with "/". */
export const LIST = "/list";
export const NEW = "/new";

export interface ChatView {
  open: boolean;
  width: number;
  /** By folder key: the id of a chat, LIST or NEW. */
  at: Record<string, string>;
  /** The last choices, for the next new chat: the connection, and the model and effort of each connection. */
  connection: string;
  models: Record<string, { model: string; effort: string | null }>;
  readFiles: boolean;
  /** The database that the ids are from. */
  database?: string;
}

const KEY = "mas.chat.v1";
export const CHAT_DEFAULT = 400;
export const CHAT_MIN = 320;
/** An editor that is narrower than this is covered by the chat, not squeezed. */
export const EDITOR_MIN = 400;

/** Reads the stored view. Anything that is not what this version writes is left out. */
function read(): ChatView {
  let v: Partial<Record<keyof ChatView, unknown>> = {};
  try {
    v = (JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {}) as typeof v;
  } catch {
    /* storage blocked, or not ours */
  }
  const entries = <T,>(x: unknown, ok: (item: T) => boolean) => Object.fromEntries(Object.entries((x ?? {}) as Record<string, T>).filter(([, item]) => ok(item)));
  return {
    open: v.open === true,
    width: typeof v.width === "number" ? Math.max(CHAT_MIN, v.width) : CHAT_DEFAULT,
    at: entries<string>(v.at, (id) => typeof id === "string"),
    connection: typeof v.connection === "string" ? v.connection : "",
    models: entries<{ model: string; effort: string | null }>(v.models, (m) => typeof m?.model === "string" && (m.effort === null || typeof m.effort === "string")),
    readFiles: v.readFiles !== false,
    database: typeof v.database === "string" ? v.database : undefined,
  };
}

let view: ChatView | undefined;
const listeners = new Set<() => void>();
const current = () => (view ??= read());
const tell = () => listeners.forEach((l) => l());
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

export const useChatView = () => useSyncExternalStore(subscribe, current);

export function setChatView(next: Partial<ChatView>) {
  view = { ...current(), ...next };
  try {
    localStorage.setItem(KEY, JSON.stringify(view));
  } catch {
    /* it works, it is only not remembered */
  }
  tell();
}
onDatabase((id) => { if (current().database !== id) setChatView({ at: {}, connection: "", models: {}, database: id }); });
export const setChatWidth = (width: number, most: number) => setChatView({ width: Math.round(Math.max(CHAT_MIN, Math.min(width, most))) });
export const showInPane = (folder: FolderRef, what: string) => setChatView({ at: { ...current().at, [folderKey(folder)]: what } });

// ---- the focus --------------------------------------------------------------------------

let wanted = false;
/** Opens the pane and moves the focus to where the Owner can go on, once that is on the page. */
export function openChat() {
  wanted = true;
  setChatView({ open: true });
}
/** True once after openChat. */
export function takeFocus(): boolean {
  const now = wanted;
  wanted = false;
  return now;
}

// ---- questions that are not sent yet ----------------------------------------------------

export interface Attachment {
  id: number;
  path: string;
  /** Without a view after its tab was closed. */
  file: OpenFile;
  /** Null for the whole file. */
  lines: Lines | null;
  /** The text of the file as it is in the editor now, or was when its tab was closed. */
  doc: Text;
  unsaved: boolean;
}
export interface Draft { text: string; attachments: Attachment[] }

const EMPTY: Draft = { text: "", attachments: [] };
let drafts = new Map<string, Draft>();
/** Stops following the file of an attachment, by its id. */
const following = new Map<number, () => void>();
let ids = 0;
/** By draft key: the question that went out and whose fate is not known yet. Sent again it keeps its key, so it is
 *  asked, and paid, once. It stays here with its draft, because the pane can be closed in between. */
export const asked = new Map<string, { question: Question; key: string }>();

/** The question of a chat, or of the chat that is only being set up (NEW). */
export const draftKey = (folder: FolderRef, chat: string) => `${folderKey(folder)}/${chat}`;
export const draftOf = (key: string) => drafts.get(key) ?? EMPTY;
export const useDraft = (key: string) => useSyncExternalStore(subscribe, () => draftOf(key));

function setDraft(key: string, draft: Draft | undefined) {
  const kept = new Set(draft?.attachments.map((a) => a.id));
  for (const { id } of draftOf(key).attachments) if (!kept.has(id)) { following.get(id)?.(); following.delete(id); }
  drafts = new Map(drafts);
  if (draft && (draft.text || draft.attachments.length)) drafts.set(key, draft);
  else {
    drafts.delete(key);
    asked.delete(key);
  }
  tell();
}
export const setQuestion = (key: string, text: string) => setDraft(key, { ...draftOf(key), text });
export const detach = (key: string, id: number) => setDraft(key, { ...draftOf(key), attachments: draftOf(key).attachments.filter((a) => a.id !== id) });
export const clearDraft = (key: string) => setDraft(key, undefined);

/** A question goes on in another chat: the one that was just made from it, or a new one when its chat is gone.
 *  False when there was no question. */
export function moveDraft(folder: FolderRef, chat: string, to: string): boolean {
  const from = draftKey(folder, chat), draft = drafts.get(from), there = draftOf(draftKey(folder, to));
  if (!draft) return false;
  drafts = new Map(drafts).set(draftKey(folder, to), {
    text: [there.text, draft.text].filter(Boolean).join("\n"), attachments: [...there.attachments, ...draft.attachments],
  });
  drafts.delete(from);
  asked.delete(from);
  tell();
  return true;
}

/** The whole lines that are selected in an editor; null when nothing is. */
export function selectedLines({ doc, selection: { main } }: EditorState): Lines | null {
  if (main.empty) return null;
  const first = doc.lineAt(main.from).number, last = doc.lineAt(main.to);
  // A selection that ends before the first character of a line does not mean that line.
  return { first, last: Math.max(first, main.to === last.from ? last.number - 1 : last.number) };
}

/** Adds an open file, or lines of it, to a question. It follows the editor until its tab is closed, so what is
 *  sent is the text the Owner sees. False when the question is full. */
export function attach(key: string, ref: FileRef, lines: Lines | null): boolean {
  const { text, attachments } = draftOf(key), same = ({ path, lines: l }: Attachment) => path === ref.path && l?.first === lines?.first && l?.last === lines?.last;
  const others = attachments.filter((a) => !same(a));
  if (others.length >= MOST_ATTACHMENTS) return false;
  const file = fileOf(ref), id = ++ids;
  const now = () => ({ doc: file.view!.state.doc, unsaved: file.get().dirty, lines: lines && { ...lines } });
  if (lines) file.lines.add(lines);
  const update = () => {
    if (!file.view) return; // another program made it a file without text: the last text stays
    const { doc, unsaved, lines: at } = now();
    drafts = new Map([...drafts].map(([k, d]) => [k, d.attachments.some((a) => a.id === id && (a.doc !== doc || a.unsaved !== unsaved))
      ? { ...d, attachments: d.attachments.map((a) => (a.id === id ? { ...a, doc, unsaved, lines: at } : a)) } : d]));
    tell();
  };
  const stops = [file.onText(update), file.subscribe(update)];
  following.set(id, () => {
    stops.forEach((stop) => stop());
    if (lines) file.lines.delete(lines);
  });
  setDraft(key, { text, attachments: [...others, { id, path: ref.path, file, ...now() }] });
  return true;
}

/** The text of an attachment, with the lines it is from. */
export function partOf({ path, lines, doc, unsaved }: Attachment): Part {
  return {
    path, unsaved, first_line: lines?.first ?? null, last_line: lines?.last ?? null,
    text: lines ? doc.sliceString(doc.line(lines.first).from, doc.line(lines.last).to) : doc.toString(),
  };
}
/** How long that text is, without making it. */
export const lengthOf = ({ lines, doc }: Attachment) => (lines ? doc.line(lines.last).to - doc.line(lines.first).from : doc.length);

/** For tests: the start of the app with this stored view, or none. */
export function restartChat(stored?: Partial<ChatView>) {
  following.forEach((stop) => stop());
  following.clear();
  drafts = new Map();
  asked.clear();
  wanted = false;
  view = undefined;
  if (stored) localStorage.setItem(KEY, JSON.stringify(stored));
  else localStorage.removeItem(KEY);
}
