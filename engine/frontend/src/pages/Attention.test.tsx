// Work that stopped, and requests to the lead of a project.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Route, Routes, MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AgentsPage } from "./AgentsPage";
import { InboxPage } from "./InboxPage";
import { ProjectsPage } from "./ProjectsPage";
import { resetSession } from "../api/client";
import { keys } from "../api/queries";
import type { AttentionItem } from "../api/types";
import { FakeEventSource, agentView, attentionItem, fail, mockFetch, projectRecord, reply, session, type Handler } from "../test/mockApi";

beforeEach(() => { resetSession(); vi.stubGlobal("EventSource", FakeEventSource); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const alpha = agentView("alpha", "Alpha"), beta = agentView("beta", "Beta"); // Beta reviews and is first in the team
const status = (v: ReturnType<typeof agentView>, over: object) => ({ ...v, status: { ...v.status, ...over } });
const record = projectRecord();
const project = { ...record, config: { ...record.config, agents: [beta.config, alpha.config], call_policy: { mode: "orchestrated", max_parallel: 2 } } };
const delivery = (over: object = {}) => ({
  delivery_id: "d9", project_id: "p", agent_id: "alpha", revision: "x", kind: "message", purpose: "task", state: "queued", reason: null,
  created_at: "2026-12-24T00:00:00Z", updated_at: "2026-12-24T00:00:00Z", thread_ref: { project_id: "p", log_id: "main", thread_id: "AGENT-009" },
  run_id: null, process_outcome: "not_started", thread_reply_observed: false, correlation_id: "c", parent_delivery_id: null, hop_count: 0, status_url: "/x", ...over,
});
const SEND = "POST /api/v1/projects/p/agents/alpha/message";
let qc: QueryClient;

function open(path: string, items: AttentionItem[] = [], over: Record<string, Handler> = {}) {
  const state = { items, lead: { agent_id: "alpha" as string | null, name: "Alpha" as string | null, chosen: true, problem: null as string | null } };
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/capabilities": () => ({ host_platform: "windows", default_shell: "powershell", adapters: [], permission_profiles: [], global_max_parallel: 2, observed_at: "2026-12-24T00:00:00Z" }),
    "GET /api/v1/inbox": () => ({ items: [], next_cursor: null, sources: [] }),
    "GET /api/v1/attention": () => ({ items: state.items, next_cursor: null }),
    "GET /api/v1/projects": () => ({ items: [{ project_id: "p", name: "P", root: "D:/p", revision: "r1", scaffold_state: "applied", agent_count: 2, active_run_count: 0 }], next_cursor: null }),
    "GET /api/v1/projects/p": () => project,
    "GET /api/v1/projects/p/agents": () => ({ items: [beta, alpha], event_cursor: "0" }),
    "GET /api/v1/projects/p/lead": () => state.lead,
    "PUT /api/v1/projects/p/lead": (_u, init) => {
      const { agent_id } = JSON.parse(String(init!.body)) as { agent_id: string | null };
      state.lead = { agent_id: agent_id ?? "beta", name: agent_id === "alpha" ? "Alpha" : "Beta", chosen: !!agent_id, problem: null };
      state.items = state.items.filter((e) => e.kind !== "lead_missing");
      return state.lead;
    },
    "GET /api/v1/projects/p/calls": () => ({ items: [], next_cursor: null, event_cursor: "0" }),
    "GET /api/v1/projects/p/calls/d9": () => delivery(),
    "GET /api/v1/projects/p/runs/run-1/output": () => ({ run_id: "run-1", chunks: [{ offset: "0", stream: "stdout", text: "it stopped here" }], next_offset: "1", eof: true, expires_at: "2027-01-01T00:00:00Z" }),
    [SEND]: () => reply(202, delivery()),
    ...over,
  });
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/inbox" element={<InboxPage />} />
          <Route path="/agents/:projectId" element={<AgentsPage />} />
          <Route path="/projects/:projectId" element={<ProjectsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { state, to: (route: string) => calls.filter((c) => `${c.method} ${c.url.pathname}` === route) };
}
/** What the next check of the list brings. */
const refresh = () => act(() => qc.invalidateQueries({ queryKey: keys.attention }));
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const form = () => within(screen.getByRole("form", { name: "Request to the lead" }));
const box = () => form().getByRole("textbox") as HTMLTextAreaElement;

test("release check: the request names the lead, not the first in the team, and is sent once and unchanged while it works", async () => {
  const busy = status(alpha, { state: "busy", active_run_id: "run-0" });
  const { to } = open("/inbox", [], { "GET /api/v1/projects/p/agents": () => ({ items: [beta, busy], event_cursor: "0" }) });
  fireEvent.click(await screen.findByRole("button", { name: "New request" }));
  expect(await screen.findByText(/lead of P/)).toHaveTextContent("(lead of P)");
  expect(form().getByText("Alpha", { selector: "strong" })).toBeInTheDocument();
  expect(form().getByText("Alpha is working. Your request waits until the work before it is done.")).toBeInTheDocument();
  const text = "Please check the tests.\n\n  Keep *this* spacing.";
  fireEvent.change(box(), { target: { value: text } });
  click("Send to Alpha");
  expect(await screen.findByText("It starts when the work before it is done.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "AGENT-009" })).toHaveAttribute("href", "/threads/p/main/AGENT-009");
  expect(within(screen.getByRole("status")).getByText("queued")).toBeInTheDocument();
  expect(to(SEND).map((c) => c.body)).toEqual([{ text, log_id: "main" }]);
  expect(to("POST /api/v1/projects/p/agents/beta/message")).toHaveLength(0);
  expect(box()).toHaveValue("");
});

test("release check: a missing reply is one entry, and its link opens the run", async () => {
  open("/inbox", [attentionItem()]);
  const list = await screen.findByRole("list", { name: "Needs attention" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(1);
  fireEvent.click(within(list).getByRole("button", { name: /Alpha did not reply/ }));
  expect(screen.getByRole("link", { name: "AGENT-001" })).toHaveAttribute("href", "/threads/p/main/AGENT-001");
  fireEvent.click(screen.getByRole("link", { name: "Open the run" }));
  expect(await screen.findByRole("complementary", { name: "Alpha panel" })).toBeInTheDocument();
  expect(await screen.findByText("it stopped here")).toBeInTheDocument();
});

test("the follow-up goes to the lead, and the owner sees every word of it before", async () => {
  const { to } = open("/inbox", [attentionItem({ agent_id: "beta", agent_name: "Beta" })]);
  fireEvent.click(await screen.findByRole("button", { name: /Beta did not reply/ }));
  await waitFor(() => expect(box()).toHaveValue("About AGENT-001 (Beta): "));
  fireEvent.change(box(), { target: { value: "About AGENT-001 (Beta): please take over." } });
  click("Send to Alpha");
  await screen.findByRole("status");
  expect(to(SEND).map((c) => c.body)).toEqual([{ text: "About AGENT-001 (Beta): please take over.", log_id: "main" }]);
});

test("an answer that never came is checked with the identical request, and never sent again when nobody knows", async () => {
  let n = 0;
  const { to } = open("/inbox?to=p", [], { [SEND]: () => { n += 1; if (n === 1) throw new TypeError("offline"); return fail(409, "uncertain"); } });
  await screen.findByText(/lead of P/);
  fireEvent.change(box(), { target: { value: "Once" } });
  click("Send to Alpha");
  await screen.findByText(/No answer arrived/);
  expect(box()).toBeDisabled();
  click("Check delivery");
  await screen.findByText(/does not send it again/);
  const [first, second] = to(SEND);
  expect(second.body).toEqual(first.body);
  expect(second.headers.get("Idempotency-Key")).toBe(first.headers.get("Idempotency-Key"));
  expect(screen.getByRole("button", { name: "Send to Alpha" })).toBeDisabled();
});

test("a request that is written but not queued is not sent again before the owner has looked", async () => {
  let n = 0;
  const { to } = open("/inbox?to=p", [], { [SEND]: () => (n++ ? reply(202, delivery()) : fail(409, "not_queued", "The request is written in AGENT-009, but its agent does not get it.")) });
  await screen.findByText(/lead of P/);
  fireEvent.change(box(), { target: { value: "Once" } });
  click("Send to Alpha");
  await screen.findByText(/is written in AGENT-009/);
  expect(screen.getByText(/may be in a thread already, so MAS does not send it again/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send to Alpha" })).toBeDisabled();
  // Back from the thread the words are still there, and sending them now is a new request.
  cleanup();
  const again = open("/inbox?to=p", [], { [SEND]: () => reply(202, delivery()) });
  await screen.findByText(/lead of P/);
  expect(box()).toHaveValue("Once");
  click("Send to Alpha");
  await waitFor(() => expect(again.to(SEND)).toHaveLength(1));
  expect(again.to(SEND)[0].headers.get("Idempotency-Key")).not.toBe(to(SEND)[0].headers.get("Idempotency-Key"));
});

test("a lead that cannot work now is named with the reason, and nothing can be sent", async () => {
  open("/inbox?to=p", [], { "GET /api/v1/projects/p/agents": () => ({ items: [beta, status(alpha, { state: "unknown" })], event_cursor: "0" }) });
  expect(await screen.findByText(/Alpha cannot get a request now: session state unknown/)).toBeInTheDocument();
  fireEvent.change(box(), { target: { value: "x" } });
  expect(screen.getByRole("button", { name: "Send to Alpha" })).toBeDisabled();
});

test("a follow-up that is being written survives a new try, a solved problem and a missing answer", async () => {
  let offline = true;
  const { state, to } = open("/inbox", [attentionItem()], { [SEND]: () => { if (offline) throw new TypeError("offline"); return reply(202, delivery()); } });
  fireEvent.click(await screen.findByRole("button", { name: /Alpha did not reply/ }));
  await waitFor(() => expect(box()).toHaveValue("About AGENT-001 (Alpha): "));
  fireEvent.change(box(), { target: { value: "A long text" } });
  // The agent tried again and failed: another entry for the same thread.
  state.items = [attentionItem({ attention_id: "e2", kind: "run_failed", delivery_id: "d2", run_id: "run-2", reason: "run_timeout" })];
  await refresh();
  expect(await screen.findByText(/The run took longer than the project allows/)).toBeInTheDocument();
  expect(box()).toHaveValue("A long text");
  expect(screen.getByRole("listitem")).toHaveClass("list__item--on");
  // Its sign-in was lost: the queue is paused now, and the text is still there.
  state.items = [attentionItem({ attention_id: "e3", kind: "queue_paused", delivery_id: "d3", run_id: null, reason: "sign_in_needed: Sign in to Claude." })];
  await refresh();
  expect(await screen.findByRole("heading", { name: "The queue of Alpha is paused" })).toBeInTheDocument();
  expect(box()).toHaveValue("A long text");
  click("Send to Alpha");
  await screen.findByText(/No answer arrived/);
  state.items = [];
  await refresh();
  expect(await screen.findByText(/No longer open/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
  offline = false;
  click("Check delivery");
  await waitFor(() => expect(to(SEND)).toHaveLength(2));
  const [first, second] = to(SEND);
  expect(second.body).toEqual(first.body);
  expect(second.headers.get("Idempotency-Key")).toBe(first.headers.get("Idempotency-Key"));
});

test("work of an agent that left the team has no links to that agent", async () => {
  open("/inbox", [attentionItem({ kind: "run_failed", agent_id: "gone", agent_name: "gone", run_id: null, reason: "not_found" })]);
  fireEvent.click(await screen.findByRole("button", { name: /A request for gone did not start/ }));
  expect(await screen.findByText("gone (no longer in this team)")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "gone" })).toBeNull();
  await waitFor(() => expect(box()).toHaveValue("About AGENT-001 (gone): "));
});

test("a paused queue is resumed from its entry; then the entry says that it is no longer open", async () => {
  const RESUME = "POST /api/v1/projects/p/agents/alpha/resume-queue";
  const paused = attentionItem({ kind: "queue_paused", run_id: null, reason: "sign_in_needed: Sign in to Claude.", waiting_count: 1 });
  const { state, to } = open("/inbox", [paused], { [RESUME]: () => { state.items = []; return reply(200, alpha.status); } });
  fireEvent.click(await screen.findByRole("button", { name: /The queue of Alpha is paused/ }));
  expect(screen.getByText(/Sign in to Claude\. The queue was paused/)).toBeInTheDocument();
  expect(screen.getByText("it never started")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open Connections" })).toHaveAttribute("href", "/connections");
  state.items = [{ ...paused, attention_id: "e2", waiting_count: 2 }]; // one more request came in: still the same stop
  click("Resume queue");
  expect(await screen.findByText(/No longer open/)).toBeInTheDocument();
  expect(to(RESUME)).toHaveLength(1);
});

test("dismissing hides one entry and nothing else", async () => {
  const DISMISS = "POST /api/v1/attention/e1/dismiss";
  const other = attentionItem({ attention_id: "e2", kind: "log_unavailable", agent_id: null, agent_name: null, thread_ref: null, thread_title: null, log_id: "main", delivery_id: null, run_id: null, reason: "Its file INDEX.md is missing.", since: null });
  const { state, to } = open("/inbox", [attentionItem(), other], { [DISMISS]: () => { state.items = [other]; return reply(200, { attention_id: "e1", dismissed: true }); } });
  fireEvent.click(await screen.findByRole("button", { name: /Alpha did not reply/ }));
  click("Dismiss");
  await waitFor(() => expect(screen.queryByRole("button", { name: /Alpha did not reply/ })).toBeNull());
  expect(to(DISMISS)).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: /The log main cannot be read/ }));
  expect(screen.getByRole("link", { name: "Open project" })).toHaveAttribute("href", "/projects/p");
});

test("a lead that left the team is asked for again, right in the entry", async () => {
  const gone = { agent_id: null, name: null, chosen: true, problem: "Gamma is no longer in this team. Choose a new lead." };
  const entry = attentionItem({ kind: "lead_missing", agent_id: null, agent_name: null, thread_ref: null, thread_title: null, delivery_id: null, run_id: null, reason: gone.problem, since: null });
  const { state, to } = open("/inbox", [entry]);
  state.lead = gone;
  fireEvent.click(await screen.findByRole("button", { name: /This project needs a new lead/ }));
  fireEvent.change(await screen.findByLabelText("Lead"), { target: { value: "alpha" } });
  expect(await screen.findByText(/No longer open/)).toBeInTheDocument();
  expect(await screen.findByLabelText("Lead")).toHaveValue("alpha");
  expect(to("PUT /api/v1/projects/p/lead").map((c) => c.body)).toEqual([{ agent_id: "alpha" }]);
});

test("the project page shows and changes the lead, and leads to the request form", async () => {
  const { state, to } = open("/projects/p");
  state.lead = { agent_id: "beta", name: "Beta", chosen: false, problem: null };
  const select = await screen.findByLabelText("Lead") as HTMLSelectElement;
  expect(select.selectedOptions[0]).toHaveTextContent("the first member with a log (Beta)");
  expect(screen.getByText(/another order of the team can change who gets them/)).toBeInTheDocument();
  fireEvent.change(select, { target: { value: "alpha" } });
  await waitFor(() => expect(select).toHaveValue("alpha"));
  expect(screen.queryByText(/another order of the team/)).toBeNull();
  fireEvent.change(select, { target: { value: "" } });
  await waitFor(() => expect(to("PUT /api/v1/projects/p/lead").map((c) => c.body)).toEqual([{ agent_id: "alpha" }, { agent_id: null }]));
  fireEvent.click(screen.getByRole("link", { name: "Write to the lead" }));
  expect(await screen.findByRole("form", { name: "Request to the lead" })).toBeInTheDocument();
});
