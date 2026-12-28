import { undo } from "@codemirror/commands";
import { EditorView } from "@codemirror/view";
import type { SaveDocumentRequest } from "../api/types";
import { fail, mockFetch, reply } from "../test/mockApi";
import { appRoutes, digestOf, documentOf, folderRoutes, type DiskFile } from "../test/workspaceApi";
import { OpenFile, closeFile, fileOf, isChanged, isGone, isUnsaved } from "./openFile";

const ref = { project_id: "p", folder_id: "root", path: "src/main.c" };
const DOCUMENT = "/api/v1/projects/p/folders/root/files/document";

async function opened(disk: Record<string, DiskFile>, routes: Parameters<typeof mockFetch>[0] = {}) {
  const calls = mockFetch({ ...appRoutes(), ...folderRoutes(disk), ...routes });
  const file = new OpenFile(ref);
  await file.open();
  const saves = () => calls.filter((c) => c.method === "PUT").map((c) => ({ ifMatch: c.headers.get("If-Match"), ...(c.body as SaveDocumentRequest) }));
  return { file, calls, saves };
}
const type = (file: OpenFile, from: number, insert: string, to = from) =>
  file.view!.dispatch({ changes: { from, to, insert }, userEvent: "input.type" });

test("a save sends the whole text with untouched line endings, and the digest of the version it is based on", async () => {
  const disk = { "src/main.c": { content: "int a;\r\nint b;\nint c;\r\n" } };
  const { file, saves } = await opened(disk);
  expect(file.get()).toMatchObject({ dirty: false, doc: { encoding: "utf-8", line_endings: "mixed" } });
  type(file, 0, "// top\n");
  expect(file.get().dirty).toBe(true);
  const before = digestOf("int a;\r\nint b;\nint c;\r\n");
  expect(await file.save()).toBe(true);
  expect(saves()).toEqual([{ ifMatch: `"${before}"`, content: "// top\r\nint a;\r\nint b;\nint c;\r\n", encoding: "utf-8", encoding_chosen: false }]);
  expect(file.get()).toMatchObject({ dirty: false, saving: false, doc: { digest: digestOf(disk["src/main.c"].content) } });
  // the next save starts from the version just written
  type(file, 0, "x");
  await file.save();
  expect(saves()[1]).toMatchObject({ ifMatch: `"${digestOf("// top\r\nint a;\r\nint b;\nint c;\r\n")}"`, content: "x// top\r\nint a;\r\nint b;\nint c;\r\n" });
});

test("nothing is written when nothing was edited, or when every edit was undone", async () => {
  const { file, saves } = await opened({ "src/main.c": { content: "a\r\nb\n" } });
  await file.save();
  type(file, 0, "x");
  undo(file.view!);
  expect(file.get().dirty).toBe(false);
  await file.save();
  expect(saves()).toEqual([]);
});

test("what is typed while a save runs stays unsaved, and a second Ctrl+S saves it too", async () => {
  const disk = { "src/main.c": { content: "a\n" } };
  const routes = folderRoutes(disk);
  let answer = () => {};
  const { file, saves } = await opened(disk, {
    [`PUT ${DOCUMENT}`]: async (url, init) => { await new Promise<void>((done) => { answer = done; }); return routes[`PUT ${DOCUMENT}`](url, init); },
  });
  type(file, 0, "1");
  const first = file.save();
  await vi.waitFor(() => expect(saves()).toHaveLength(1));
  type(file, 1, "2");
  const second = file.save();
  answer();
  expect(await first).toBe(true);
  await vi.waitFor(() => expect(saves()).toHaveLength(2));
  answer();
  expect(await second).toBe(true);
  expect(saves().map((s) => s.content)).toEqual(["1a\n", "12a\n"]);
  expect(saves()[1].ifMatch).toBe(`"${digestOf("1a\n")}"`);
  expect(file.get().dirty).toBe(false);
});

test("a file changed on disk is never overwritten: both versions are kept until the Owner chooses", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\nb\n" } };
  const { file, saves } = await opened(disk);
  type(file, 0, "mine ");
  disk["src/main.c"].content = "a\nb\ntheirs\n";
  expect(await file.save()).toBe(false);
  expect(disk["src/main.c"].content).toBe("a\nb\ntheirs\n");
  expect(file.text()).toBe("mine a\nb\n");
  const { compare } = file.get();
  expect(compare?.content).toBe("a\nb\ntheirs\n");

  file.keepEditing();
  expect(file.get()).toMatchObject({ compare: null, dirty: true });
  expect(isChanged(file.get())).toBe(true);

  expect(await file.save(compare!)).toBe(true);
  expect(saves()[1].ifMatch).toBe(`"${digestOf("a\nb\ntheirs\n")}"`);
  expect(disk["src/main.c"].content).toBe("mine a\nb\n");
  expect(isChanged(file.get())).toBe(false);
});

test("taking the version on disk is one edit that Undo brings back", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\r\nb\r\n" } };
  const { file, saves } = await opened(disk);
  type(file, 0, "mine ");
  disk["src/main.c"].content = "a\r\nB!\r\n";
  await file.compare();
  file.take(file.get().compare!);
  expect(file.text()).toBe("a\nB!\n");
  expect(file.get()).toMatchObject({ dirty: false, compare: null });
  undo(file.view!);
  expect(file.text()).toBe("mine a\nb\n");
  expect(file.get().dirty).toBe(true);
  // now based on the version on disk, so this save is the Owner's decision to go back
  await file.save();
  expect(saves()).toMatchObject([{ ifMatch: `"${digestOf("a\r\nB!\r\n")}"`, content: "mine a\r\nb\r\n" }]);
});

test("reload takes the new version, and a later Undo removes only the Owner's own edit", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\nb\nc\n" } };
  const { file } = await opened(disk);
  type(file, 0, "mine ");
  await file.save();
  disk["src/main.c"].content = "mine a\nb\nc by Fable\n";
  await file.reload();
  expect(file.text()).toBe("mine a\nb\nc by Fable\n");
  expect(file.get().dirty).toBe(false);
  undo(file.view!);
  expect(file.text()).toBe("a\nb\nc by Fable\n");
});

test("a file can lose its text, and get one again", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\n" } };
  const { file } = await opened(disk);
  disk["src/main.c"] = { content: null };
  await file.reload();
  expect(file.view).toBeNull();
  expect(file.get().doc?.kind).toBe("binary");
  disk["src/main.c"] = { content: "b\n" };
  await file.reload();
  expect(file.text()).toBe("b\n");
  type(file, 0, "x");
  expect(await file.save()).toBe(true);
  expect(disk["src/main.c"].content).toBe("xb\n");
});

test("a reload that finds unsaved edits shows both versions instead", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\n" } };
  const { file } = await opened(disk);
  disk["src/main.c"].content = "b\n";
  const reload = file.reload();
  type(file, 0, "x");
  await reload;
  expect(file.text()).toBe("xa\n");
  expect(file.get().compare?.content).toBe("b\n");
});

test("what is typed while the file is read with another encoding stays, with its Undo", async () => {
  const { file } = await opened({ "src/main.c": { content: "a\n" } });
  const edited = vi.fn();
  const again = file.open("windows-1252", edited);
  type(file, 0, "x");
  expect(await again).toBe(false);
  expect(edited).toHaveBeenCalledOnce();
  expect(file.text()).toBe("xa\n");
  expect(file.get()).toMatchObject({ dirty: true, doc: { encoding: "utf-8" } });
  undo(file.view!);
  expect(file.text()).toBe("a\n");
  expect(await file.open("windows-1252", edited)).toBe(true);
  expect(file.get().doc?.encoding).toBe("windows-1252");
  expect(edited).toHaveBeenCalledOnce();
});

test("the same text on disk needs no choice", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\n" } };
  const { file } = await opened(disk);
  type(file, 0, "x");
  disk["src/main.c"].content = "xa\n";
  expect(await file.save()).toBe(true);
  expect(file.get()).toMatchObject({ dirty: false, compare: null });
});

test("an answer about the file that is older than the last save is ignored", async () => {
  const { file } = await opened({ "src/main.c": { content: "a\n" } });
  const askedAt = performance.now();
  type(file, 0, "x");
  await file.save();
  file.seen({ path: ref.path, exists: true, digest: digestOf("a\n"), writers: [] }, askedAt);
  expect(isChanged(file.get())).toBe(false);
  file.seen({ path: ref.path, exists: true, digest: digestOf("other\n"), writers: [] }, performance.now());
  expect(isChanged(file.get())).toBe(true);
  file.seen({ path: ref.path, exists: false, digest: null, writers: [] }, performance.now());
  expect(isGone(file.get())).toBe(true);
});

test("a file that cannot be read for a moment is not called changed", async () => {
  const { file } = await opened({ "src/main.c": { content: "a\n" } });
  const writers = [{ project_id: "p", agent_id: "fable", agent_name: "Fable", state: "running" as const }];
  file.seen({ path: ref.path, exists: true, digest: null, writers }, performance.now());
  expect(isChanged(file.get())).toBe(false);
  expect(file.get().disk).toEqual({ exists: true, digest: digestOf("a\n"), writers });
});

test("only several checks in a row without an answer are said, until the version is known again", async () => {
  const { file } = await opened({ "src/main.c": { content: "a\n" } });
  const check = (digest: string | null) => {
    file.seen({ path: ref.path, exists: true, digest, writers: [] }, performance.now());
    return file.get().unsure;
  };
  const known = digestOf("a\n");
  expect([null, null, known, null, null, null, null, known].map(check)).toEqual([false, false, false, false, false, true, true, false]);
  [null, null, null].forEach(check);
  type(file, 0, "x");
  expect(await file.save()).toBe(true);
  expect(file.get().unsure).toBe(false);
  expect(check(null)).toBe(false);
});

test("a save of a deleted file, a busy file or without an answer keeps the text", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\n" } };
  let answer: () => unknown = () => fail(409, "file_busy", "Another program holds the file open.");
  const { file } = await opened(disk, { [`PUT ${DOCUMENT}`]: () => answer() });
  type(file, 0, "x");
  expect(await file.save()).toBe(false);
  expect(file.get()).toMatchObject({ dirty: true, saving: false, compare: null, problem: { of: "save", error: { status: 409 } } });
  answer = () => { throw new TypeError("Failed to fetch"); };
  expect(await file.save()).toBe(false);
  expect(file.get().problem?.error).toBeInstanceOf(TypeError);
  answer = () => fail(404, "not_found");
  expect(await file.save()).toBe(false);
  expect(isGone(file.get())).toBe(true);
  expect(file.text()).toBe("xa\n");
});

test("another encoding starts the text over and is used for the next save", async () => {
  const { file, saves, calls } = await opened({ "src/main.c": { content: "caf\u00e9\n", encoding: "windows-1252", encoding_source: "guessed", read_only_reason: "encoding_uncertain" } });
  expect(file.view!.state.readOnly).toBe(true);
  expect(await file.open("windows-1250")).toBe(true);
  expect(calls[calls.length - 1].url.searchParams.get("encoding")).toBe("windows-1250");
  expect(file.view!.state.readOnly).toBe(false);
  type(file, 0, "x");
  await file.save();
  expect(saves()).toMatchObject([{ encoding: "windows-1250", encoding_chosen: true }]);
});

test("an encoding the file cannot be read with changes nothing", async () => {
  const disk = { "src/main.c": { content: "a\n" } };
  const routes = folderRoutes(disk);
  const { file } = await opened(disk, {
    [`GET ${DOCUMENT}`]: (url) => (url.searchParams.get("encoding") ? fail(422, "encoding_mismatch", "The file is not UTF-16.") : routes[`GET ${DOCUMENT}`](url)),
  });
  type(file, 0, "x");
  expect(await file.open("utf-16-le")).toBe(false);
  expect(file.text()).toBe("xa\n");
  expect(file.get()).toMatchObject({ dirty: true, doc: { encoding: "utf-8" }, problem: { of: "read", error: { status: 422 } } });
});

test("a new version that no longer fits the chosen encoding is read as what it is now", async () => {
  const disk: Record<string, DiskFile> = { "src/main.c": { content: "a\n", encoding: "shift_jis", encoding_source: "guessed", read_only_reason: "encoding_uncertain" } };
  const routes = folderRoutes(disk);
  const { file, saves } = await opened(disk, {
    [`GET ${DOCUMENT}`]: (url) => (url.searchParams.get("encoding") === "shift_jis" && disk["src/main.c"].encoding === "utf-8" ? fail(422, "encoding_mismatch") : routes[`GET ${DOCUMENT}`](url)),
  });
  await file.open("shift_jis");
  type(file, 0, "x");
  disk["src/main.c"] = { content: "by Fable\n", encoding: "utf-8" };
  await file.compare();
  expect(file.get()).toMatchObject({ problem: null, compare: { content: "by Fable\n", encoding: "utf-8", encoding_source: "detected" } });
  await file.save(file.get().compare!);
  expect(saves()).toMatchObject([{ content: "xa\n", encoding: "utf-8", encoding_chosen: false }]);
});

test("saved over a newer version, the file keeps the encoding it has now", async () => {
  const { file, saves } = await opened({ "src/main.c": { content: "a\n", encoding: "windows-1252" } });
  type(file, 0, "x");
  await file.save(documentOf(ref.path, { content: "a\n", encoding: "utf-8" }));
  expect(saves()[0].encoding).toBe("utf-8");
  expect(file.get().doc?.encoding).toBe("utf-8");
});

test("goTo selects one character, and stays inside the text", async () => {
  const { file } = await opened({ "src/main.c": { content: "one\r\nx\u{1F600}\u20acy" } });
  const at = (line: number, column: number) => {
    file.goTo(line, column);
    const { from, to } = file.view!.state.selection.main;
    return file.view!.state.sliceDoc(from, to);
  };
  expect([at(2, 2), at(2, 4), at(2, 99), at(9, 1), at(0, 0)]).toEqual(["\u{1F600}", "\u20ac", "", "x", "o"]);
});

test("leaving the page is stopped only while something is unsaved", async () => {
  mockFetch({ ...appRoutes(), ...folderRoutes({ "src/main.c": { content: "a\n" } }) });
  const leave = () => { const e = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; };
  const file = fileOf(ref), key = "p/root/src/main.c";
  await file.open();
  expect(leave()).toBe(false);
  type(file, 0, "x");
  expect(isUnsaved(key)).toBe(true);
  expect(leave()).toBe(true);
  closeFile(key);
  expect(leave()).toBe(false);
  expect(EditorView.findFromDOM(document.body)).toBeNull();
});

test("the server's version of a 409 without a body it can use is only an error", async () => {
  const { file } = await opened({ "src/main.c": { content: "a\n" } }, { [`PUT ${DOCUMENT}`]: () => reply(409, null) });
  type(file, 0, "x");
  expect(await file.save()).toBe(false);
  expect(file.get()).toMatchObject({ dirty: true, compare: null, problem: { error: { status: 409 } } });
});
