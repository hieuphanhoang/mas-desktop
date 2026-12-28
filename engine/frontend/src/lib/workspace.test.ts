import { renderHook } from "@testing-library/react";
import { mockFetch } from "../test/mockApi";
import { P_ROOT, remembered, startWorkspace, tabFor } from "../test/workspaceApi";
import { addFolder, folderNames, openTab, removeFolder, removeTabs, restartWorkspace, setTab, setTreeWidth, showTab, toggleDirectory, useWorkspace, type Workspace } from "./workspace";

const web = { project_id: "p", folder_id: "web", root: "D:/web" };
/** The view as after a restart of the browser. */
const now = () => {
  restartWorkspace();
  const { result, unmount } = renderHook(() => useWorkspace());
  unmount();
  return result.current;
};
beforeEach(() => startWorkspace());

test("folders, tabs and how they are shown are remembered, never any text", () => {
  addFolder(P_ROOT);
  addFolder(P_ROOT);
  addFolder(web);
  openTab(tabFor("README.md"));
  openTab(tabFor("src/a.c"));
  setTab("p/root/README.md", { view: "side", encoding: "windows-1252" });
  toggleDirectory("p/root/src");
  setTreeWidth(333);
  expect(now()).toEqual({
    folders: [P_ROOT, web],
    tabs: [tabFor("README.md", { view: "side", encoding: "windows-1252" }), tabFor("src/a.c")],
    active: "p/root/src/a.c",
    expanded: ["p/root/", "p/web/", "p/root/src"],
    treeWidth: 333, showHidden: false,
  });
  setTab("p/root/README.md", { encoding: undefined });
  expect(remembered().tabs?.[0]).toEqual(tabFor("README.md", { view: "side" }));
});

test("opening a file twice shows the tab it already has", () => {
  addFolder(P_ROOT);
  openTab(tabFor("a.c", { view: "side" }));
  openTab(tabFor("b.c"));
  openTab(tabFor("a.c"));
  expect(now()).toMatchObject({ tabs: [tabFor("a.c"), tabFor("b.c")], active: "p/root/a.c" });
});

test("closing the tab in front shows its right neighbour, else the left one", () => {
  addFolder(P_ROOT);
  for (const p of ["a", "b", "c", "d"]) openTab(tabFor(p));
  showTab("p/root/b");
  removeTabs(["p/root/b"]);
  expect(now().active).toBe("p/root/c");
  removeTabs(["p/root/a"]);
  expect(now().active).toBe("p/root/c");
  removeTabs(["p/root/c", "p/root/d"]);
  expect(now()).toMatchObject({ tabs: [], active: null });
});

test("closing a folder closes its tabs and forgets its open directories", () => {
  addFolder(P_ROOT);
  addFolder(web);
  openTab({ ...tabFor("index.html"), folder_id: "web" });
  openTab(tabFor("a.c"));
  toggleDirectory("p/root/src");
  removeFolder(P_ROOT);
  expect(now()).toMatchObject({ folders: [web], active: "p/web/index.html", expanded: ["p/web/"] });
});

test.each([
  ["broken text", "{"],
  ["another type", "[1, 2]"],
  ["wrong values", JSON.stringify({ folders: [null, { root: 1 }], tabs: [{ path: "a" }], active: 5, expanded: "x", treeWidth: "wide", showHidden: "yes" })],
])("a stored view with %s does not break the page", (_, stored) => {
  localStorage.setItem("mas.workspace.v1", stored);
  expect(now()).toEqual({ folders: [], tabs: [], active: null, expanded: [], treeWidth: 280, showHidden: false });
});

test("a stored tab without its folder is dropped, and another one comes forward", () => {
  const stored: Partial<Workspace> = { folders: [P_ROOT], tabs: [tabFor("a.c"), { ...tabFor("x"), project_id: "gone" }], active: "gone/root/x" };
  startWorkspace(stored);
  expect(now()).toMatchObject({ tabs: [tabFor("a.c")], active: "p/root/a.c" });
});

test("folders with the same name also show where they are", () => {
  const at = (folder_id: string, root: string) => ({ project_id: "p", folder_id, root });
  expect([...folderNames([at("a", "D:/one/app"), at("b", "D:/two/app"), at("c", "D:/web/"), at("d", "D:/")]).values()]).toEqual(["app (D:/one)", "app (D:/two)", "web", "D:/"]);
});

test("a view counts only for the database it was made with", async () => {
  const seen = async (database_id: string) => {
    vi.resetModules(); // as after a start of the app
    mockFetch({ "GET /api/v1/session": () => ({ csrf_token: "t", expires_at: "2999-01-01T00:00:00Z", database_id }) });
    const { useWorkspace: view, addFolder: add, setTreeWidth: width } = await import("./workspace");
    const chat = await import("../components/workspace/chat/chatState");
    await (await import("../api/client")).ensureSession();
    const { result, unmount } = renderHook(() => ({ folders: view().folders, treeWidth: view().treeWidth, at: chat.useChatView().at }));
    unmount();
    return { ...result.current, add, width, showInPane: chat.showInPane };
  };
  const first = await seen("one");
  first.add(P_ROOT);
  first.width(333);
  first.showInPane(P_ROOT, "c1");
  expect(await seen("one")).toMatchObject({ folders: [P_ROOT], treeWidth: 333, at: { "p/root": "c1" } });
  expect(await seen("two")).toMatchObject({ folders: [], treeWidth: 333, at: {} });
  expect(await seen("one")).toMatchObject({ folders: [] });
  vi.unstubAllGlobals();
});
