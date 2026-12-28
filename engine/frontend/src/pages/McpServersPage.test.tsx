import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { McpServer } from "../api/mcp";
import { Wrap, fail, mockFetch, reply, type Handler } from "../test/mockApi";
import { McpServersPage } from "./McpServersPage";

const DIGEST = "a".repeat(64);
const session = { "GET /api/v1/session": () => ({ csrf_token: "t", expires_at: "2999-01-01T00:00:00Z" }) };
const server = (over: Partial<McpServer> = {}): McpServer => ({
  server_id: "s1", name: "notes", kind: "local", command: "npx", program: "C:\\node\\npx.cmd", arguments: ["-y", "two words"], folder: null, address: null,
  values: [{ name: "MODE", secret: false, value: "fast", hint: null }, { name: "NOTES_TOKEN", secret: true, value: null, hint: "4711" }],
  digest: DIGEST, approved_at: null, problem: null, warnings: [], last_test: null, tools: [], agents: [], ...over,
});
const approved = { approved_at: "2026-12-27T10:00:00Z" };
const open = (items: McpServer[], routes: Record<string, Handler> = {}) => {
  const calls = mockFetch({ ...session, "GET /api/v1/mcp-servers": () => ({ items }), ...routes });
  render(<Wrap path="/mcp-servers" route="/mcp-servers"><McpServersPage /></Wrap>);
  return calls;
};
const card = () => screen.findByRole("article", { name: "notes" });

test("a new server is shown in full and approved with the digest that was on the screen", async () => {
  const items = [server()];
  const calls = open(items, { "POST /api/v1/mcp-servers/s1/approve": () => { items[0] = server(approved); return reply(200, items[0]); } });
  const c = await card();
  expect(within(c).getByRole("list", { name: "Program and arguments" }).textContent).toBe("C:\\node\\npx.cmd-ytwo words");
  expect(c).toHaveTextContent("NOTES_TOKEN (secret, ends with 4711)");
  expect(within(c).queryByRole("button", { name: "Test" })).toBeNull();
  fireEvent.click(within(c).getByRole("button", { name: "Review and approve" }));
  const review = within(c).getByRole("group", { name: "Approve notes" });
  expect(review).toHaveTextContent("This program runs on your computer with your rights.");
  expect(review).toHaveTextContent("give it NOTES_TOKEN");
  fireEvent.click(within(review).getByRole("button", { name: "Approve this command" }));
  await within(c).findByRole("button", { name: "Test" });
  expect(calls.find((call) => call.method === "POST")?.body).toEqual({ digest: DIGEST });
});

test("a server that changed during the review cannot be approved blindly", async () => {
  const items = [server()];
  open(items, { "POST /api/v1/mcp-servers/s1/approve": () => { items[0] = server({ digest: "b".repeat(64), arguments: ["other"] }); return fail(409, "definition_changed", "Look at it again."); } });
  fireEvent.click(within(await card()).getByRole("button", { name: "Review and approve" }));
  fireEvent.click(screen.getByRole("button", { name: "Approve this command" }));
  expect(await screen.findByText(/was changed in the meantime/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Approve this command" })).toBeDisabled();
});

test("a test shows the tools and what they may do, a failed one the reason", async () => {
  const last = { ok: true, detail: "The server works and offers 1 tool.", server_name: "Notes", server_version: "1.2", protocol_version: "2025-11-25", stderr: null, tested_at: "2026-12-27T10:00:00Z" };
  const items = [server(approved)];
  open(items, { "POST /api/v1/mcp-servers/s1/test": () => { items[0] = server({ ...approved, last_test: last, tools: [{ name: "wipe", title: null, description: "Deletes all", effect: "changes" }] }); return reply(200, items[0]); } });
  fireEvent.click(within(await card()).getByRole("button", { name: "Test" }));
  expect(await screen.findByText(/offers 1 tool/)).toHaveTextContent("Notes 1.2");
  expect(screen.getByText("may change or delete")).toBeInTheDocument();
});

test("the reason of a failed test is open to read", async () => {
  open([server({ ...approved, last_test: { ok: false, detail: "The program ended with exit code 3.", server_name: null, server_version: null, protocol_version: null, stderr: "no licence", tested_at: "2026-12-27T10:00:00Z" } })]);
  expect(await screen.findByText(/exit code 3/)).toBeInTheDocument();
  expect(screen.getByText("no licence").closest("details")).toHaveAttribute("open");
});

test("adding a local server sends one argument per line and marks the secret", async () => {
  const calls = open([], { "POST /api/v1/mcp-servers": () => reply(201, server()) });
  fireEvent.click(await screen.findByRole("button", { name: "Add server" }));
  const form = screen.getByRole("form", { name: "Add server" });
  fireEvent.change(within(form).getByLabelText(/^Name/, { selector: "input[placeholder=notes]" }), { target: { value: "notes" } });
  fireEvent.change(within(form).getByLabelText(/^Program/, { selector: "input" }), { target: { value: " npx " } });
  fireEvent.change(within(form).getByLabelText(/^Arguments/), { target: { value: "-y\ntwo words\n" } });
  fireEvent.click(within(form).getByRole("button", { name: "Add variable" }));
  fireEvent.change(within(form).getByLabelText("Name", { selector: "input[placeholder=NOTES_TOKEN]" }), { target: { value: "NOTES_TOKEN" } });
  fireEvent.click(within(form).getByLabelText("Secret"));
  const value = within(form).getByLabelText("Value of NOTES_TOKEN");
  expect(value).toHaveAttribute("type", "password");
  fireEvent.change(value, { target: { value: "made-up" } });
  fireEvent.submit(form);
  await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
  expect(calls.find((call) => call.method === "POST")?.body).toEqual({
    name: "notes", kind: "local", command: "npx", arguments: ["-y", "two words"], folder: null, values: [{ name: "NOTES_TOKEN", secret: true, value: "made-up" }],
  });
});

test("a stored secret stays without being typed again, except for a new address", async () => {
  const remote = server({ kind: "remote", command: null, program: null, arguments: [], address: "https://a.example.com/mcp", values: [{ name: "Authorization", secret: true, value: null, hint: "4711" }] });
  const calls = open([remote], { "PUT /api/v1/mcp-servers/s1": () => remote });
  fireEvent.click(within(await card()).getByRole("button", { name: "Edit" }));
  const form = screen.getByRole("form", { name: "Edit notes" });
  const value = within(form).getByLabelText("Value of Authorization");
  expect(value).not.toBeRequired();
  fireEvent.change(within(form).getByLabelText(/^Address/), { target: { value: "https://b.example.com/mcp" } });
  expect(value).toBeRequired();
  fireEvent.change(within(form).getByLabelText(/^Address/), { target: { value: "https://a.example.com/mcp" } });
  fireEvent.submit(form);
  await waitFor(() => expect(calls.find((call) => call.method === "PUT")?.body).toEqual(
    { name: "notes", kind: "remote", address: "https://a.example.com/mcp", values: [{ name: "Authorization", secret: true }] }));
});

test("deleting names the agents that lose the server", async () => {
  const calls = open([server({ agents: [{ project_id: "p", project_name: "Demo", agent_id: "ann", agent_name: "Ann" }] })], { "DELETE /api/v1/mcp-servers/s1": () => ({ server_id: "s1", deleted: true }) });
  fireEvent.click(within(await card()).getByRole("button", { name: "Delete" }));
  const ask = screen.getByRole("group", { name: "Delete notes" });
  expect(ask).toHaveTextContent("and its secrets? These agents lose it with their next run: Ann (Demo).");
  fireEvent.click(within(ask).getByRole("button", { name: "Delete now" }));
  await waitFor(() => expect(calls.some((call) => call.method === "DELETE")).toBe(true));
});

test("the settings of the CLIs are read only on request, and only chosen servers are copied", async () => {
  const item = { name: "maps", original_name: "maps", kind: "local" as const, command: "npx", arguments: ["maps"], folder: null, address: null, problem: null, already_listed: false,
    values: [{ name: "REGION_ID", secret: false, value: "abc", hint: null }] };
  const calls = open([], {
    "GET /api/v1/mcp-servers/import": () => ({ items: [{ program: "codex", label: "Codex", path: "C:\\x\\config.toml", problem: null,
      items: [{ ...item, import_id: "i1" }, { ...item, import_id: "i2", original_name: "old_one", name: "old-one", problem: "Not supported." }] }] }),
    "POST /api/v1/mcp-servers/import": () => reply(201, { items: [server()] }),
  });
  const start = await screen.findByRole("button", { name: "Import from Claude or Codex" });
  expect(calls.some((call) => call.url.pathname.endsWith("/import"))).toBe(false);
  fireEvent.click(start);
  expect(await screen.findByRole("checkbox", { name: /old_one/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Copy 0 servers" })).toBeDisabled();
  fireEvent.click(screen.getByRole("checkbox", { name: "maps" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "REGION_ID is secret" }));
  fireEvent.click(screen.getByRole("button", { name: "Copy 1 server" }));
  expect(await screen.findByText(/1 server was copied/)).toBeInTheDocument();
  expect(calls.find((call) => call.method === "POST")?.body).toEqual({ items: [{ import_id: "i1", secret: ["REGION_ID"] }] });
});
