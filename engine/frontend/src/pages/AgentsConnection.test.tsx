// The connection of an agent on the Agents page: what pays, the choice of another one, and the reasons of the engine as sentences.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { AgentsPage } from "./AgentsPage";
import { FakeEventSource, Wrap, agentView, connections, fail, hostCapabilities, mockFetch, projectRecord, reply, session, type Handler } from "../test/mockApi";
import { resetSession } from "../api/client";
import type { AgentConnection } from "../api/types";

beforeEach(() => { resetSession(); sessionStorage.clear(); vi.stubGlobal("EventSource", FakeEventSource); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const PUT = "PUT /api/v1/projects/p/agents/alpha/connection";
const WORK: AgentConnection = { connection_id: "work", name: "Work key", kind: "api_key", problem: null };

async function open(over: { connection?: AgentConnection | null; status?: object }, routes: Record<string, Handler> = {}, calls: object[] = []) {
  const live = { ...over };
  const agent = () => {
    const v = agentView("alpha", "Alpha");
    return { ...v, connection: live.connection === undefined ? v.connection : live.connection, status: { ...v.status, ...live.status } };
  };
  const sent = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/capabilities": () => hostCapabilities(),
    "GET /api/v1/connections": () => connections({}, { connection_id: "gpt", name: "GPT key", provider: "openai", agent_harnesses: ["codex", "opencode"] }),
    "GET /api/v1/mcp-servers": () => ({ items: [] }),
    "GET /api/v1/projects/p/agents/alpha/mcp-servers": () => ({ items: [] }),
    "GET /api/v1/projects": () => ({ items: [], next_cursor: null }),
    "GET /api/v1/projects/p": () => projectRecord(),
    "GET /api/v1/projects/p/agents": () => ({ items: [agent()], event_cursor: "0" }),
    "GET /api/v1/projects/p/calls": () => ({ items: calls, next_cursor: null, event_cursor: "0" }),
    ...routes,
  });
  render(<Wrap path="/agents/p" route="/agents/:projectId"><AgentsPage /></Wrap>);
  const lane = await screen.findByRole("button", { name: /Alpha/ });
  fireEvent.click(lane);
  const panel = within(await screen.findByRole("complementary", { name: "Alpha panel" }));
  return { live, sent, lane, panel };
}
const picker = (panel: Awaited<ReturnType<typeof open>>["panel"]) => panel.findByRole("combobox", { name: "Pays for the work of Alpha" });

test("shows what pays and offers only connections that fit the agent type", async () => {
  const { lane, panel } = await open({});
  expect(within(lane).getByText("Claude subscription")).toBeInTheDocument();
  const box = within(panel.getByRole("group", { name: "Connection" }));
  expect(box.getByText("Subscription")).toBeInTheDocument();
  await waitFor(() => expect(box.getAllByRole("option").map((o) => o.textContent)).toEqual(["Claude subscription", "Work key (API key, billed per use)"]));
  expect(box.getByRole("combobox")).toHaveValue("claude");
  expect(box.getByRole("link", { name: "Connections page" })).toHaveAttribute("href", "/connections");
});

test("without a session the change happens at once", async () => {
  const { live, sent, lane, panel } = await open({}, { [PUT]: () => { live.connection = WORK; return reply(200, WORK); } });
  const select = await picker(panel);
  await waitFor(() => expect(select).toBeEnabled());
  fireEvent.change(select, { target: { value: "work" } });
  expect(await within(lane).findByText("Work key (API key)")).toBeInTheDocument();
  expect(panel.getByText("API key")).toBeInTheDocument();
  const put = sent.filter((c) => c.method === "PUT");
  expect(put.map((c) => c.body)).toEqual([{ connection_id: "work", start_new_session: false }]);
  expect(put[0].headers.get("Idempotency-Key")).toBeTruthy();
  expect(panel.queryByRole("alert")).toBeNull();
});

test("with a session it asks, and starts a new one only after a yes", async () => {
  const { live, sent, panel } = await open({ status: { session_id: "s-1", session_generation: 1 } }, {
    [PUT]: (_u, init) => {
      if (!JSON.parse(String(init?.body)).start_new_session) return fail(409, "new_session_needed", "Starts a new session.");
      live.connection = WORK;
      return reply(200, WORK);
    },
  });
  const select = await picker(panel);
  await waitFor(() => expect(select).toBeEnabled());
  fireEvent.change(select, { target: { value: "work" } });
  const ask = await panel.findByRole("alert");
  expect(ask).toHaveTextContent("Alpha has a session with Claude subscription. With Work key it starts a new session and does not remember the old conversation.");
  fireEvent.click(within(ask).getByRole("button", { name: "Keep Claude subscription" }));
  await waitFor(() => expect(panel.queryByRole("alert")).toBeNull());
  expect(select).toHaveValue("claude");

  fireEvent.change(select, { target: { value: "work" } });
  fireEvent.click(await panel.findByRole("button", { name: "Start a new session" }));
  await waitFor(() => expect(select).toHaveValue("work"));
  expect(panel.queryByRole("alert")).toBeNull();
  expect(sent.filter((c) => c.method === "PUT").map((c) => (c.body as { start_new_session: boolean }).start_new_session)).toEqual([false, false, true]);
});

test("another refusal is shown and the old choice stays", async () => {
  const { panel } = await open({}, { [PUT]: () => fail(409, "agent_busy", "Alpha is working. Try again when it is idle.") });
  const select = await picker(panel);
  await waitFor(() => expect(select).toBeEnabled());
  fireEvent.change(select, { target: { value: "work" } });
  expect(await panel.findByText("Alpha is working. Try again when it is idle.")).toBeInTheDocument();
  expect(select).toHaveValue("claude");
});

test("a deleted connection is visible as a problem in the lane and the panel", async () => {
  const problem = "Its connection was deleted. Choose another one.";
  const { lane, panel } = await open({ connection: { connection_id: "gone", name: "Deleted connection", kind: "api_key", problem } });
  expect(within(lane).getByText(/Deleted connection/)).toHaveClass("badge--warn");
  expect(within(lane).getByText(problem)).toBeInTheDocument();
  expect(panel.getByText(problem)).toBeInTheDocument();
  expect(await picker(panel)).toHaveValue("gone");
});

test("a working agent keeps its connection", async () => {
  const { panel } = await open({ status: { state: "busy" } });
  expect(await picker(panel)).toBeDisabled();
  expect(panel.getByText("You can change it when the agent is idle.")).toBeInTheDocument();
});

test("an entry that MAS does not start has no connection", async () => {
  const { panel } = await open({ connection: null });
  expect(panel.queryByRole("group", { name: "Connection" })).toBeNull();
});

test("reasons are sentences, and each run in the history names what paid for it", async () => {
  const sentence = "Claude would use an API key from its settings.";
  const run = (delivery_id: string, reason: string | null, run_connection: object | null) => ({
    delivery_id, project_id: "p", target_agent_id: "alpha", caller: { kind: "owner" }, purpose: "task", state: reason ? "failed" : "completed", reason,
    thread_ref: null, run_id: null, run_connection, created_at: "2026-12-27T10:00:00Z", run_started_at: null, run_finished_at: null,
  });
  const { lane, panel } = await open({ status: { queue_paused: true, reason: `login_unclear: ${sentence}` } }, {}, [
    run("d1", "missing_reply", { connection_id: "work", name: "Work key", kind: "api_key" }),
    run("d2", null, { connection_id: "claude", name: "Claude subscription", kind: "sign_in" }),
    run("d3", null, null),
  ]);
  expect(within(lane).getByText(sentence)).toBeInTheDocument();
  expect(panel.getByText(sentence)).toBeInTheDocument();
  const rows = (await panel.findAllByRole("row")).slice(1);
  expect(rows[0]).toHaveTextContent("The run ended without an answer in the thread.Work key (API key)");
  expect(within(rows[1]).getByTitle("What paid for this run")).toHaveTextContent("Claude subscription");
  expect(within(rows[2]).queryByTitle("What paid for this run")).toBeNull();
  expect(document.body.textContent).not.toMatch(/login_unclear|missing_reply/);
});
