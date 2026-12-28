// The Workspace tree as a flat list of rows. A directory is listed only while it is open, and the page
// draws only the rows in view, so a level with thousands of files stays quick.
import { ApiError } from "../api/client";
import { fileKey, folderKey, type FileEntry, type FileList, type FileRef } from "../api/types";
import type { OpenFolder } from "./workspace";

export interface TreeRow {
  key: string;
  ref: FileRef;
  name: string;
  /** "note" is a line of text about its directory, not an entry of it. */
  kind: "folder" | "note" | FileEntry["kind"];
  /** 1 for an open folder, 2 for what is directly in it. */
  level: number;
  open: boolean;
  faint: boolean;
  parent: string | null;
  position: number;
  siblings: number;
}
export interface TreeLevel { data: FileList | undefined; error: unknown }

/** The open directories whose level is on screen: every directory above them is open too. */
export function openDirectories(folders: OpenFolder[], expanded: string[]): FileRef[] {
  const open = new Set(expanded);
  return expanded.flatMap((key) => {
    const folder = folders.find((f) => key.startsWith(`${folderKey(f)}/`));
    if (!folder) return [];
    const { project_id, folder_id } = folder;
    const path = key.slice(folderKey(folder).length + 1), parts = path ? path.split("/") : [];
    const above = parts.map((_, i) => fileKey({ project_id, folder_id, path: parts.slice(0, i).join("/") }));
    return above.every((k) => open.has(k)) ? [{ project_id, folder_id, path }] : [];
  });
}

export function treeRows(folders: OpenFolder[], names: Map<string, string>, expanded: string[], levels: Map<string, TreeLevel>, showHidden: boolean): TreeRow[] {
  const open = new Set(expanded), rows: TreeRow[] = [];
  const addLevel = (dir: FileRef, level: number) => {
    const parent = fileKey(dir), { data, error } = levels.get(parent) ?? {};
    const note = (name: string) => rows.push({ key: `${parent}\n`, ref: dir, name, kind: "note", level, open: false, faint: true, parent, position: 0, siblings: 0 });
    // After a failed refresh the old list is still in memory; it must not look current.
    if (error) return note(error instanceof ApiError ? error.message : "This folder could not be read.");
    if (!data) return note("Loading...");
    const items = data.items.filter((i) => showHidden || !i.hidden);
    items.forEach((item, i) => {
      const ref = { project_id: dir.project_id, folder_id: dir.folder_id, path: item.path }, key = fileKey(ref);
      const isOpen = item.kind === "directory" && open.has(key);
      rows.push({
        key, ref, name: item.name, kind: item.kind, level, open: isOpen, parent, position: i + 1, siblings: items.length,
        faint: item.hidden || item.kind === "link" || item.kind === "other",
      });
      if (isOpen) addLevel(ref, level + 1);
    });
    if (data.truncated) note("There are more files here. Find them by name with Ctrl+P.");
    else if (!items.length) note(data.items.length ? "Only hidden entries" : "Empty");
  };
  folders.forEach((f, i) => {
    const ref = { project_id: f.project_id, folder_id: f.folder_id, path: "" }, key = fileKey(ref), isOpen = open.has(key);
    rows.push({ key, ref, name: names.get(folderKey(f)) ?? f.root, kind: "folder", level: 1, open: isOpen, faint: false, parent: null, position: i + 1, siblings: folders.length });
    if (isOpen) addLevel(ref, 2);
  });
  return rows;
}
