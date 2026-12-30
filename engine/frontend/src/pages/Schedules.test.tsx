// Requests that MAS sends by itself: written and checked on the project page, and what the Inbox tells about them.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { InboxPage } from "./InboxPage";
import { ProjectsPage } from "./ProjectsPage";
import { resetSession } from "../api/client";
import type { AttentionItem, Delivery, Schedule, ScheduleSetup } from "../api/types";
import { forgetDrafts } from "../lib/draft";
import { when } from "../lib/schedules";
import { FakeEventSource, agentView, attentionItem, fail, mockFetch, projectRecord, reply, scheduleList, session, type Handler } from "../test/mockApi";

beforeEach(() => { resetSession(); forgetDrafts(); vi.stubGlobal("EventSource", FakeEventSource); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const BASE = "/api/v1/projects/p/schedules";
const NEXT = "2027-01-04T02:00:00Z";
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;

const schedule = (over: Partial<Schedule> = {}): Schedule => ({
  schedule_id: "s1", project_id: "p", title: "Review the last changes.", text: "Review the last changes.", repeats: "weekly", weekday: 1, local_time: "09:00",
  time_zone: zone, state: "paused", changed: [], next_run_at: NEXT, setup_id: "setup-1", last_run: null, created_at: "2026-12-29T00:00:00Z", updated_at: "2026-12-29T00:00:00Z", ...over,
});
const delivery = (over: Partial<Delivery> = {}) => ({
  delivery_id: "d1", project_id: "p", agent_id: "alpha", revision: "r", kind: "message", purpose: "task", state: "queued", reason: null,
  created_at: NEXT, updated_at: NEXT, thread_ref: { project_id: "p", log_id: "main", thread_id: "AGENT-007" }, run_id: null, process_outcome: "not_started",
  thread_reply_observed: false, correlation_id: "d1", parent_delivery_id: null, hop_count: 0, status_url: "/api/v1/projects/p/calls/d1", ...over,
}) as Delivery;
const byHand = (d: Delivery): Schedule["last_run"] => ({ planned_at: null, at: "2026-12-29T02:00:00Z", state: "sent", reason: null, missed_count: 0, delivery: d });
const SETUP: Partial<ScheduleSetup> = {
  connection: { connection_id: "work", name: "Work key", kind: "api_key" },
  notes: [{ note_id: "n1", kind: "testing", text: "Run npm test.", active: true, source: null, created_at: "2026-12-29T00:00:00Z", updated_at: "2026-12-29T00:00:00Z" }],
};

function open(path: string, items: Schedule[] = [], over: Record<string, Handler> = {}, setup: Partial<ScheduleSetup> = {}) {
  const state = { items, setup: { ...SETUP, ...setup } };
  const alpha = agentView("alpha", "Alpha"), record = projectRecord();
  const set = (id: string, change: Partial<Schedule>) => {
    state.items = state.items.map((s) => (s.schedule_id === id ? { ...s, ...change } : s));
    return state.items.find((s) => s.schedule_id === id);
  };
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/inbox": () => ({ items: [], next_cursor: null, sources: [] }),
    "GET /api/v1/attention": () => ({ items: [], next_cursor: null }),
    "GET /api/v1/projects/p": () => ({ ...record, config: { ...record.config, agents: [alpha.config], call_policy: { mode: "orchestrated", max_parallel: 2 } } }),
    "GET /api/v1/projects/p/agents": () => ({ items: [alpha], event_cursor: "0" }),
    "GET /api/v1/projects/p/lead": () => ({ agent_id: "alpha", name: "Alpha", chosen: true, problem: null }),
    "GET /api/v1/projects/p/notes": () => ({ items: [], max_notes: 12, max_characters: 600 }),
    "GET /api/v1/projects/p/calls/d1": () => delivery(),
    [`GET ${BASE}`]: () => scheduleList(state.items, state.setup),
    [`POST ${BASE}`]: (_u, init) => {
      const made = schedule({ schedule_id: "s9", ...JSON.parse(String(init!.body)) });
      state.items = [...state.items, made];
      return reply(201, made);
    },
    ...Object.fromEntries(["s1", "s9"].flatMap((id) => [
      [`PUT ${BASE}/${id}`, (_u: URL, init?: RequestInit) => set(id, { ...JSON.parse(String(init!.body)), state: "paused", updated_at: "2026-12-29T09:00:00Z" })],
      [`DELETE ${BASE}/${id}`, () => { state.items = state.items.filter((s) => s.schedule_id !== id); return { schedule_id: id, deleted: true }; }],
      [`POST ${BASE}/${id}/enable`, () => reply(200, set(id, { state: "enabled", changed: [] }))],
      [`POST ${BASE}/${id}/pause`, () => reply(200, set(id, { state: "paused", changed: [] }))],
      [`POST ${BASE}/${id}/run`, () => set(id, { last_run: byHand(delivery()) })],
    ])),
    ...over,
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:projectId" element={<ProjectsPage />} />
          <Route path="/inbox" element={<InboxPage />} />
          <Route path="*" element={<div>another page</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { state, sent: (request: string) => calls.filter((c) => `${c.method} ${c.url.pathname}` === request).map((c) => c.body) };
}

const card = async (words = "Review the last changes.") => within((await screen.findByText(words)).closest("li")!);

test("a request is saved with its time, checked with everything a run uses, tried once and enabled", async () => {
  const { sent } = open("/projects/p");
  fireEvent.click(await screen.findByRole("button", { name: "Schedule a request" }));
  const form = within(screen.getByRole("form", { name: "Save schedule" }));
  expect(form.getByText(new RegExp(`in the time zone of the project, ${zone}`))).toBeInTheDocument();
  fireEvent.change(form.getByRole("textbox"), { target: { value: "Review the last changes.\n  Keep this." } });
  fireEvent.change(form.getByLabelText("When"), { target: { value: "5" } });
  fireEvent.change(form.getByLabelText("At"), { target: { value: "17:30" } });
  fireEvent.click(form.getByRole("button", { name: "Save schedule" }));
  const item = within((await screen.findByText("Every Friday at 17:30")).closest("li")!);
  expect(sent(`POST ${BASE}`)).toEqual([{ text: "Review the last changes.\n  Keep this.", repeats: "weekly", weekday: 5, local_time: "17:30" }]);
  expect(item.getByText("paused")).toBeInTheDocument();
  expect(item.queryByRole("button", { name: "Run now" })).toBeNull(); // first the check

  fireEvent.click(item.getByRole("button", { name: "Check and enable" }));
  const check = within(item.getByRole("region", { name: "Check before you enable it" }));
  for (const text of [when(NEXT, zone), "Alpha, the lead of this project", "gpt-6-astra, effort high (codex)", "Run npm test.", "1 project note goes"])
    expect(check.getByText(text, { exact: false })).toBeInTheDocument();
  expect(check.getByText(/^Work key \(API key\)\. It is no subscription/)).toBeInTheDocument();
  expect(check.getByText(/It has not run yet\. You can run it once first/)).toBeInTheDocument();
  fireEvent.click(check.getByRole("button", { name: "Run once now" }));
  expect(await item.findByRole("link", { name: "AGENT-007" })).toHaveAttribute("href", "/threads/p/main/AGENT-007");
  expect(check.getByRole("button", { name: "Run once now" })).toBeDisabled(); // it waits, and one is enough
  expect(sent(`POST ${BASE}/s9/run`)).toEqual([{ setup_id: "setup-1" }]);

  fireEvent.click(check.getByRole("button", { name: "Enable" }));
  expect(await item.findByText(`Next run: ${when(NEXT, zone)}`)).toBeInTheDocument();
  expect(sent(`POST ${BASE}/s9/enable`)).toEqual([{ setup_id: "setup-1" }]);
  expect(item.queryByRole("region")).toBeNull();
});

test("a setup that changed under the owner's eyes is not enabled, and the check shows the new one", async () => {
  const { state } = open("/projects/p", [schedule()], {
    [`POST ${BASE}/s1/enable`]: () => { state.setup = { ...state.setup, model: "gpt-7" }; return fail(409, "setup_changed", "The setup has changed since this page showed it. Look at it again."); },
  });
  const item = await card();
  fireEvent.click(item.getByRole("button", { name: "Check and enable" }));
  fireEvent.click(item.getByRole("button", { name: "Enable" }));
  expect(await item.findByText(/Look at it again/)).toBeInTheDocument();
  expect(await item.findByText("gpt-7, effort high (codex)")).toBeInTheDocument();
  expect(item.getByText("paused")).toBeInTheDocument();
});

test("a schedule whose setup changed says what changed, and offers no run before it is approved", async () => {
  const waiting = { planned_at: "2026-12-28T02:00:00Z", at: "2026-12-28T02:00:01Z", state: "sent" as const, reason: null, missed_count: 0, delivery: delivery({ reason: "schedule_changed" }) };
  const { sent } = open("/projects/p", [schedule({ state: "changed", changed: ["notes", "model"], last_run: waiting })],
    { "GET /api/v1/projects/p/calls/d1": () => waiting.delivery });
  const item = await card();
  expect(item.getByRole("status")).toHaveTextContent("Nothing is sent, because the notes and a model changed since you enabled it. Its last request waits for you, too.");
  expect(item.queryByRole("button", { name: "Run now" })).toBeNull();
  fireEvent.click(item.getByRole("button", { name: "Check and enable" }));
  expect(item.queryByRole("button", { name: "Run once now" })).toBeNull();
  expect(item.getByText("The request that waits goes on as soon as you enable it.")).toBeInTheDocument();
  fireEvent.click(item.getByRole("button", { name: "Enable" }));
  expect(await item.findByText("enabled")).toBeInTheDocument();
  expect(item.getByRole("button", { name: "Run now" })).toBeDisabled();
  fireEvent.click(item.getByRole("button", { name: "Pause" }));
  expect(await item.findByText("paused")).toBeInTheDocument();
  expect(sent(`POST ${BASE}/s1/pause`)).toEqual([undefined]);
});

test("a request that was started once and is held can be checked and run, or taken back", async () => {
  const waiting = { planned_at: null, at: "2026-12-28T02:00:01Z", state: "sent" as const, reason: null, missed_count: 0, delivery: delivery({ reason: "schedule_changed" }) };
  const { sent } = open("/projects/p", [schedule({ changed: ["role_files"], last_run: waiting })], { "GET /api/v1/projects/p/calls/d1": () => waiting.delivery });
  const item = await card();
  expect(item.getByRole("status")).toHaveTextContent("Its request waits for you, because a role file changed since you started it.");
  fireEvent.click(item.getByRole("button", { name: "Check and enable" }));
  expect(item.getByText("The request that waits goes on as soon as you run it once or enable the schedule.")).toBeInTheDocument();
  fireEvent.click(item.getByRole("button", { name: "Run once now" }));
  await waitFor(() => expect(sent(`POST ${BASE}/s1/run`)).toEqual([{ setup_id: "setup-1" }]));
  fireEvent.click(item.getByRole("button", { name: "Close" }));
  fireEvent.click(item.getByRole("button", { name: "Take it back" }));
  await waitFor(() => expect(sent(`POST ${BASE}/s1/pause`)).toEqual([undefined]));
});

test("a request that waits for the former lead is not sent to the new one", async () => {
  const waiting = { planned_at: "2026-12-28T02:00:00Z", at: "2026-12-28T02:00:01Z", state: "sent" as const, reason: null, missed_count: 0, delivery: delivery({ agent_id: "beta" }) };
  open("/projects/p", [schedule({ state: "changed", changed: ["lead"], last_run: waiting })]);
  const item = await card();
  fireEvent.click(item.getByRole("button", { name: "Check and enable" }));
  expect(item.getByText(/was for another lead\. It is taken back/)).toBeInTheDocument();
});

test("a new note is seen at once by the schedule on the same page", async () => {
  const { state } = open("/projects/p", [schedule({ state: "enabled" })], {
    "POST /api/v1/projects/p/notes": () => {
      state.items = [schedule({ state: "changed", changed: ["notes"] })];
      return reply(201, { note_id: "n2", kind: "note", text: "Be brief.", active: true, source: null, created_at: NEXT, updated_at: NEXT });
    },
  });
  await card();
  fireEvent.click(screen.getByRole("button", { name: "Write a note" }));
  const form = within(screen.getByRole("form", { name: "Add note" }));
  fireEvent.change(form.getByRole("textbox"), { target: { value: "Be brief." } });
  fireEvent.click(form.getByRole("button", { name: "Add note" }));
  expect(await screen.findByText(/because the notes changed since you enabled it/)).toBeInTheDocument();
});

test("a login that opencode keeps can be a key, so the check does not promise a quota", async () => {
  open("/projects/p", [schedule()], {}, { harness: "opencode", connection: { connection_id: "opencode", name: "Logins stored in opencode", kind: "sign_in" } });
  const item = await card();
  fireEvent.click(item.getByRole("button", { name: "Check and enable" }));
  expect(item.getByText("Logins stored in opencode. They can be a subscription, or a key whose provider bills every run.")).toBeInTheDocument();
});

test("without a lead nothing can be scheduled, but what was scheduled before can still be deleted", async () => {
  const nobody = { agent_id: null, name: null, harness: null, model: null, effort: null, connection: null, notes: [], problem: "no_lead" };
  const record = { ...projectRecord(), config: { ...projectRecord().config, agents: [], call_policy: { mode: "manual", max_parallel: 1 } } };
  const none = { "GET /api/v1/projects/p": () => record, "GET /api/v1/projects/p/agents": () => ({ items: [], event_cursor: "0" }) };
  open("/projects/p", [], none, nobody);
  expect(await screen.findByText("This project has no lead that can get requests.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Schedule a request" })).toBeNull();
  cleanup();
  resetSession();
  open("/projects/p", [schedule({ state: "changed", changed: ["lead", "team"] })], none, nobody);
  const item = await card();
  fireEvent.click(item.getByRole("button", { name: "Delete" }));
  fireEvent.click(item.getByRole("button", { name: "Delete schedule" }));
  expect(await screen.findByText("This project has no lead that can get requests.")).toBeInTheDocument();
});

test("what cannot run now cannot be enabled, and the reason is there", async () => {
  open("/projects/p", [schedule()], {}, { problem: "connection_problem: The connection of this agent was deleted. Choose another one.", connection: null, notes: [] });
  const item = await card();
  fireEvent.click(item.getByRole("button", { name: "Check and enable" }));
  expect(item.getByText(/It cannot run now\. The connection of this agent was deleted/)).toBeInTheDocument();
  expect(item.getByText(/No project notes go with it/)).toBeInTheDocument();
  expect(item.getByRole("button", { name: "Enable" })).toBeDisabled();
  expect(item.getByRole("button", { name: "Run once now" })).toBeDisabled();
});

test("a change is written from what the owner saw, and deleting is asked first", async () => {
  const { sent } = open("/projects/p", [schedule({ state: "enabled" })]);
  let item = await card();
  fireEvent.click(item.getByRole("button", { name: "Edit" }));
  expect(screen.getByText(/A change pauses it/)).toBeInTheDocument();
  const form = within(screen.getByRole("form", { name: "Save changes" }));
  expect(form.getByLabelText("When")).toHaveValue("1");
  fireEvent.change(form.getByLabelText("When"), { target: { value: "0" } });
  fireEvent.click(form.getByRole("button", { name: "Save changes" }));
  await screen.findByText("Every day at 09:00");
  expect(sent(`PUT ${BASE}/s1`)).toEqual([{ text: "Review the last changes.", repeats: "daily", weekday: null, local_time: "09:00", updated_at: "2026-12-29T00:00:00Z" }]);
  item = await card();
  expect(item.getByText("paused")).toBeInTheDocument();
  fireEvent.click(item.getByRole("button", { name: "Delete" }));
  expect(sent(`DELETE ${BASE}/s1`)).toHaveLength(0);
  fireEvent.click(item.getByRole("button", { name: "Delete schedule" }));
  expect(await screen.findByText("Nothing is scheduled.")).toBeInTheDocument();
});

test("a request that got no answer is repeated with the same key, so it is sent once", async () => {
  const keys: (string | null)[] = [];
  let tries = 0;
  open("/projects/p", [schedule({ state: "enabled" })], {
    [`POST ${BASE}/s1/run`]: (_u, init) => {
      keys.push(new Headers(init!.headers).get("Idempotency-Key"));
      if (tries++ === 0) throw new TypeError("Failed to fetch");
      return schedule({ state: "enabled", last_run: byHand(delivery()) });
    },
  });
  const item = await card();
  fireEvent.click(item.getByRole("button", { name: "Run now" }));
  await item.findByText(/Failed to fetch/);
  fireEvent.click(item.getByRole("button", { name: "Run now" }));
  await waitFor(() => expect(keys).toHaveLength(2));
  expect(keys[0]).toBe(keys[1]);
});

const missed = (over: Partial<Schedule["last_run"] & object> = {}): AttentionItem => {
  const last_run = { planned_at: "2026-12-28T02:00:00Z", at: "2026-12-28T05:00:00Z", state: "missed" as const, reason: null, missed_count: 1, delivery: null, ...over };
  return attentionItem({ kind: "run_missed", agent_id: null, agent_name: null, thread_ref: null, thread_title: null, delivery_id: null, run_id: null, reason: last_run.reason,
    since: last_run.planned_at, schedule: schedule({ state: "enabled", last_run }) });
};

test("a missed run is one entry, and the owner decides whether it runs", async () => {
  let items = [missed({ missed_count: 3 })];
  const { sent } = open("/inbox", [], {
    "GET /api/v1/attention": () => ({ items, next_cursor: null }),
    [`POST ${BASE}/s1/run`]: () => { items = []; return schedule({ state: "enabled", last_run: byHand(delivery()) }); },
  });
  fireEvent.click(await screen.findByRole("button", { name: /A scheduled request was missed/ }));
  const pane = within(screen.getByRole("article", { name: "A scheduled request was missed" }));
  expect(pane.getByText(/"Review the last changes\." was planned for .+ That is the last of 3 times that passed\. MAS was closed then, or the computer slept\. Nothing was sent, so no quota was used\./)).toBeInTheDocument();
  expect(pane.getByRole("link", { name: "Open the schedule" })).toHaveAttribute("href", "/projects/p#schedules");
  expect(sent(`POST ${BASE}/s1/run`)).toHaveLength(0);
  fireEvent.click(pane.getByRole("button", { name: "Run it now" }));
  expect(await pane.findByRole("link", { name: "AGENT-007" })).toBeInTheDocument();
  expect(sent(`POST ${BASE}/s1/run`)).toEqual([{ setup_id: "setup-1" }]);
  expect(await pane.findByText(/No longer open/)).toBeInTheDocument();
});

test("a planned request that could not be sent gives its reason", async () => {
  open("/inbox", [], { "GET /api/v1/attention": () => ({ items: [missed({ state: "not_sent", missed_count: 0, reason: "log_unavailable" })], next_cursor: null }) });
  fireEvent.click(await screen.findByRole("button", { name: /A scheduled request was not sent/ }));
  expect(screen.getByText(/The log of the project cannot be read\. Is its folder still there\? Nothing was sent/)).toBeInTheDocument();
});

test("a schedule that waits for approval leads to its check", async () => {
  const entry = attentionItem({ kind: "schedule_changed", agent_id: null, agent_name: null, thread_ref: null, thread_title: null, delivery_id: null, run_id: null, reason: null, since: null,
    schedule: schedule({ state: "changed", changed: ["connection"] }) });
  open("/inbox", [], { "GET /api/v1/attention": () => ({ items: [entry], next_cursor: null }) });
  fireEvent.click(await screen.findByRole("button", { name: /A scheduled request waits for your approval/ }));
  expect(screen.getByText(/any more, because a connection changed since you enabled it/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Check it" })).toHaveAttribute("href", "/projects/p#schedules");
});
