// What the Workspace shows: the open folders, the tabs, and how they are shown. This browser remembers it
// as references only; the text of a file is never stored here.
import { useSyncExternalStore } from "react";
import { onDatabase } from "../api/client";
import { fileKey, folderKey, type FileRef, type FolderRef, type TextEncoding } from "../api/types";
import { baseName, dirName } from "./fileFacts";

export type MarkdownView = "preview" | "source" | "side";
export interface OpenFolder extends FolderRef { root: string }
export interface OpenTab extends FileRef {
  /** How a Markdown file is shown; preview unless the Owner chose otherwise. */
  view?: MarkdownView;
  /** The encoding the Owner chose for this file. */
  encoding?: TextEncoding;
}
export interface Workspace {
  folders: OpenFolder[];
  tabs: OpenTab[];
  /** Key of the tab in front. */
  active: string | null;
  /** Keys of the directories that are open in the tree. */
  expanded: string[];
  treeWidth: number;
  showHidden: boolean;
  /** The database that the ids are from. */
  database?: string;
}

const KEY = "mas.workspace.v1";
export const TREE_DEFAULT = 280;
export const TREE_MIN = 200;
const NOTHING: Workspace = { folders: [], tabs: [], active: null, expanded: [], treeWidth: TREE_DEFAULT, showHidden: false };

/** Reads the stored view. Anything that is not what this version writes is left out. */
function read(): Workspace {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Record<keyof Workspace, unknown>>;
    const list = <T,>(x: unknown, ok: (item: T) => boolean) => (Array.isArray(x) ? (x as T[]).filter((i) => !!i && ok(i)) : []);
    const text = (...xs: unknown[]) => xs.every((x) => typeof x === "string");
    const folders = list<OpenFolder>(v.folders, (f) => text(f.project_id, f.folder_id, f.root));
    const tabs = list<OpenTab>(v.tabs, (t) => text(t.project_id, t.folder_id, t.path) && folders.some((f) => folderKey(f) === folderKey(t)));
    return {
      folders,
      tabs,
      active: tabs.some((t) => fileKey(t) === v.active) ? (v.active as string) : tabs.length ? fileKey(tabs[0]) : null,
      expanded: list<string>(v.expanded, (k) => text(k)),
      treeWidth: typeof v.treeWidth === "number" ? v.treeWidth : TREE_DEFAULT,
      showHidden: v.showHidden === true,
      database: text(v.database) ? (v.database as string) : undefined,
    };
  } catch {
    return NOTHING;
  }
}

let state: Workspace | undefined;
const listeners = new Set<() => void>();
const current = () => (state ??= read());
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
function change(next: Partial<Workspace>) {
  state = { ...current(), ...next };
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    /* storage blocked: the Workspace works, it is only not remembered */
  }
  listeners.forEach((l) => l());
}

onDatabase((id) => {
  const { database, treeWidth, showHidden } = current();
  if (database !== id) change({ ...NOTHING, treeWidth, showHidden, database: id });
});

export const useWorkspace = () => useSyncExternalStore(subscribe, current);
/** For tests: read the stored view again, as after a restart. */
export const restartWorkspace = () => { state = undefined; };

export function addFolder(f: OpenFolder) {
  const { folders, expanded } = current();
  if (folders.some((x) => folderKey(x) === folderKey(f))) return;
  change({ folders: [...folders, f], expanded: [...expanded, fileKey({ ...f, path: "" })] });
}

/** Takes a folder and its tabs off the view. Nothing changes on disk or in MAS. */
export function removeFolder(f: FolderRef) {
  const inside = `${folderKey(f)}/`;
  removeTabs(current().tabs.map(fileKey).filter((k) => k.startsWith(inside)));
  const { folders, expanded } = current();
  change({ folders: folders.filter((x) => folderKey(x) !== folderKey(f)), expanded: expanded.filter((k) => !k.startsWith(inside)) });
}

export function openTab({ project_id, folder_id, path }: FileRef) {
  const { tabs } = current();
  const tab = { project_id, folder_id, path }, key = fileKey(tab);
  change({ tabs: tabs.some((t) => fileKey(t) === key) ? tabs : [...tabs, tab], active: key });
}
export const showTab = (key: string) => change({ active: key });
export const setTab = (key: string, next: Pick<OpenTab, "view" | "encoding">) =>
  change({ tabs: current().tabs.map((t) => (fileKey(t) === key ? { ...t, ...next } : t)) });

/** Closes tabs. When the one in front goes, the next one to its right comes forward, else the one to its left. */
export function removeTabs(keys: string[]) {
  const { tabs, active } = current();
  const stays = (t: OpenTab) => !keys.includes(fileKey(t));
  const at = tabs.findIndex((t) => fileKey(t) === active);
  const next = at < 0 || stays(tabs[at]) ? tabs[at] : tabs.slice(at).find(stays) ?? tabs.slice(0, at).reverse().find(stays);
  change({ tabs: tabs.filter(stays), active: next ? fileKey(next) : null });
}

export function toggleDirectory(key: string) {
  const { expanded } = current();
  change({ expanded: expanded.includes(key) ? expanded.filter((k) => k !== key) : [...expanded, key] });
}
export const setShowHidden = (showHidden: boolean) => change({ showHidden });
export const setTreeWidth = (w: number) => change({ treeWidth: Math.round(Math.max(TREE_MIN, Math.min(w, window.innerWidth - 480))) });

/** The name of each open folder; two folders with the same name also show where they are. */
export function folderNames(folders: OpenFolder[]): Map<string, string> {
  const bases = folders.map((f) => baseName(f.root));
  return new Map(folders.map((f, i) => {
    const twin = bases.indexOf(bases[i]) !== bases.lastIndexOf(bases[i]);
    return [folderKey(f), twin ? `${bases[i]} (${dirName(f.root) || f.root})` : bases[i]];
  }));
}
