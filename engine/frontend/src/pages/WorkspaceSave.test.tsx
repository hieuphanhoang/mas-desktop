// Editing and saving in the Workspace: nothing the Owner typed, and nothing an agent wrote, is lost silently.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { undo } from "@codemirror/commands";
import { EditorView } from "@codemirror/view";
import { resetSession } from "../api/client";
import type { FileWriter, SaveDocumentRequest } from "../api/types";
import { Wrap, fail, mockFetch, reply, type Handler } from "../test/mockApi";
import { P_ROOT, appRoutes, digestOf, folderRoutes, remembered, startWorkspace, tabFor, type DiskFile } from "../test/workspaceApi";
import type { OpenTab } from "../lib/workspace";
import { WorkspacePage } from "./WorkspacePage";

beforeEach(() => { resetSession(); startWorkspace(); });
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); Reflect.deleteProperty(navigator, "clipboard"); });

const DOCUMENT = "/api/v1/projects/p/folders/root/files/document";
const STATE = "GET /api/v1/projects/p/folders/root/files/state";
type Disk = Record<string, DiskFile>;

const page = () => <Wrap path="/workspace" route="/workspace"><WorkspacePage /></Wrap>;
function show(disk: Disk, { tabs = Object.keys(disk).map((p) => tabFor(p)) as OpenTab[], routes = {} as Record<string, Handler>, writers = {} as Record<string, FileWriter[]> } = {}) {
  startWorkspace({ folders: [P_ROOT], tabs, active: `p/root/${tabs[0].path}` });
  const calls = mockFetch({ ...appRoutes(), ...folderRoutes(disk, { writers }), ...routes });
  const view = render(page());
  const saves = () => calls.filter((c) => c.method === "PUT").map((c) => ({ ifMatch: c.headers.get("If-Match"), content: (c.body as SaveDocumentRequest).content }));
  return { ...view, calls, saves };
}

const tab = (name: string) => screen.getByRole("tab", { name });
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const ctrl = (key: string, target: Element | Window = window) => fireEvent.keyDown(target, { key, ctrlKey: true });
/** The text field with this name, as CodeMirror's view. */
const text = async (label: string) => EditorView.findFromDOM(await screen.findByRole("textbox", { name: label }))!;
const type = (view: EditorView, insert: string, from = 0) => act(() => view.dispatch({ changes: { from, insert } }));
/** Lets the page ask at once whether files changed, as when the window comes to the front. */
const look = () => act(() => { window.dispatchEvent(new Event("visibilitychange")); });
const choices = () => screen.findByRole("region", { name: "Compare versions" });

describe("saving", () => {
  test("Ctrl+S or the button writes the text, over the version it is based on, with its line endings", async () => {
    const disk: Disk = { "a.c": { content: "one\r\ntwo\nthree\r\n" } };
    const { saves } = show(disk);
    const view = await text("a.c");
    expect(button("Save")).toBeDisabled();
    type(view, "zero\n");
    expect(tab("a.c, unsaved")).toBeInTheDocument();
    ctrl("s", view.contentDOM);
    await waitFor(() => expect(tab("a.c")).toBeInTheDocument());
    expect(disk["a.c"].content).toBe("zero\r\none\r\ntwo\nthree\r\n");
    type(view, "x");
    click("Save");
    await waitFor(() => expect(tab("a.c")).toBeInTheDocument());
    expect(saves()).toEqual([
      { ifMatch: `"${digestOf("one\r\ntwo\nthree\r\n")}"`, content: "zero\r\none\r\ntwo\nthree\r\n" },
      { ifMatch: `"${digestOf("zero\r\none\r\ntwo\nthree\r\n")}"`, content: "xzero\r\none\r\ntwo\nthree\r\n" },
    ]);
    expect(button("Save")).toBeDisabled();
  });

  test("Ctrl+S works from the preview and the tree too, and writes nothing when nothing was edited", async () => {
    const disk: Disk = { "README.md": { content: "# A\n" } };
    const { saves } = show(disk, { tabs: [tabFor("README.md", { view: "side" })] });
    ctrl("s");
    const view = await text("README.md");
    ctrl("s");
    type(view, "x");
    click("Preview");
    ctrl("s", screen.getByRole("tree"));
    await waitFor(() => expect(disk["README.md"].content).toBe("x# A\n"));
    expect(saves()).toHaveLength(1);
  });

  test("a file that is held open by another program can be tried again", async () => {
    const disk: Disk = { "a.c": { content: "a\n" } };
    let busy = true;
    const routes = folderRoutes(disk);
    show(disk, { routes: { [`PUT ${DOCUMENT}`]: (url, init) => (busy ? fail(409, "file_busy") : routes[`PUT ${DOCUMENT}`](url, init)) } });
    type(await text("a.c"), "x");
    ctrl("s");
    expect(await screen.findByText("Not saved: another program is holding this file open.")).toBeInTheDocument();
    expect(tab("a.c, unsaved")).toBeInTheDocument();
    busy = false;
    click("Try again");
    await waitFor(() => expect(disk["a.c"].content).toBe("xa\n"));
    expect(screen.queryByText(/Not saved/)).toBeNull();
  });

  test("characters the encoding does not have are listed; a click shows the place, also from the preview", async () => {
    const details = [{ location: "1:7", code: "unencodable", message: "\u20ac" }, { location: "line 3, column 2", code: "unencodable", message: "\u0151" }];
    const error = { code: "unencodable_text", message: "no", details, request_id: "r", retryable: false };
    show({ "a.md": { content: "Price \u20ac\n\n\u0151\u0151\n", encoding: "windows-1252" } }, { routes: { [`PUT ${DOCUMENT}`]: () => reply(422, error) }, tabs: [tabFor("a.md", { view: "side" })] });
    const view = await text("a.md");
    type(view, "\n", view.state.doc.length);
    click("Preview");
    ctrl("s");
    expect(await screen.findByText(/Western European \(Windows-1252\) has no code for some characters/)).toBeInTheDocument();
    click("Line 3, column 2");
    expect(view.state.sliceDoc(view.state.selection.main.from, view.state.selection.main.to)).toBe("\u0151");
    expect(view.state.doc.lineAt(view.state.selection.main.from).number).toBe(3);
    expect(view.dom.isConnected).toBe(true);
    click("Line 1, column 7");
    expect(view.state.selection.main.from).toBe(6);
    click("Dismiss");
    expect(screen.queryByText(/has no code/)).toBeNull();
  });

  test("a file that is gone keeps its text in the tab, to copy", async () => {
    const disk: Disk = { "a.c": { content: "a\n" } };
    show(disk);
    type(await text("a.c"), "mine ");
    delete disk["a.c"];
    ctrl("s");
    expect(await screen.findByText(/no longer on disk\. Its text is still here/)).toBeInTheDocument();
    expect(tab("a.c, unsaved, no longer on disk")).toBeInTheDocument();
    expect(button("Save")).toBeDisabled();
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    click("Copy the text");
    await screen.findByRole("button", { name: "Copied" });
    expect(writeText).toHaveBeenCalledWith("mine a\n");
    type(await text("a.c"), "more ");
    expect(button("Copy the text")).toBeInTheDocument();
  });

  test("where the page may not use the clipboard, a plain copy command is used", async () => {
    const disk: Disk = { "a.c": { content: "a\n" } };
    show(disk);
    await text("a.c");
    delete disk["a.c"];
    look();
    await screen.findByText(/no longer on disk/);
    let copied = "";
    document.execCommand = vi.fn(() => { copied = document.querySelector<HTMLTextAreaElement>("body > textarea")!.value; return true; });
    try {
      button("Copy the text").focus();
      click("Copy the text");
      expect(await screen.findByRole("button", { name: "Copied" })).toHaveFocus();
      expect(copied).toBe("a\n");
      expect(document.querySelector("body > textarea")).toBeNull();
    } finally {
      Reflect.deleteProperty(document, "execCommand");
    }
  });

  test("any other error is shown with its reason, and the text stays unsaved", async () => {
    const disk: Disk = { "a.c": { content: "a\n" } };
    show(disk, { routes: { [`PUT ${DOCUMENT}`]: () => fail(403, "protected_path", "This path is protected.") } });
    type(await text("a.c"), "x");
    ctrl("s");
    expect(await screen.findByText(/This path is protected\./)).toBeInTheDocument();
    expect(screen.getByText("Not saved.")).toBeInTheDocument();
    expect(tab("a.c, unsaved")).toBeInTheDocument();
    click("Dismiss");
    expect(screen.queryByRole("alert")).toBeNull();
    // once the file is gone, why it was not saved no longer matters
    ctrl("s");
    await screen.findByText("Not saved.");
    delete disk["a.c"];
    look();
    await screen.findByText(/no longer on disk/);
    expect(screen.queryByText("Not saved.")).toBeNull();
  });
});

describe("a file that changes on disk", () => {
  test("is noticed within two seconds, and read again only when the Owner says so", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const disk: Disk = { "a.c": { content: "a\n" } };
    show(disk);
    const view = await text("a.c");
    disk["a.c"].content = "b\n";
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText("Changed on disk since you opened it.")).toBeInTheDocument();
    expect(tab("a.c, changed on disk")).toBeInTheDocument();
    expect(view.state.doc.toString()).toBe("a\n");
    click("Reload");
    await waitFor(() => expect(view.state.doc.toString()).toBe("b\n"));
    expect(screen.queryByText(/Changed on disk/)).toBeNull();
  });

  /** Opens a.c, edits it, lets another program change it, and compares. */
  async function conflict() {
    const disk: Disk = { "a.c": { content: "one\ntwo\n" } };
    const shown = show(disk);
    type(await text("a.c"), "mine\n");
    disk["a.c"].content = "one\ntwo\ntheirs\n";
    look();
    expect(await screen.findByText(/Your unsaved edits are still here/)).toBeInTheDocument();
    expect(tab("a.c, unsaved, changed on disk")).toBeInTheDocument();
    click("Compare");
    await choices();
    return { disk, ...shown };
  }

  test("both versions are shown; saving mine over it is the Owner's choice", async () => {
    const { disk, saves } = await conflict();
    const theirs = await text("Version on disk"), mine = await text("Your version");
    expect(theirs.state.doc.toString()).toBe("one\ntwo\ntheirs\n");
    expect(theirs.state.readOnly).toBe(true);
    expect(mine.state.doc.toString()).toBe("mine\none\ntwo\n");
    // Ctrl+S does not choose for the Owner
    ctrl("s");
    expect(saves()).toEqual([]);
    type(mine, "more ");
    click("Save my version over it");
    await waitFor(() => expect(screen.queryByRole("region", { name: "Compare versions" })).toBeNull());
    expect(saves()).toEqual([{ ifMatch: `"${digestOf("one\ntwo\ntheirs\n")}"`, content: "more mine\none\ntwo\n" }]);
    expect(disk["a.c"].content).toBe("more mine\none\ntwo\n");
    const view = await text("a.c");
    expect(view.state.doc.toString()).toBe("more mine\none\ntwo\n");
    await waitFor(() => expect(view.hasFocus).toBe(true));
    expect(tab("a.c")).toBeInTheDocument();
  });

  test("taking the version on disk can be undone", async () => {
    await conflict();
    click("Take the version on disk");
    const view = await text("a.c");
    expect(view.state.doc.toString()).toBe("one\ntwo\ntheirs\n");
    expect(tab("a.c")).toBeInTheDocument();
    act(() => void undo(view));
    expect(view.state.doc.toString()).toBe("mine\none\ntwo\n");
    expect(tab("a.c, unsaved")).toBeInTheDocument();
  });

  test("editing can go on, and the question stays open", async () => {
    const { saves } = await conflict();
    type(await text("Your version"), "1");
    click("Keep editing");
    expect((await text("a.c")).state.doc.toString()).toBe("1mine\none\ntwo\n");
    expect(button("Compare")).toBeInTheDocument();
    // a save finds the newer version again
    ctrl("s");
    await choices();
    expect(saves()).toHaveLength(1);
  });

  test("one change can be copied from the disk into the own version, with the mouse or a key", async () => {
    await conflict();
    const arrows = async (n: number) => { // they are drawn a moment after the texts
      await waitFor(() => expect(screen.getAllByRole("button", { name: "Copy this change into your version" })).toHaveLength(n));
      return screen.getAllByRole("button", { name: "Copy this change into your version" });
    };
    fireEvent.click((await arrows(2))[1], { detail: 0 }); // Enter
    expect((await text("Your version")).state.doc.toString()).toBe("mine\none\ntwo\ntheirs\n");
    fireEvent.mouseDown((await arrows(1))[0]);
    expect((await text("Your version")).state.doc.toString()).toBe("one\ntwo\ntheirs\n");
  });

  test("a third version can be shown, and the own text stays", async () => {
    const { disk } = await conflict();
    disk["a.c"].content = "four\n";
    look();
    fireEvent.click(await screen.findByRole("button", { name: "It changed again: show the newest" }));
    await waitFor(async () => expect((await text("Version on disk")).state.doc.toString()).toBe("four\n"));
    expect((await text("Your version")).state.doc.toString()).toBe("mine\none\ntwo\n");
    expect(screen.queryByRole("button", { name: /changed again/ })).toBeNull();
  });

  test("a save over it that does not work can be tried again, or leads to the place in the text", async () => {
    let answer: (() => Response) | null = () => fail(409, "file_busy");
    const disk: Disk = { "a.c": { content: "a\n" } }, routes = folderRoutes(disk);
    const { saves } = show(disk, { routes: { [`PUT ${DOCUMENT}`]: (url, init) => answer?.() ?? routes[`PUT ${DOCUMENT}`](url, init) } });
    type(await text("a.c"), "x");
    disk["a.c"].content = "theirs\n";
    look();
    fireEvent.click(await screen.findByRole("button", { name: "Compare" }));
    await choices();
    click("Save my version over it");
    await screen.findByText(/another program is holding this file open/);
    answer = () => reply(422, { code: "unencodable_text", message: "no", details: [{ location: "1:2", code: "unencodable_text", message: "a" }], request_id: "r", retryable: false });
    click("Try again");
    fireEvent.click(await screen.findByRole("button", { name: "Line 1, column 2" }));
    expect(screen.queryByRole("region", { name: "Compare versions" })).toBeNull();
    const view = await text("a.c");
    expect([view.state.selection.main.from, view.state.selection.main.to]).toEqual([1, 2]);
    expect(view.hasFocus).toBe(true);
    answer = null;
    click("Compare");
    await choices();
    click("Save my version over it");
    await waitFor(() => expect(disk["a.c"].content).toBe("xa\n"));
    expect(new Set(saves().map((s) => s.ifMatch))).toEqual(new Set([`"${digestOf("theirs\n")}"`]));
  });

  test("a guessed encoding must be settled before saving over it", async () => {
    const disk: Disk = { "a.c": { content: "a\n" } };
    const { calls } = show(disk);
    type(await text("a.c"), "x");
    disk["a.c"] = { content: "\u7532\n", encoding: "shift_jis", encoding_source: "guessed", read_only_reason: "encoding_uncertain" };
    ctrl("s");
    await choices();
    expect(button("Save my version over it")).toBeDisabled();
    click("Keep Japanese (Shift_JIS)");
    await waitFor(() => expect(button("Save my version over it")).toBeEnabled());
    click("Save my version over it");
    await waitFor(() => expect(disk["a.c"].content).toBe("xa\n"));
    expect(calls.filter((c) => c.method === "PUT")[1].body).toEqual({ content: "xa\n", encoding: "shift_jis", encoding_chosen: true });
    expect(remembered().tabs).toEqual([tabFor("a.c", { encoding: "shift_jis" })]);
  });

  test("when it is no longer text, only the own text can be kept", async () => {
    const disk: Disk = { "a.c": { content: "a\n" } };
    show(disk);
    type(await text("a.c"), "x");
    disk["a.c"] = { content: null };
    ctrl("s");
    expect(await screen.findByText(/is now a binary file/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Save my version|Take the version/ })).toBeNull();
    click("Keep editing");
    expect((await text("a.c")).state.doc.toString()).toBe("xa\n");
  });

  test("an agent that could change it is named, but not for a file that is read-only", async () => {
    const fable: FileWriter = { project_id: "p", agent_id: "fable", agent_name: "Fable", state: "running" };
    const disk: Disk = { "a.c": { content: "a\n" }, "b.c": { content: "b\n", read_only_reason: "protected" } };
    const writers: Record<string, FileWriter[]> = { "b.c": [fable] };
    show(disk, { writers });
    await text("a.c");
    expect(screen.queryByText(/could change this file/)).toBeNull();
    writers["a.c"] = [fable];
    look();
    expect(await screen.findByText("Fable is running and could change this file.")).toBeInTheDocument();
    fireEvent.click(tab("b.c"));
    await text("b.c");
    expect(within(screen.getByRole("tabpanel", { name: "b.c" })).queryByText(/could change this file/)).toBeNull();
  });

  test("the page says when it cannot watch, until it can again", async () => {
    let works = false;
    const disk: Disk = { "a.c": { content: "a\n" } }, routes = folderRoutes(disk);
    show(disk, { routes: { [STATE]: (url) => (works ? routes[STATE](url) : fail(503, "stopping")) } });
    expect(await screen.findByText(/cannot see changes on disk at the moment/)).toBeInTheDocument();
    works = true;
    look();
    await waitFor(() => expect(screen.queryByText(/cannot see changes/)).toBeNull());
  });

  test("only files that were shown are asked about, at most 50 at a time", async () => {
    const names = Array.from({ length: 53 }, (_, i) => `f${i}.bin`);
    const { calls } = show(Object.fromEntries(names.map((n) => [n, { content: null }])));
    const asked = () => calls.filter((c) => `${c.method} ${c.url.pathname}` === STATE).map((c) => c.url.searchParams.getAll("path"));
    await waitFor(() => expect(asked()).toEqual([[names[0]]]));
    names.forEach((n) => fireEvent.click(tab(n)));
    await waitFor(() => expect(asked().at(-1)).toEqual(names.slice(50)));
    expect(asked().filter((p) => p.length >= 50)).toEqual([names.slice(0, 50)]);
  }, 20_000); // 53 editors: slow on a busy PC
});

describe("closing", () => {
  test("a tab with unsaved edits asks; Cancel, Discard and Save do what they say", async () => {
    const disk: Disk = { "a.c": { content: "a\n" }, "b.c": { content: "b\n" } };
    show(disk);
    const view = await text("a.c");
    type(view, "x");
    const ask = () => { click("Close a.c"); return within(screen.getByRole("dialog", { name: "Save your changes to a.c?" })); };
    fireEvent.click(ask().getByRole("button", { name: "Cancel" }));
    expect(tab("a.c, unsaved")).toBeInTheDocument();
    fireEvent(ask().getByRole("button", { name: "Save" }).closest("dialog")!, new Event("cancel", { cancelable: true })); // Escape
    expect(screen.queryByRole("dialog")).toBeNull();
    expect((await text("a.c")).state.doc.toString()).toBe("xa\n");
    fireEvent.click(ask().getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("tab", { name: /a\.c/ })).toBeNull());
    expect(disk["a.c"].content).toBe("xa\n");
    type(await text("b.c"), "y");
    click("Close b.c");
    click("Discard");
    expect(screen.queryByRole("tab")).toBeNull();
    expect(disk["b.c"].content).toBe("b\n");
  });

  test("a folder asks for all its files at once; when one cannot be saved, everything stays and it is shown", async () => {
    const disk: Disk = { "a.c": { content: "a\n" }, "b.c": { content: "b\n" }, "c.c": { content: "c\n" } };
    show(disk);
    type(await text("a.c"), "1");
    fireEvent.click(tab("b.c"));
    type(await text("b.c"), "2");
    fireEvent.click(tab("c.c"));
    await text("c.c");
    disk["b.c"].content = "theirs\n";
    click("Close folder p");
    const ask = within(screen.getByRole("dialog", { name: "Save your changes to 2 files?" }));
    expect(ask.getAllByRole("listitem").map((i) => i.textContent)).toEqual(["a.c", "b.c"]);
    fireEvent.click(ask.getByRole("button", { name: "Save" }));
    await choices();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(remembered()).toMatchObject({ folders: [P_ROOT], active: "p/root/b.c" });
    expect(screen.getAllByRole("tab")).toHaveLength(3);
    expect([disk["a.c"].content, disk["b.c"].content]).toEqual(["1a\n", "theirs\n"]);
    click("Close folder p");
    click("Discard");
    expect(remembered()).toMatchObject({ folders: [], tabs: [] });
    expect(disk["b.c"].content).toBe("theirs\n");
  });
});

test("unsaved text and its undo history survive a visit to another page", async () => {
  const { unmount } = show({ "a.c": { content: "a\n" } });
  type(await text("a.c"), "x");
  unmount();
  const leave = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(leave);
  expect(leave.defaultPrevented).toBe(true);
  render(page());
  const view = await text("a.c");
  expect(view.state.doc.toString()).toBe("xa\n");
  expect(tab("a.c, unsaved")).toBeInTheDocument();
  act(() => void undo(view));
  expect(tab("a.c")).toBeInTheDocument();
});

test("Ctrl+F from a preview shows the source beside it and searches there", async () => {
  show({ "README.md": { content: "# A\n" }, "a.bin": { content: null } });
  await screen.findByRole("heading", { name: "A" });
  expect(ctrl("f")).toBe(false); // the browser's own search stays closed
  expect(await screen.findByRole("textbox", { name: "Find" })).toBeInTheDocument();
  expect(remembered().tabs?.[0]).toEqual(tabFor("README.md", { view: "side" }));
  fireEvent.click(tab("a.bin"));
  await screen.findByText(/This is a binary file/);
  expect(ctrl("f")).toBe(true);
});
