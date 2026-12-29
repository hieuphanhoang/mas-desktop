// The chat pane in the Workspace, over a pretend folder and a pretend model.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { EditorView } from "@codemirror/view";
import type { ChatMessage } from "../../../api/chats";
import { resetSession } from "../../../api/client";
import type { Workspace } from "../../../lib/workspace";
import { WorkspacePage } from "../../../pages/WorkspacePage";
import { Wrap, fail, mockFetch, type Handler } from "../../../test/mockApi";
import { ChatService, P_ROOT, appRoutes, connection, folderRoutes, startWorkspace, tabFor, type DiskFile } from "../../../test/workspaceApi";
import { restartChat, type ChatView } from "./chatState";

const WIDTH = window.innerWidth;
beforeEach(() => { resetSession(); startWorkspace(); restartChat(); window.innerWidth = 1400; });
afterEach(() => { vi.unstubAllGlobals(); window.innerWidth = WIDTH; });

const DISK = (): Record<string, DiskFile> => ({
  "src/main.c": { content: "int a;\nint b;\nint c;\nint d;\n" },
  "inc/uart.h": { content: "#pragma once\nvoid send(void);\n" },
  "README.md": { content: "# Pump\n\nText\n" },
  "firmware.bin": { content: null },
});
const WEB = { project_id: "p", folder_id: "web", root: "D:/web" };
const CHATS = "/api/v1/projects/p/folders/root/chats";

interface Setup { service?: ChatService; workspace?: Partial<Workspace>; view?: Partial<ChatView>; routes?: Record<string, Handler>; disk?: Record<string, DiskFile> }
function show({ service = new ChatService(), workspace = {}, view = { open: true }, routes = {}, disk = DISK() }: Setup = {}) {
  startWorkspace({ folders: [P_ROOT], tabs: [tabFor("src/main.c")], active: "p/root/src/main.c", expanded: ["p/root/"], ...workspace });
  restartChat(view);
  const calls = mockFetch({ ...appRoutes(), ...folderRoutes(disk), ...service.routes(), ...routes });
  const page = render(<Wrap path="/workspace" route="/workspace"><WorkspacePage /></Wrap>);
  const sent = (route: string) => calls.filter((c) => `${c.method} ${c.url.pathname}` === route);
  return { ...page, service, calls, sent, disk };
}
/** A chat that is open already. */
function showChat(messages: Partial<ChatMessage>[] = [], setup: Setup = {}) {
  const service = setup.service ?? new ChatService();
  service.chat({}, messages);
  return show({ ...setup, service, view: { open: true, at: { "p/root": "c1" }, ...setup.view } });
}

const pane = () => screen.getByRole("region", { name: "Chat" });
const question = () => screen.findByRole("textbox", { name: "Question" });
const press = (key: string, target: Element, more = {}) => fireEvent.keyDown(target, { key, ...more });
const type = (target: Element, value: string) => fireEvent.change(target, { target: { value } });
const click = (name: string | RegExp, within_ = screen as Pick<typeof screen, "getByRole">) => fireEvent.click(within_.getByRole("button", { name }));
const chips = () => within(pane()).queryAllByRole("button", { name: /^Remove / }).map((b) => b.getAttribute("aria-label")!.slice(7));
const kept = () => JSON.parse(localStorage.getItem("mas.chat.v1") ?? "{}") as Partial<ChatView>;
const editor = async (name = "main.c") => EditorView.findFromDOM(await waitFor(() => {
  const dom = screen.getByRole("tabpanel", { name: new RegExp(`^${name}`) }).querySelector<HTMLElement>(".cm-editor");
  expect(dom).not.toBeNull();
  return dom!;
}))!;
const select = (view: EditorView, from: number, to: number) => act(() => view.dispatch({ selection: { anchor: from, head: to } }));

describe("the pane", () => {
  test("opens and closes with the button and with Ctrl+J, moves the focus, and is remembered", async () => {
    const service = new ChatService();
    service.chat();
    show({ service, view: { open: false, at: { "p/root": "c1" } } });
    const view = await editor();
    fireEvent.click(screen.getByRole("button", { name: "Chat" }));
    await waitFor(async () => expect(await question()).toHaveFocus());
    expect(kept().open).toBe(true);
    press("j", await question(), { ctrlKey: true });
    expect(screen.queryByRole("region", { name: "Chat" })).toBeNull();
    expect(view.contentDOM).toHaveFocus();
    expect(kept().open).toBe(false);
    press("j", view.contentDOM, { ctrlKey: true });
    await waitFor(async () => expect(await question()).toHaveFocus());
    click("Close the chat");
    expect(screen.queryByRole("region", { name: "Chat" })).toBeNull();
  });

  test("its width is changed with the keys and by dragging, and is remembered", () => {
    show();
    const grip = () => screen.getByRole("separator", { name: "Resize chat" });
    expect(grip()).toHaveAttribute("aria-valuenow", "400");
    press("ArrowLeft", grip());
    expect(kept().width).toBe(440);
    fireEvent(grip(), new MouseEvent("pointerdown", { bubbles: true, clientX: 900 }));
    fireEvent(window, new MouseEvent("pointermove", { clientX: 850 }));
    expect(kept().width).toBe(490);
    fireEvent(window, new MouseEvent("pointermove", { clientX: 1300 }));
    fireEvent(window, new MouseEvent("pointerup"));
    expect(kept().width).toBe(320);
    fireEvent.doubleClick(grip());
    expect(kept().width).toBe(400);
  });

  test("in a narrow window it covers the editor, and opening a file uncovers it", async () => {
    window.innerWidth = 900;
    const { container } = show();
    const main = container.querySelector(".ws__main")!;
    expect(container.querySelector(".ws")).toHaveClass("ws--covered");
    expect(main).toHaveAttribute("inert");
    expect(screen.queryByRole("separator", { name: "Resize chat" })).toBeNull();
    fireEvent.click(await screen.findByRole("treeitem", { name: "README.md" }));
    expect(screen.queryByRole("region", { name: "Chat" })).toBeNull();
    expect(main).not.toHaveAttribute("inert");
    window.innerWidth = 1400;
    press("j", main, { ctrlKey: true });
    act(() => { window.dispatchEvent(new Event("resize")); });
    expect(container.querySelector(".ws")).toHaveClass("ws--chat");
  });

  test("follows the folder of the file in front, until another folder is chosen", async () => {
    const service = new ChatService(), web = new ChatService("p", "web");
    service.chat({ title: "About firmware" });
    web.chat({ title: "About the web" });
    show({ service, routes: web.routes(), workspace: { folders: [P_ROOT, WEB], tabs: [tabFor("src/main.c"), { ...WEB, path: "a.c" }] } });
    expect(await screen.findByRole("button", { name: /^About firmware/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "a.c" }));
    expect(await screen.findByRole("button", { name: /^About the web/ })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Folder of the chat"), { target: { value: "p/root" } });
    expect(await screen.findByRole("button", { name: /^About firmware/ })).toBeInTheDocument();
  });

  test("without a folder it says what to do", () => {
    show({ workspace: { folders: [], tabs: [], active: null } });
    expect(within(pane()).getByText(/^Open a folder first/)).toBeInTheDocument();
  });
});

describe("a new chat", () => {
  test("chooses who answers, the model and the effort; the choice is remembered", async () => {
    const { sent } = show();
    const form = within(pane());
    expect(await form.findByRole("radio", { name: /^Claude\s*Subscription$/ })).toBeChecked();
    expect(form.getByRole("radio", { name: /^OpenAI work\s*API key, billed by the provider$/ })).not.toBeChecked();
    expect(form.queryByRole("radio", { name: /agy/ })).toBeNull(); // it cannot chat
    expect(form.queryByRole("checkbox")).toBeNull();
    expect(form.getByText(/Claude can read the files of this folder by itself, but not change them/)).toBeInTheDocument();
    fireEvent.change(await form.findByLabelText("Effort"), { target: { value: "high" } });
    click("Start the chat", form);
    await waitFor(async () => expect(await question()).toHaveFocus());
    expect(sent(`POST ${CHATS}`)[0].body).toEqual({ connection_id: "claude", model: "opus", effort: "high", read_files: true });
    expect(kept()).toMatchObject({ connection: "claude", models: { claude: { model: "opus", effort: "high" } }, at: { "p/root": "c1" } });
    click("New chat");
    await waitFor(() => expect(form.getByLabelText("Effort")).toHaveValue("high"));
    fireEvent.change(form.getByLabelText("Model"), { target: { value: "haiku" } });
    expect(form.queryByLabelText("Effort")).toBeNull(); // this model offers none
  });

  test("with an API key, the model reads files only if it may", async () => {
    const { sent } = show();
    const form = within(pane());
    fireEvent.click(await form.findByRole("radio", { name: /^OpenAI work/ }));
    fireEvent.click(form.getByRole("checkbox", { name: /The model may read files of this folder/ }));
    await waitFor(() => expect(form.getByRole("button", { name: "Start the chat" })).toBeEnabled());
    click("Start the chat", form);
    await question();
    expect(sent(`POST ${CHATS}`)[0].body).toEqual({ connection_id: "work", model: "gpt-6", effort: null, read_files: false });
  });

  test("a model can be typed, also when there is no list", async () => {
    const { sent } = show({ routes: { "GET /api/v1/connections/claude/models": () => fail(502, "provider_error", "no list") } });
    const form = within(pane());
    const name = await form.findByLabelText("Name of the model");
    expect(form.getByText(/could not get the list of models/)).toBeInTheDocument();
    type(name, "two words");
    expect(form.getByText(/has no spaces/)).toBeInTheDocument();
    expect(form.getByRole("button", { name: "Start the chat" })).toBeDisabled();
    type(name, "opus-next");
    click("Start the chat", form);
    await question();
    expect(sent(`POST ${CHATS}`)[0].body).toMatchObject({ model: "opus-next" });
  });

  test("a recommendation goes by the question, which stays for the chat", async () => {
    const state = (connection_id: string, state: string) => ({ connection_id, state, version: null, account: null, detail: "", checked_at: "2026-12-29T00:00:00Z" });
    const { sent } = show({ routes: { "GET /api/v1/connections/claude/status": () => state("claude", "ready") } });
    await screen.findByRole("radio", { name: /^Claude/ });
    click("Recommend", within(pane()));
    const box = within(await screen.findByRole("group", { name: "Recommendation" }));
    expect(box.getByLabelText("Kind of work")).toHaveValue("question");
    type(box.getByLabelText(/^What do you want to ask/), "Fix the baud rate");
    expect(box.getByText(/A chat reads files but does not change them/)).toBeInTheDocument();
    expect(box.queryByRole("button", { name: "Use it" })).toBeNull();
    type(box.getByLabelText(/^What do you want to ask/), "Review main.c");
    expect(await box.findByText(/Claude Code lists this model first/)).toBeInTheDocument();
    click("Use it", box);
    expect(screen.getByLabelText("Effort")).toHaveValue("high");
    expect(sent(`POST ${CHATS}`)).toHaveLength(0);
    click("Start the chat");
    await waitFor(() => expect(sent(`POST ${CHATS}`)[0].body).toEqual({ connection_id: "claude", model: "opus", effort: "high", read_files: true }));
    expect(await question()).toHaveValue("Review main.c");
    expect(sent(`POST ${CHATS}/c1/messages`)).toHaveLength(0);
  });

  test("a recommendation never takes an API key in place of a sign-in that is not ready", async () => {
    const state = (connection_id: string, state: string) => ({ connection_id, state, version: null, account: null, detail: "", checked_at: "2026-12-29T00:00:00Z" });
    show({ routes: { "GET /api/v1/connections/claude/status": () => state("claude", "sign_in_needed"), "GET /api/v1/connections/work/status": () => state("work", "ready") } });
    await screen.findByRole("radio", { name: /^Claude/ });
    click("Recommend", within(pane()));
    const box = within(await screen.findByRole("group", { name: "Recommendation" }));
    expect(await box.findByText("No connection fits.")).toBeInTheDocument();
    expect(box.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Claude is not signed in.", "OpenAI work (API key) is ready. The provider bills each use, so it is not chosen for you."]);
    fireEvent.click(screen.getByRole("radio", { name: /^OpenAI work/ })); // the owner chooses it
    expect(await box.findByText(/OpenAI work \(API key\) does not say which of its models fits what, so your model stays/)).toBeInTheDocument();
    expect(box.getByText("OpenAI work: API key, billed by the provider")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: /may read files/ }));
    expect(box.getByText(/It sees only what you send/)).toBeInTheDocument();
  });

  test("an API key is never chosen by itself", async () => {
    const service = new ChatService();
    service.connections = service.connections.filter((c) => c.kind === "api_key");
    show({ service });
    expect(await screen.findByRole("radio", { name: /^OpenAI work/ })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Start the chat" })).toBeDisabled();
  });

  test("an address without a key is not called billed", async () => {
    const service = new ChatService();
    service.connections = [connection({ connection_id: "local", kind: "api_key", name: "Ollama", harness: null, provider: "openai_compatible", base_url: "http://127.0.0.1:11434" })];
    show({ service });
    expect(await screen.findByRole("radio", { name: /^Ollama\s*Own address, without a key$/ })).toBeInTheDocument();
  });

  test("without a connection that can chat it leads to the connections", async () => {
    const service = new ChatService();
    service.connections = service.connections.filter((c) => !c.chat);
    show({ service });
    expect(await screen.findByText(/^No connection can answer yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Connections" })).toHaveAttribute("href", "/connections");
  });
});

describe("the list", () => {
  const two = () => {
    const service = new ChatService();
    service.chat({ title: "Old one" }, [{ text: "x" }, { role: "answer", text: "y" }]);
    service.chat({ title: "Busy one", state: "answering" }, [{ text: "x" }, { role: "answer", state: "running" }]);
    return service;
  };
  test("renames a chat; Escape does not", async () => {
    const { sent } = show({ service: two() });
    fireEvent.click(await screen.findByRole("button", { name: "Rename Old one" }));
    press("Escape", screen.getByLabelText("Name of the chat"));
    expect(screen.getByRole("button", { name: /^Old one/ })).toHaveFocus();
    click("Rename Old one");
    type(screen.getByLabelText("Name of the chat"), "Blink");
    fireEvent.submit(screen.getByLabelText("Name of the chat"));
    expect(await screen.findByRole("button", { name: /^Blink/ })).toBeInTheDocument();
    expect(sent(`PUT ${CHATS}/c1`)[0].body).toEqual({ title: "Blink" });
  });

  test("deletes a chat after a question that names the record of the CLI; not while it answers", async () => {
    const { sent } = show({ service: two() });
    expect(await screen.findByRole("button", { name: "Delete Busy one" })).toBeDisabled();
    click("Delete Old one");
    const ask = within(screen.getByRole("dialog"));
    expect(ask.getByText(/its 2 messages are deleted/)).toBeInTheDocument();
    expect(ask.getByText(/keeps its own record of the conversation/)).toBeInTheDocument();
    click("Keep it", ask);
    expect(sent(`DELETE ${CHATS}/c1`)).toHaveLength(0);
    click("Delete Old one");
    click("Delete it");
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Old one/ })).toBeNull());
    expect(sent(`DELETE ${CHATS}/c1`)[0].headers.get("X-MAS-CSRF")).toBe("csrf-test");
  });
});

describe("an answer", () => {
  test("streams with its steps, and says who gave it and what it used", async () => {
    const { service, sent } = showChat();
    const field = await question();
    type(field, "What does it do?");
    press("Enter", field);
    expect(await screen.findByRole("article", { name: "Your question" })).toHaveTextContent("What does it do?");
    expect(sent(`POST ${CHATS}/c1/messages`)[0].body).toEqual({ text: "What does it do?", attachments: [] });
    expect(field).toHaveValue("");
    const answer = within(await screen.findByRole("article", { name: "Answer of Claude" }));
    expect(answer.getByText("Working...")).toBeInTheDocument();
    act(() => service.write({ login: "Claude Max", model: "claude-opus-5", steps: [{ kind: "read", label: "src/main.c, lines 1-4", state: "running" }] }));
    expect(await answer.findByText("src/main.c, lines 1-4")).toBeInTheDocument();
    act(() => service.write({ text: "It **counts", steps: [{ kind: "read", label: "src/main.c, lines 1-4", state: "done" }, { kind: "command", label: "make", state: "refused" }] }));
    expect(await answer.findByText(/It \*\*counts/)).toBeInTheDocument();
    expect(answer.getByText("refused")).toBeInTheDocument();
    act(() => service.write({ text: "It **counts**.", state: "done", usage: { input_tokens: 12345, output_tokens: 67 } }));
    expect((await answer.findByText("counts")).tagName).toBe("STRONG");
    for (const fact of ["Claude", "Claude Max", "claude-opus-5", "12,345 tokens read, 67 tokens written"]) expect(answer.getByText(fact)).toBeInTheDocument();
    expect(answer.queryByText("Writing...")).toBeNull();
    // each request names the version that is shown already
    const asked = sent(`GET ${CHATS}/c1/messages/m2`).map((c) => c.url.searchParams.get("after"));
    expect(asked).toEqual(["1", "2", "3"]);
  });

  test("only its state is read out", async () => {
    const { service, container } = showChat();
    const field = await question(), said = () => container.querySelector(".chat__said")!;
    expect(said()).toHaveAttribute("role", "status");
    type(field, "x");
    press("Enter", field);
    await waitFor(() => expect(said()).toHaveTextContent("The answer is being written."));
    act(() => service.write({ text: "words" }));
    await screen.findByText("words");
    expect(screen.getByText("words").closest("[aria-live], [role=log], [role=status]")).toBeNull();
    act(() => service.write({ state: "done" }));
    await waitFor(() => expect(said()).toHaveTextContent("The answer is complete."));
  });

  test("Stop keeps the text; meanwhile the next question can be written but not sent", async () => {
    const { service, sent } = showChat([{ text: "q" }, { role: "answer", state: "running", text: "Half" }]);
    service.chats[0].state = "answering";
    const field = await question();
    type(field, "next");
    press("Enter", field);
    expect(sent(`POST ${CHATS}/c1/messages`)).toHaveLength(0);
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
    click("Stop");
    expect(await screen.findByText("You stopped this answer. The text so far stays.")).toBeInTheDocument();
    expect(screen.getByText("Half")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Send" })).toBeEnabled();
    expect(field).toHaveValue("next");
  });

  test("a failed or interrupted answer keeps its text and says why; the same question can be asked again", async () => {
    const attachments = [{ path: "a.c", first_line: null, last_line: null, start: 3, end: 9 }];
    const { sent } = showChat([{ text: "q\n\nabcdef", attachments }, { role: "answer", state: "failed", text: "Half", reason: { code: "interrupted", message: "MAS ended while the answer was written." } }]);
    expect(await screen.findByText(/MAS ended while the answer was written/)).toBeInTheDocument();
    expect(screen.getByText("Half")).toBeInTheDocument();
    click("Ask again");
    await waitFor(() => expect(sent(`POST ${CHATS}/c1/messages`)[0]?.body).toEqual({ text: "q\n\nabcdef", attachments }));
  });

  test("an unclear login leads to the connections", async () => {
    showChat([{ text: "q" }, { role: "answer", state: "failed", login: null, reason: { code: "login_unclear", message: "Claude would use an API key." } }]);
    expect(await screen.findByText(/Claude would use an API key/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Connections" })).toHaveAttribute("href", "/connections");
  });

  test("many steps are folded when it is done, and refused ones are counted", async () => {
    const steps = Array.from({ length: 9 }, (_, i) => ({ kind: "read" as const, label: `file${i}.c`, state: i === 4 ? "refused" as const : "done" as const }));
    showChat([{ text: "q" }, { role: "answer", text: "ok", steps }]);
    fireEvent.click(await screen.findByRole("button", { name: "9 steps, 1 refused" }));
    expect(within(screen.getByRole("list", { name: "Steps" })).getAllByRole("listitem")).toHaveLength(9);
  });

  test("goes on by itself after the service did not answer for a moment", async () => {
    let broken = true;
    const service = new ChatService(), route = `GET ${CHATS}/c1/messages/m2`, works = service.routes()[route];
    showChat([{ text: "q" }, { role: "answer", state: "running", text: "Half" }], { service, routes: { [route]: (url, init) => { if (broken) throw new TypeError("Failed to fetch"); return works(url, init); } } });
    expect(await screen.findByText(/MAS does not answer at the moment/)).toBeInTheDocument();
    broken = false;
    act(() => service.write({ text: "Half and all", state: "done" }));
    expect(await screen.findByText("Half and all", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.queryByText(/MAS does not answer/)).toBeNull();
  });

  test("places in it open the file at the line, if the folder has the file", async () => {
    showChat([{ text: "q" }, { role: "answer", text: "See `src/main.c:3`, inc/uart.h:2, [the start](src/main.c#L1), src/gone.c:4 and [gone](gone.c)." }]);
    const link = await screen.findByRole("link", { name: "src/main.c:3" });
    expect(within(pane()).getAllByRole("link").map((l) => l.textContent)).toEqual(["src/main.c:3", "inc/uart.h:2", "the start"]);
    const main = await editor();
    fireEvent.click(link);
    await waitFor(() => expect(main.state.doc.lineAt(main.state.selection.main.from).number).toBe(3));
    expect(main.contentDOM).toHaveFocus();
    press("Enter", screen.getByRole("link", { name: "inc/uart.h:2" }));
    const header = await editor("uart.h");
    await waitFor(() => expect(header.state.doc.lineAt(header.state.selection.main.from).number).toBe(2));
  });

  test("a line of a Markdown file is shown in its source", async () => {
    showChat([{ text: "q" }, { role: "answer", text: "`README.md:3`" }]);
    fireEvent.click(await screen.findByRole("link", { name: "README.md:3" }));
    const view = await editor("README.md");
    await waitFor(() => expect(view.state.doc.lineAt(view.state.selection.main.from).number).toBe(3));
  });

  test("is Markdown without HTML and without images from the internet; code can be copied", async () => {
    const written = vi.fn(async () => undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: written } });
    const { container } = showChat([{ text: "q" }, { role: "answer", text: "<img src=x onerror=alert(1)>\n\n![p](https://evil.example/p.png)\n\n```c\nint a;\n```" }]);
    fireEvent.click(await screen.findByRole("button", { name: "Copy the code" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
    expect(written).toHaveBeenCalledWith("int a;");
    expect(container.querySelector(".chat img")).toBeNull();
  });

  test("the text does not jump while the Owner has scrolled up", async () => {
    const { service } = showChat([{ text: "q" }, { role: "answer", state: "running", text: "one" }]);
    await screen.findByText("one");
    const log = screen.getByRole("region", { name: "Conversation" });
    Object.defineProperties(log, { scrollHeight: { configurable: true, value: 1000 }, clientHeight: { configurable: true, value: 200 } });
    act(() => service.write({ text: "one two" }));
    await screen.findByText("one two");
    expect(log.scrollTop).toBe(1000);
    log.scrollTop = 100;
    fireEvent.scroll(log);
    act(() => service.write({ text: "one two three" }));
    await screen.findByText("one two three");
    expect(log.scrollTop).toBe(100);
    click("Newest text");
    expect(log.scrollTop).toBe(1000);
  });
});

describe("writing a question", () => {
  test("Shift+Enter and the keys of an input method do not send; Escape leaves the field", async () => {
    const { sent } = showChat();
    const view = await editor(), field = await question();
    type(field, "x");
    field.focus();
    expect(press("Enter", field, { shiftKey: true })).toBe(true); // the browser makes the new line
    press("Enter", field, { isComposing: true });
    press("Enter", field, { keyCode: 229 });
    press("Escape", field, { isComposing: true });
    expect(field).toHaveFocus();
    press("Escape", field);
    expect(view.contentDOM).toHaveFocus();
    type(field, "  \n ");
    press("Enter", field);
    expect(sent(`POST ${CHATS}/c1/messages`)).toHaveLength(0);
  });

  test("it survives other files, chats, folders and pages, and is never stored", async () => {
    const service = new ChatService();
    service.chat();
    const setup = { service, view: { open: true, at: { "p/root": "c1" } }, workspace: { folders: [P_ROOT, WEB], tabs: [tabFor("src/main.c"), tabFor("inc/uart.h"), { ...WEB, path: "a.c" }] } };
    const { unmount } = show({ ...setup, routes: new ChatService("p", "web").routes() });
    await editor();
    press("l", window as unknown as Element, { ctrlKey: true });
    type(await question(), "half a quest");
    fireEvent.click(screen.getByRole("tab", { name: "a.c" }));
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "Question" })).toBeNull());
    fireEvent.click(screen.getByRole("tab", { name: "uart.h" }));
    expect(await question()).toHaveValue("half a quest");
    unmount();
    render(<Wrap path="/workspace" route="/workspace"><WorkspacePage /></Wrap>);
    expect(await question()).toHaveValue("half a quest");
    expect(chips()).toEqual(["src/main.c"]);
    expect(Object.values(localStorage).join()).not.toMatch(/half a quest|int a/);
  });

  test("when the connection breaks the question stays, and is asked once", async () => {
    const service = new ChatService(), route = `POST ${CHATS}/c1/messages`, works = service.routes()[route];
    let broken = true;
    const { sent } = showChat([], { service, routes: { [route]: (url, init) => { if (broken) throw new TypeError("Failed to fetch"); return works(url, init); } } });
    const field = await question();
    type(field, "Why?");
    press("Enter", field);
    expect(await screen.findByText(/Your question is still here/)).toBeInTheDocument();
    expect(field).toHaveValue("Why?");
    broken = false;
    press("Enter", field);
    await waitFor(() => expect(field).toHaveValue(""));
    const keys = sent(route).map((c) => c.headers.get("Idempotency-Key"));
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  test("it is asked once also when the pane was closed and opened again before", async () => {
    const service = new ChatService(), route = `POST ${CHATS}/c1/messages`, works = service.routes()[route];
    let broken = true;
    const { sent } = showChat([], { service, routes: { [route]: (url, init) => { if (broken) throw new TypeError("Failed to fetch"); return works(url, init); } } });
    const again = async (text?: string) => {
      const n = sent(route).length;
      click("Close the chat");
      press("j", document.body, { ctrlKey: true });
      const field = await question();
      if (text) type(field, text);
      press("Enter", field);
      await waitFor(() => expect(sent(route)).toHaveLength(n + 1));
      return field;
    };
    type(await question(), "Why?");
    press("Enter", await question());
    expect(await screen.findByText(/Your question is still here/)).toBeInTheDocument();
    await again();
    await screen.findByText(/Your question is still here/);
    broken = false;
    const field = await again("Why not?");
    await waitFor(() => expect(field).toHaveValue(""));
    const keys = sent(route).map((c) => c.headers.get("Idempotency-Key"));
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]); // another question
  });

  test("the same words sent again after the answer are a new question", async () => {
    const { sent, service } = showChat();
    const field = await question(), route = `POST ${CHATS}/c1/messages`;
    for (const n of [1, 2]) {
      type(field, "Go on");
      press("Enter", field);
      await waitFor(() => expect(sent(route)).toHaveLength(n));
      await waitFor(() => expect(field).toHaveValue(""));
      act(() => service.write({ text: "a", state: "done" }));
      await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).toBeNull());
    }
    const keys = sent(route).map((c) => c.headers.get("Idempotency-Key"));
    expect(keys[0]).not.toBe(keys[1]);
  });

  test("another connection for a chat with messages is asked about first", async () => {
    const { sent } = showChat([{ text: "q" }, { role: "answer", text: "a" }]);
    fireEvent.click(await screen.findByRole("button", { name: "Change" }));
    const form = within(screen.getByRole("dialog"));
    expect(await form.findByRole("button", { name: "Save" })).toBeInTheDocument();
    fireEvent.click(form.getByRole("radio", { name: /^OpenAI work/ }));
    expect(form.getByRole("alert")).toHaveTextContent("OpenAI work gets the whole conversation. With your next question, all 2 earlier messages go to it, and the files in them.");
    await waitFor(() => expect(form.getByRole("button", { name: "Continue with OpenAI work" })).toBeEnabled());
    click("Continue with OpenAI work", form);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent(`PUT ${CHATS}/c1`)[0].body).toEqual({ connection_id: "work", model: "gpt-6", effort: null, read_files: true, confirmed: true });
    expect(await within(pane()).findByText("API key")).toBeInTheDocument();
  });

  test("a chat whose connection was deleted asks for another one", async () => {
    const service = new ChatService();
    service.chat({ connection: null });
    show({ service, view: { open: true, at: { "p/root": "c1" } } });
    type(await question(), "x");
    expect(screen.getByText(/The connection of this chat was deleted/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });
});

describe("Add to chat", () => {
  test("adds the selected lines or the whole file, with the button and Ctrl+L; a chip can be removed", async () => {
    showChat();
    const view = await editor();
    await question();
    select(view, 8, 14); // the second line, and nothing of the third
    press("l", view.contentDOM, { ctrlKey: true });
    expect(await question()).toHaveFocus();
    expect(chips()).toEqual(["src/main.c, line 2"]);
    select(view, 0, 0);
    click("Add to chat");
    await waitFor(() => expect(chips()).toEqual(["src/main.c, line 2", "src/main.c"]));
    click("Add to chat"); // the same again is not there twice
    await waitFor(() => expect(chips()).toHaveLength(2));
    click("Remove src/main.c, line 2");
    expect(chips()).toEqual(["src/main.c"]);
  });

  test("a menu on the selected lines and on a tab does it too", async () => {
    showChat();
    const view = await editor();
    await question();
    expect(fireEvent.contextMenu(view.contentDOM)).toBe(true); // nothing is selected: the usual menu
    select(view, 0, 13);
    expect(fireEvent.contextMenu(view.contentDOM, { shiftKey: true })).toBe(true);
    expect(fireEvent.contextMenu(view.contentDOM, { clientX: 30, clientY: 40 })).toBe(false);
    const menu = within(screen.getByRole("menu"));
    expect(menu.getAllByRole("menuitem").map((i) => i.textContent)).toEqual(["Add lines 1-2 to chatCtrl+L", "CopyCtrl+C", "CutCtrl+X"]);
    expect(menu.getAllByRole("menuitem")[0]).toHaveFocus();
    press("ArrowUp", document.activeElement!);
    expect(menu.getAllByRole("menuitem")[2]).toHaveFocus();
    press("Escape", document.activeElement!);
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.contextMenu(view.contentDOM);
    fireEvent.click(screen.getByRole("menuitem", { name: /^Add lines/ }));
    await waitFor(() => expect(chips()).toEqual(["src/main.c, lines 1-2"]));
    fireEvent.contextMenu(screen.getByRole("tab", { name: "main.c" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add the file to chat" }));
    await waitFor(() => expect(chips()).toHaveLength(2));
  });

  test("what is sent is what the preview shows: the present text, with its lines, and the instructions", async () => {
    const { sent, service } = showChat();
    const view = await editor(), field = await question();
    select(view, 7, 20); // lines 2 and 3
    press("l", view.contentDOM, { ctrlKey: true });
    await waitFor(() => expect(chips()).toEqual(["src/main.c, lines 2-3"]));
    act(() => view.dispatch({ changes: [{ from: 0, insert: "// top\n" }, { from: 7, to: 10, insert: "```" }] }));
    expect(chips()).toEqual(["src/main.c, lines 3-4"]); // they moved with the text
    expect(within(pane()).getByRole("img", { name: "Not saved yet" })).toBeInTheDocument();
    type(field, "Why?\n");
    click("What will be sent");
    const text = "Why?\n\nsrc/main.c, lines 3-4 (from the editor, not saved yet):\n````c\n``` b;\nint c;\n````";
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByLabelText("Your question").textContent).toBe(text);
    expect(dialog.getByLabelText("Instructions that MAS adds").textContent).toBe(service.instructions);
    expect(dialog.getByText("src/main.c, lines 3-4: not saved yet")).toBeInTheDocument();
    click("Send", dialog);
    await waitFor(() => expect(chips()).toEqual([]));
    expect(sent(`POST ${CHATS}/c1/messages`)[0].body).toEqual({ text, attachments: [{ path: "src/main.c", first_line: 3, last_line: 4, start: 6, end: text.length }] });
    expect(await screen.findByText("src/main.c, lines 3-4", { selector: "summary" })).toBeInTheDocument();
  });

  test("without a chat it goes to the new one; a closed tab leaves the last text", async () => {
    show({ view: { open: false } });
    const view = await editor();
    press("l", view.contentDOM, { ctrlKey: true });
    await waitFor(() => expect(chips()).toEqual(["src/main.c"]));
    click("Close main.c");
    click("Start the chat");
    type(await question(), "x");
    click("What will be sent");
    expect(screen.getByLabelText("Your question").textContent).toBe("x\n\nsrc/main.c:\n```c\nint a;\nint b;\nint c;\nint d;\n```");
    expect(screen.getByText("src/main.c: as it was when its tab was closed")).toBeInTheDocument();
  });

  test("when the chat that was open last is gone, it goes to a new one", async () => {
    const service = new ChatService();
    service.chat({ title: "Another one" });
    show({ service, view: { open: false, at: { "p/root": "gone" } } });
    const view = await editor();
    press("l", view.contentDOM, { ctrlKey: true });
    expect(await screen.findByText(/^New chat about/)).toBeInTheDocument();
    expect(chips()).toEqual(["src/main.c"]);
    await waitFor(() => expect(screen.getByRole("button", { name: "Start the chat" })).toBeEnabled()); // the models are there
    click("Start the chat");
    await question();
    expect(chips()).toEqual(["src/main.c"]);
  });

  test("a long question is warned about, and one above the limit is refused with the numbers", async () => {
    const { sent } = showChat([], { disk: { ...DISK(), "src/main.c": { content: "x".repeat(999_960) } } });
    await editor();
    const field = await question();
    type(field, "y".repeat(100_100));
    expect(screen.getByText(/^This question is long: 100,100 characters/)).toBeInTheDocument();
    type(field, "Why?");
    click("Add to chat");
    // question, blank line, "src/main.c:" and two fences
    expect(await screen.findByText(/^This question is long: 999,987 characters/)).toBeInTheDocument();
    type(field, "Why does it do this?");
    expect(screen.getByRole("alert")).toHaveTextContent("Too long to send. The question has 1,000,003 characters, and 1,000,000 are possible.");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    press("Enter", field);
    expect(sent(`POST ${CHATS}/c1/messages`)).toHaveLength(0);
  });
});
