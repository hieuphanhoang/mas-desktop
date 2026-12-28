import { ApiError } from "../api/client";
import type { FileList } from "../api/types";
import { P_ROOT, entry } from "../test/workspaceApi";
import { openDirectories, treeRows, type TreeLevel } from "./fileTree";

const list = (path: string, items: FileList["items"], truncated = false): TreeLevel => ({ data: { folder_id: "root", path, items, truncated }, error: null });
const names = new Map([["p/root", "p"]]);
const rows = (expanded: string[], levels: Record<string, TreeLevel>, showHidden = false) => treeRows([P_ROOT], names, expanded, new Map(Object.entries(levels)), showHidden);
const seen = (r: ReturnType<typeof rows>) => r.map((x) => `${" ".repeat(x.level - 1)}${x.name}`);

test("only directories whose parents are all open are asked for", () => {
  const folders = [P_ROOT];
  expect(openDirectories(folders, ["p/root/", "p/root/src", "p/root/src/drv"]).map((d) => d.path)).toEqual(["", "src", "src/drv"]);
  expect(openDirectories(folders, ["p/root/", "p/root/src/drv"]).map((d) => d.path)).toEqual([""]);
  expect(openDirectories(folders, ["p/root/src"])).toEqual([]);
  // a folder whose id only starts with the same letters is another folder
  expect(openDirectories(folders, ["p/root2/", "q/root/"])).toEqual([]);
});

test("open levels are nested, closed ones are left out", () => {
  const levels = {
    "p/root/": list("", [entry("src", "directory"), entry("lib", "directory"), entry("main.c")]),
    "p/root/src": list("src", [entry("src/a.c")]),
  };
  const r = rows(["p/root/", "p/root/src"], levels);
  expect(seen(r)).toEqual(["p", " src", "  a.c", " lib", " main.c"]);
  expect(r[1]).toMatchObject({ kind: "directory", open: true, parent: "p/root/", position: 1, siblings: 3 });
  expect(r[2]).toMatchObject({ kind: "file", parent: "p/root/src", key: "p/root/src/a.c", position: 1, siblings: 1 });
  expect(seen(rows([], levels))).toEqual(["p"]);
});

test("hidden entries are shown only when asked for, and faint", () => {
  const levels = { "p/root/": list("", [entry("build", "directory", { hidden: true }), entry("a.c")]) };
  expect(seen(rows(["p/root/"], levels))).toEqual(["p", " a.c"]);
  const all = rows(["p/root/"], levels, true);
  expect(seen(all)).toEqual(["p", " build", " a.c"]);
  expect(all.map((r) => r.faint)).toEqual([false, true, false]);
  expect(all[2]).toMatchObject({ position: 2, siblings: 2 });
});

test("a level that is loading, failed, empty or cut says so", () => {
  const one = (level: TreeLevel) => seen(rows(["p/root/"], { "p/root/": level })).slice(1);
  expect(one({ data: undefined, error: null })).toEqual([" Loading..."]);
  expect(one(list("", []))).toEqual([" Empty"]);
  expect(one(list("", [entry("build", "directory", { hidden: true })]))).toEqual([" Only hidden entries"]);
  expect(one(list("", [entry("a.c")], true))).toEqual([" a.c", " There are more files here. Find them by name with Ctrl+P."]);
  // a list that was read before the failure must not look current
  const error = new ApiError(404, { code: "not_found", message: "This folder does not exist.", details: [], request_id: "r", retryable: false });
  expect(one({ ...list("", [entry("a.c")]), error })).toEqual([" This folder does not exist."]);
});
