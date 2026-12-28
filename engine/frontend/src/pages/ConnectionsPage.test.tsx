import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConnectionsPage } from "./ConnectionsPage";
import { Wrap, connections, fail, hostCapabilities, mockFetch, reply, session, type Handler } from "../test/mockApi";
import { resetSession } from "../api/client";
import type { AdapterCapability, Connection, ConnectionStatus, ConnectionTest } from "../api/types";

beforeEach(() => resetSession());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const AT = "2026-12-27T10:00:00Z";
const status = (connection_id: string, over: Partial<ConnectionStatus> = {}): ConnectionStatus =>
  ({ connection_id, state: "ready", version: "cli 1.0", account: "Claude Max", detail: "MAS checks this again before each run.", checked_at: AT, ...over });
const tested = (over: Partial<ConnectionTest>): ConnectionTest => ({ ok: true, free: true, key_checked: true, model_count: 3, detail: "The key works and can use 3 models.", checked_at: AT, ...over });

function show(list: () => { items: Connection[] } | Response, routes: Record<string, Handler> = {}) {
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/capabilities": () => hostCapabilities(),
    "GET /api/v1/connections": list,
    ...Object.fromEntries(["claude", "codex", "agy", "opencode", "work"].map((id) => [`GET /api/v1/connections/${id}/status`, () => status(id)])),
    ...routes,
  });
  render(<Wrap path="/connections" route="/connections"><ConnectionsPage /></Wrap>);
  return calls;
}
const card = async (name: string) => within(await screen.findByRole("article", { name }));
const click = (scope: { getByRole: typeof screen.getByRole }, name: string) => fireEvent.click(scope.getByRole("button", { name }));
const type = (scope: { getByLabelText: typeof screen.getByLabelText }, label: string | RegExp, value: string) =>
  fireEvent.change(scope.getByLabelText(label), { target: { value } });

test("each sign-in shows its account, version and users, and what is missing", async () => {
  const list = connections();
  list.items[0] = { ...list.items[0], chat_count: 2, agents: ["Ada", "Bob", "Cy", "Di", "Eve"].map((n) => ({ project_id: "fw", project_name: "Firmware", agent_id: n, agent_name: n })) };
  show(() => list, {
    "GET /api/v1/connections/codex/status": () => status("codex", { state: "sign_in_needed", account: null, detail: "No login is stored for this CLI." }),
    "GET /api/v1/connections/agy/status": () => status("agy", { state: "unsupported", account: null, version: null, detail: "This version of MAS cannot use agy yet." }),
    "GET /api/v1/connections/opencode/status": () => fail(500, "internal_error", "Broken"),
  });
  const claude = await card("Claude subscription");
  expect(await claude.findByText("ready")).toBeInTheDocument();
  expect(claude.getByText("Claude Max")).toBeInTheDocument();
  expect(claude.getByText("cli 1.0")).toBeInTheDocument();
  expect(claude.getByRole("link", { name: "Ada" })).toHaveAttribute("href", "/agents/fw");
  expect(claude.getByText(/and 1 more/)).toHaveTextContent("and 1 more, 2 chats");
  const codex = await card("ChatGPT subscription (Codex)");
  expect(await codex.findByText("not signed in")).toBeInTheDocument();
  expect(codex.getByText("No login is stored for this CLI.")).toBeInTheDocument();
  expect(codex.getByRole("button", { name: "Sign in" })).toHaveClass("btn--primary");
  const agy = await card("Google subscription (agy)");
  expect(await agy.findByText("not available")).toBeInTheDocument();
  expect(agy.getByText("This version of MAS cannot use agy yet.")).toBeInTheDocument();
  expect(agy.queryByRole("button", { name: /Sign in/ })).toBeNull();
  expect(await (await card("Logins stored in opencode")).findByText("Broken")).toBeInTheDocument();
  expect(screen.getByText(/No API key stored/)).toBeInTheDocument();
});

test("a sign-in opens the CLI's window; checking again shows the new state", async () => {
  let known = false;
  const calls = show(() => connections(), {
    "GET /api/v1/connections/claude/status": () => status("claude", known ? {} : { state: "sign_in_needed", account: null, detail: "No login is stored for this CLI." }),
    "POST /api/v1/connections/claude/sign-in": () => reply(202, { opened: true, command: "claude auth login --claudeai" }),
  });
  const claude = await card("Claude subscription");
  fireEvent.click(await claude.findByRole("button", { name: "Sign in" }));
  expect(await claude.findByRole("status")).toHaveTextContent("A window with claude auth login --claudeai is open. Log in there, close it, then press Check again.");
  known = true;
  click(claude, "Check again");
  expect(await claude.findByText("ready")).toBeInTheDocument();
  expect(claude.queryByRole("status")).toBeNull();
  expect(claude.getByRole("button", { name: "Sign in again" })).not.toHaveClass("btn--primary");
  expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
});

test("an API key goes into a password field, is sent once and is gone after saving", async () => {
  let items = connections();
  const calls = show(() => items, {
    "POST /api/v1/connections": () => { items = connections({}); return reply(201, items.items[4]); },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Add API key" }));
  const form = within(screen.getByRole("form", { name: "Add API key" }));
  type(form, "Name", " Work key ");
  const field = form.getByLabelText(/^API key/);
  expect(field).toHaveAttribute("type", "password");
  expect(field).toBeRequired();
  type(form, /^API key/, " fake-key-WXYZ\n");
  click(form, "Save");
  const work = await card("Work key");
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Work key", provider: "anthropic", key: "fake-key-WXYZ" });
  expect(screen.queryByRole("form")).toBeNull();
  expect(document.body.innerHTML).not.toContain("fake-key");
  expect(work.getByText("WXYZ")).toBeInTheDocument();
  expect(work.getByText("anthropic/")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Add API key" }));
  expect(screen.getByLabelText(/^API key/)).toHaveValue("");
});

test("an address of your own may come without a key; a refusal keeps what was typed", async () => {
  const calls = show(() => connections(), { "POST /api/v1/connections": () => fail(422, "invalid_address", "Use https:// for this address.") });
  fireEvent.click(await screen.findByRole("button", { name: "Add API key" }));
  const form = within(screen.getByRole("form", { name: "Add API key" }));
  expect(form.queryByLabelText(/^Address/)).toBeNull();
  type(form, "Provider", "openai_compatible");
  type(form, "Name", "Local");
  type(form, /^Address/, "http://models.example.com/v1");
  expect(form.getByLabelText(/^API key/)).not.toBeRequired();
  click(form, "Save");
  expect(await form.findByRole("alert")).toHaveTextContent("Use https:// for this address.");
  expect(form.getByLabelText(/^Address/)).toHaveValue("http://models.example.com/v1");
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Local", provider: "openai_compatible", base_url: "http://models.example.com/v1" });
});

test.each([
  [tested({}), "note--ok"],
  [tested({ key_checked: false, detail: "It lists them without a key too." }), "note--warn"],
  [tested({ key_checked: null, detail: "The address answers and offers 3 models." }), "note--ok"],
  [tested({ ok: false, key_checked: null, model_count: null, detail: "Work key did not accept the key (HTTP 401)." }), "note--bad"],
])("a test says what it proves: %j", async (result, tone) => {
  show(() => connections({}), { "POST /api/v1/connections/work/test": () => reply(200, result) });
  const work = await card("Work key");
  click(work, "Test");
  const note = await work.findByRole("status");
  expect(note).toHaveTextContent(result.detail);
  expect(note).toHaveClass(tone);
});

test("a new address asks for the key again", async () => {
  const local: Partial<Connection> = { provider: "openai_compatible", base_url: "http://127.0.0.1:1234/v1", name: "Local", agent_harnesses: ["opencode"] };
  let items = connections(local);
  const calls = show(() => items, {
    "POST /api/v1/connections/work/test": () => reply(200, tested({ detail: "Fine." })),
    "PUT /api/v1/connections/work": () => { items = connections({ ...local, name: "Lab", base_url: "http://127.0.0.1:9/v1" }); return items.items[4]; },
  });
  const before = await card("Local");
  expect(before.getByText("http://127.0.0.1:1234/v1")).toBeInTheDocument();
  click(before, "Test");
  await before.findByText("Fine.");
  click(before, "Change");
  const form = within(before.getByRole("form", { name: "Change Local" }));
  expect(form.getByLabelText(/^New key/)).not.toBeRequired();
  expect(form.getByText("Leave it empty to keep the stored key.")).toBeInTheDocument();
  type(form, "Name", "Lab");
  type(form, /^Address/, "http://127.0.0.1:9/v1");
  expect(form.getByLabelText(/^New key/)).toBeRequired();
  expect(form.getByText(/only to the address it was entered for/)).toBeInTheDocument();
  type(form, /^New key/, "fake-key-2");
  click(form, "Save");
  const after = await card("Lab");
  expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ name: "Lab", base_url: "http://127.0.0.1:9/v1", key: "fake-key-2" });
  expect(after.queryByRole("form")).toBeNull();
  expect(after.queryByText("Fine.")).toBeNull(); // the old test says nothing about the new address
});

test("renaming sends the name only", async () => {
  const calls = show(() => connections({}), { "PUT /api/v1/connections/work": () => connections({ name: "Team key" }).items[4] });
  const work = await card("Work key");
  click(work, "Change");
  expect(work.queryByLabelText(/^Address/)).toBeNull();
  type(work, "Name", "Team key");
  click(work, "Save");
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ name: "Team key" }));
});

test("a key that agents still use names them instead of deleting", async () => {
  const calls = show(() => connections({ agents: [{ project_id: "fw", project_name: "Firmware", agent_id: "ada", agent_name: "Ada" }] }));
  const work = await card("Work key");
  click(work, "Delete");
  const note = within(work.getByRole("group", { name: "Delete Work key" }));
  expect(note.getByText(/Choose another connection for them/)).toBeInTheDocument();
  expect(note.getByRole("link", { name: "Ada" })).toHaveAttribute("href", "/agents/fw");
  expect(note.queryByRole("button", { name: "Delete now" })).toBeNull();
  click(note, "Close");
  expect(work.queryByRole("group")).toBeNull();
  expect(calls.some((c) => c.method === "DELETE")).toBe(false);
});

test("deleting asks first and sends the request with its protection", async () => {
  let items = connections({ chat_count: 1 });
  const calls = show(() => items, { "DELETE /api/v1/connections/work": () => { items = connections(); return { connection_id: "work", deleted: true }; } });
  const work = await card("Work key");
  click(work, "Delete");
  expect(work.getByText(/1 chat keeps its text but needs another connection/)).toBeInTheDocument();
  click(work, "Delete now");
  await waitFor(() => expect(screen.queryByRole("article", { name: "Work key" })).toBeNull());
  const sent = calls.find((c) => c.method === "DELETE")!;
  expect(sent.headers.get("X-MAS-CSRF")).toBe("csrf-test");
  expect(sent.headers.get("Idempotency-Key")).toMatch(/^[0-9a-f]{32}$/);
  expect(sent.body).toBeUndefined();
});

test("a key that is gone from Windows says so", async () => {
  show(() => connections({ key_hint: "" }), { "GET /api/v1/connections/work/status": () => status("work", { state: "key_missing", version: null, account: null, detail: "Enter it again." }) });
  const work = await card("Work key");
  expect(await work.findByText("key missing")).toBeInTheDocument();
  expect(work.getByText("Enter it again.")).toBeInTheDocument();
  expect(work.getByText("stored")).toBeInTheDocument(); // too short to show its end
});

test("the details of each agent type fold in, with MAS's own test of the CLI", async () => {
  const type_: Omit<AdapterCapability, "harness"> = {
    availability: "available", version: "2.1", reason: "Checked.", modes: ["managed"], resume: true, live_delivery: false, attach: true, stop: true,
    guard_coverage: { tool_paths: "verified", shell_commands: "partial", sandbox: "unknown", limitations: ["Shell commands are matched by prefix."] },
  };
  show(() => connections(), {
    "GET /api/v1/capabilities": () => hostCapabilities({
      adapters: [
        { ...type_, harness: "claude", closed_run: { state: "failed", detail: "A server of the project started.", checked_at: AT } },
        { ...type_, harness: "codex", closed_run: { state: "passed", detail: "", checked_at: AT } },
        { ...type_, harness: "relay", modes: ["manual"] },
      ],
      permission_profiles: [{ harness: "claude", id: "member", label: "Member", description: "Edits owned paths." }],
    }),
  });
  expect(await (await card("Claude subscription")).findByText(/failed MAS's own test: A server of the project started\./)).toBeInTheDocument();
  expect((await card("ChatGPT subscription (Codex)")).queryByText(/own test/)).toBeNull();
  const details = screen.getByText("What each agent type can do on this computer").closest("details")!;
  expect(details).not.toHaveAttribute("open");
  const rows = within(details).getAllByRole("row", { hidden: true }).map((r) => r.textContent);
  expect(rows[1]).toContain("claude 2.1Checked.availablefailedA server of the project started.");
  expect(rows[2]).toContain("passed");
  expect(within(details).getAllByText("Shell commands are matched by prefix.", { exact: false })).toHaveLength(3);
  expect(within(details).getByText("Edits owned paths.")).toBeInTheDocument();
});

test("loading and failing", async () => {
  show(() => fail(503, "unavailable", "The engine is busy."));
  expect(screen.getByText("Loading...")).toBeInTheDocument();
  expect(await screen.findByText("The engine is busy.")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "API keys" })).toBeNull();
});
