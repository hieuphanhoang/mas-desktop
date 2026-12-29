// The Owner's notes: written on the project page, pinned from a thread, and shown before a request is sent.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AgentsPage } from "./AgentsPage";
import { InboxPage } from "./InboxPage";
import { ProjectsPage } from "./ProjectsPage";
import { ThreadsPage } from "./ThreadsPage";
import { resetSession } from "../api/client";
import type { ProjectNote } from "../api/types";
import { FakeEventSource, agentView, fail, mockFetch, projectRecord, reply, scheduleList, session, type Handler } from "../test/mockApi";

beforeEach(() => { resetSession(); vi.stubGlobal("EventSource", FakeEventSource); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.getSelection()?.removeAllRanges(); });

const DAY = 86_400_000;
const NOTES = "/api/v1/projects/p/notes";
const ref = { project_id: "p", log_id: "main", thread_id: "AGENT-004" };
const note = (id: string, text: string, over: Partial<ProjectNote> = {}): ProjectNote => {
  const now = new Date().toISOString();
  return { note_id: id, kind: "note", text, active: true, source: null, created_at: now, updated_at: now, ...over };
};
const LONG = Array.from({ length: 40 }, (_, i) => `Line ${i + 1} of a long report.`).join("\n");
const THREAD = `# \`AGENT-004\` - Storage\n\n| | |\n|---|---|\n| **From -> To** | Owner -> Alpha |\n\n---\n\n**[Owner, 2912, 0900]**\n\nWhich database?\n\n---\n\n**[Alpha, 2912, 0910]**\n\nWe keep SQLite.\n\n---\n\n**[Alpha, 2912, 0920]**\n\n${LONG}\n`;

function open(path: string, items: ProjectNote[] = [], over: Record<string, Handler> = {}) {
  const state = { items };
  const alpha = agentView("alpha", "Alpha"), record = projectRecord();
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/capabilities": () => ({ host_platform: "windows", default_shell: "powershell", adapters: [], permission_profiles: [], global_max_parallel: 2, observed_at: "2026-12-24T00:00:00Z" }),
    "GET /api/v1/inbox": () => ({ items: [], next_cursor: null, sources: [] }),
    "GET /api/v1/attention": () => ({ items: [], next_cursor: null }),
    "GET /api/v1/projects": () => ({ items: [], next_cursor: null }),
    "GET /api/v1/projects/p": () => ({ ...record, config: { ...record.config, agents: [alpha.config], call_policy: { mode: "orchestrated", max_parallel: 2 } } }),
    "GET /api/v1/projects/p/agents": () => ({ items: [alpha], event_cursor: "0" }),
    "GET /api/v1/projects/p/lead": () => ({ agent_id: "alpha", name: "Alpha", chosen: true, problem: null }),
    "GET /api/v1/projects/p/calls": () => ({ items: [], next_cursor: null, event_cursor: "0" }),
    "GET /api/v1/projects/p/logs": () => ({ items: [{ log_id: "main", folder_id: "root", freshness: { state: "current", observed_at: "2026-12-24T00:00:00Z", reason: null } }] }),
    "GET /api/v1/projects/p/logs/main/index": () => ({ items: [], next_cursor: null, log: { log_id: "main", folder_id: "root", freshness: { state: "current", observed_at: "2026-12-24T00:00:00Z", reason: null } } }),
    "GET /api/v1/projects/p/logs/main/threads/AGENT-004": () => ({
      metadata: { thread_ref: ref, title: "Storage", type: "REQUEST", status: "open", from_name: "Owner", to_name: "Alpha", owes_reply: null, updated_at: "2026-12-29T02:20:00Z", revision: "r1", parse_errors: [] },
      markdown: THREAD, freshness: { state: "current", observed_at: "2026-12-24T00:00:00Z", reason: null }, event_cursor: "0",
    }),
    "GET /api/v1/projects/p/logs/main/threads/AGENT-004/acceptance": () => ({ accepted_at: null, current: false }),
    "GET /api/v1/projects/p/schedules": () => scheduleList(),
    [`GET ${NOTES}`]: () => ({ items: state.items, max_notes: 12, max_characters: 600 }),
    [`POST ${NOTES}`]: (_u, init) => {
      const { source, ...body } = JSON.parse(String(init!.body)) as { kind: ProjectNote["kind"]; text: string; source?: { comment: number } };
      const made = note("n9", body.text, { kind: body.kind, source: source ? { thread_ref: ref, comment: source.comment, name: "Alpha", time: "29-12 09:10" } : null });
      state.items = [made, ...state.items];
      return reply(201, made);
    },
    ...Object.fromEntries(items.flatMap((n) => [
      [`PUT ${NOTES}/${n.note_id}`, (_u: URL, init?: RequestInit) => {
        const next = { ...state.items.find((x) => x.note_id === n.note_id)!, ...JSON.parse(String(init!.body)), updated_at: new Date().toISOString() };
        state.items = state.items.map((x) => (x.note_id === n.note_id ? next : x));
        return next;
      }],
      [`DELETE ${NOTES}/${n.note_id}`, () => { state.items = state.items.filter((x) => x.note_id !== n.note_id); return { note_id: n.note_id, removed: true }; }],
    ])),
    ...over,
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/inbox" element={<InboxPage />} />
          <Route path="/agents/:projectId" element={<AgentsPage />} />
          <Route path="/projects/:projectId" element={<ProjectsPage />} />
          <Route path="/threads/:projectId/:logId/:threadId" element={<ThreadsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { sent: (route: string) => calls.filter((c) => `${c.method} ${c.url.pathname}` === route).map((c) => c.body) };
}
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const list = async () => within(await screen.findByRole("list", { name: "Notes for agents" }));

test("write, change, switch off and remove a note", async () => {
  const old = new Date(Date.now() - 40 * DAY).toISOString();
  const { sent } = open("/projects/p", [note("n1", "Run npm test.", { kind: "testing", created_at: old, updated_at: old })]);
  const row = await list();
  expect(row.getByText("Testing instruction")).toBeInTheDocument();
  expect(row.getByText("Written 5 weeks ago")).toBeInTheDocument();
  expect(row.getByText("old: is it still right?")).toBeInTheDocument();
  expect(screen.getByText("1 of 12 notes, each up to 600 characters")).toBeInTheDocument();
  expect(screen.queryByText(/may still remember/)).not.toBeInTheDocument();

  fireEvent.click(row.getByRole("button", { name: "Edit" }));
  const form = within(screen.getByRole("form", { name: "Save note" }));
  fireEvent.change(form.getByRole("textbox"), { target: { value: "x".repeat(601) } });
  expect(form.getByText(/^601 of 600 characters/)).toHaveTextContent("Shorten it");
  expect(form.getByRole("button", { name: "Save note" })).toBeDisabled();
  fireEvent.change(form.getByRole("textbox"), { target: { value: "Run npm test and paste its end. " } });
  fireEvent.click(form.getByRole("button", { name: "Save note" }));
  expect(await screen.findByText(/An agent that goes on with its session may still remember the old words/)).toHaveTextContent("Changed. The next run gets the new words.");
  expect(sent(`PUT ${NOTES}/n1`)).toEqual([{ kind: "testing", text: "Run npm test and paste its end.", active: true, updated_at: old }]);
  expect(await screen.findByText("Changed today")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("checkbox", { name: "Agents get it" }));
  await waitFor(() => expect(screen.getByRole("checkbox", { name: "Agents get it" })).not.toBeChecked());
  expect(sent(`PUT ${NOTES}/n1`)[1]).toMatchObject({ kind: "testing", text: "Run npm test and paste its end.", active: false });
  expect(await screen.findByText(/^The next run does not get this note\./)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Run npm test. Paste its end." } });
  click("Save note");
  expect(await screen.findByText(/^Changed\. Agents get this note when you switch it on\./)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "Agents get it" }));
  await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument()); // it is given again, so nothing to know
  expect(screen.getByRole("checkbox", { name: "Agents get it" })).toBeChecked();

  click("Write a note");
  const add = within(screen.getByRole("form", { name: "Add note" }));
  fireEvent.change(add.getByRole("textbox"), { target: { value: "No new packages." } });
  fireEvent.change(add.getByLabelText("Kind"), { target: { value: "constraint" } });
  fireEvent.click(add.getByRole("button", { name: "Add note" }));
  await waitFor(() => expect(sent(`POST ${NOTES}`)).toEqual([{ kind: "constraint", text: "No new packages." }]));
  expect(await screen.findByText("2 of 12 notes, each up to 600 characters")).toBeInTheDocument();

  fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[1]);
  click("Keep it");
  fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[1]);
  click("Remove note");
  await waitFor(() => expect(screen.queryByText(/Paste its end/)).not.toBeInTheDocument());
  expect(sent(`DELETE ${NOTES}/n1`)).toHaveLength(1);
  expect(await screen.findByRole("status")).toHaveTextContent("The next run does not get this note.");
});

test("a change in another window is not overwritten without a word", async () => {
  const first = note("n1", "Use SQLite.");
  let now = first;
  const { sent } = open("/projects/p", [first], {
    [`GET ${NOTES}`]: () => ({ items: [now], max_notes: 12, max_characters: 600 }),
    [`PUT ${NOTES}/n1`]: (_u, init) => (JSON.parse(String(init!.body)).updated_at === now.updated_at ? now : fail(409, "revision_conflict", "This note has other words by now.")),
  });
  await list();
  now = { ...first, text: "Use Postgres.", updated_at: new Date(Date.now() + 1000).toISOString() };
  fireEvent.click(screen.getByRole("checkbox", { name: "Agents get it" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This note has other words by now.");
  expect(await screen.findByText("Use Postgres.")).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "Agents get it" })).toBeChecked();

  click("Edit");
  now = { ...now, text: "Use MySQL.", updated_at: new Date(Date.now() + 2000).toISOString() };
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Use DuckDB." } });
  click("Save note");
  expect(await screen.findByText(/It now says:/)).toHaveTextContent("This note was changed in the meantime. It now says: Use MySQL.");
  expect(screen.getByRole("textbox")).toHaveValue("Use DuckDB.");
  click("Save note");
  await waitFor(() => expect(screen.queryByRole("form", { name: "Save note" })).not.toBeInTheDocument());
  expect(sent(`PUT ${NOTES}/n1`)[2]).toMatchObject({ text: "Use DuckDB.", updated_at: now.updated_at });
});

test("text that is being written stays, whatever else is pressed", async () => {
  open("/projects/p", [note("n1", "One."), note("n2", "Two.", { source: { thread_ref: ref, comment: 2, name: "Alpha", time: "29-12 09:10" } })]);
  await list();
  click("Write a note");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "A long text." } });
  fireEvent.click(screen.getAllByRole("checkbox", { name: "Agents get it" })[0]);
  await waitFor(() => expect(screen.getAllByRole("checkbox", { name: "Agents get it" })[0]).not.toBeChecked());
  fireEvent.click(screen.getAllByRole("button", { name: "Edit" })[0]);
  fireEvent.change(within(screen.getByRole("form", { name: "Save note" })).getByRole("textbox"), { target: { value: "One and a half." } });
  fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]);
  click("Keep it");
  fireEvent.click(screen.getByRole("link", { name: "AGENT-004" })); // the source of the other note
  await screen.findByRole("heading", { name: /AGENT-004 Storage/ });
  cleanup();
  open("/projects/p", [note("n1", "One."), note("n2", "Two.")]);
  await list();
  expect(screen.getAllByRole("textbox").map((x) => (x as HTMLTextAreaElement).value)).toEqual(["One and a half.", "A long text."]);
  for (const name of ["Save note", "Add note"]) fireEvent.click(within(screen.getByRole("form", { name })).getByRole("button", { name: "Cancel" }));
  cleanup();
  open("/projects/p", [note("n1", "One.")]);
  await list();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
});

test("a note whose answer got lost is not saved twice", async () => {
  let lost = true;
  const seen: (string | null)[] = [];
  open("/projects/p", [], {
    [`POST ${NOTES}`]: (_u, init) => {
      seen.push(new Headers(init!.headers).get("Idempotency-Key"));
      if (lost) throw new TypeError("connection lost");
      return reply(201, note("n9", "Once."));
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Write a note" }));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Once." } });
  click("Add note");
  expect(await screen.findByRole("alert")).toHaveTextContent("connection lost");
  lost = false;
  click("Add note");
  await waitFor(() => expect(screen.queryByRole("textbox")).not.toBeInTheDocument());
  expect(seen).toHaveLength(2);
  expect(seen[0]).toBe(seen[1]);
});

test("a full list says so, and a refused note stays in the form", async () => {
  open("/projects/p", Array.from({ length: 12 }, (_, i) => note(`n${i}`, `Note ${i}`)));
  await list();
  expect(screen.getByRole("button", { name: "Write a note" })).toBeDisabled();
  cleanup();
  open("/projects/p", [note("n1", "One.")], { [`POST ${NOTES}`]: () => fail(409, "too_many_notes", "A project holds at most 12 notes.") });
  await list();
  click("Write a note");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Two." } });
  click("Add note");
  expect(await screen.findByRole("alert")).toHaveTextContent("A project holds at most 12 notes.");
  expect(screen.getByRole("textbox")).toHaveValue("Two.");
});

test("a comment is pinned with its place, and the thread says that it is", async () => {
  const { sent } = open("/threads/p/main/AGENT-004");
  fireEvent.click(await screen.findByRole("button", { name: "Pin comment 2 by Alpha" }));
  const form = within(screen.getByRole("form", { name: "Pin note" }));
  expect(form.getByRole("textbox")).toHaveValue("We keep SQLite.");
  expect(form.getByLabelText("Kind")).toHaveValue("decision");
  expect(form.queryByText(/only its start/)).not.toBeInTheDocument();
  fireEvent.click(form.getByRole("button", { name: "Pin note" }));
  await waitFor(() => expect(sent(`POST ${NOTES}`)).toEqual([{ kind: "decision", text: "We keep SQLite.", source: { log_id: "main", thread_id: "AGENT-004", comment: 2 } }]));
  const pinned = await screen.findByRole("link", { name: "Pinned as decision" });
  expect(pinned).toHaveAttribute("href", "/projects/p#notes");
  expect(within(document.getElementById("comment-2")!).getByRole("link", { name: "Pinned as decision" })).toBe(pinned);

  // Of a long comment only the start; marked words take its place.
  fireEvent.click(screen.getByRole("button", { name: "Pin comment 3 by Alpha" }));
  const text = () => (screen.getByRole("textbox") as HTMLTextAreaElement).value;
  expect(text().startsWith("Line 1 of a long report.\nLine 2")).toBe(true);
  expect(text().endsWith("of a long report.")).toBe(true);
  expect(text().length).toBeLessThanOrEqual(600);
  expect(screen.getByText(/this is only its start/)).toBeInTheDocument();
  click("Cancel");
  const words = within(document.getElementById("comment-2")!).getByText("We keep SQLite.");
  window.getSelection()!.selectAllChildren(words);
  fireEvent.click(screen.getByRole("button", { name: "Pin comment 3 by Alpha" })); // marked in another comment
  expect(text()).toMatch(/^Line 1/);
  click("Cancel");
  const range = document.createRange();
  range.setStart(words.firstChild!, 3);
  range.setEnd(words.firstChild!, 14);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  click("Pin comment 2 by Alpha");
  expect(text()).toBe("keep SQLite");
  click("Cancel");
  // A triple click marks a paragraph and ends at the start of the next comment.
  range.setStart(words.firstChild!, 0);
  range.setEnd(document.getElementById("comment-3")!, 0);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  click("Pin comment 2 by Alpha");
  expect(text()).toBe("We keep SQLite.");
  expect(window.getSelection()!.toString()).toBe("We keep SQLite.");
});

test("a note leads back to its comment", async () => {
  open("/threads/p/main/AGENT-004#comment-2", [note("n1", "We keep SQLite.", { kind: "decision", source: { thread_ref: ref, comment: 2, name: "Alpha", time: "29-12 09:10" } })]);
  await waitFor(() => expect(document.getElementById("comment-2")).toHaveFocus());
  cleanup();
  open("/projects/p", [note("n1", "We keep SQLite.", { source: { thread_ref: ref, comment: 2, name: "Alpha", time: "29-12 09:10" } })]);
  expect(await screen.findByRole("link", { name: "AGENT-004" })).toHaveAttribute("href", "/threads/p/main/AGENT-004#comment-2");
  expect(screen.getByText(/Pinned today/).parentElement).toHaveTextContent("Pinned today - from AGENT-004, comment 2 by Alpha");
});

test("a request shows the notes that go with it, and its words stay as they are", async () => {
  const SEND = "POST /api/v1/projects/p/agents/alpha/message";
  const { sent } = open("/inbox?to=p", [note("n1", "We keep SQLite.", { kind: "decision" }), note("n2", "Not for agents.", { active: false })], { [SEND]: () => fail(409, "queue_full") });
  const notes = within(await screen.findByRole("region", { name: "Project notes that go with it" }));
  expect(notes.getByText("1 project note goes with it")).toBeInTheDocument();
  expect(notes.getByText("We keep SQLite.")).toBeInTheDocument();
  expect(screen.queryByText("Not for agents.")).not.toBeInTheDocument();
  expect(notes.getByRole("link", { name: "Change them" })).toHaveAttribute("href", "/projects/p#notes");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Add a column.\n\n  Keep this." } });
  click("Send to Alpha");
  await waitFor(() => expect(sent(SEND)).toEqual([{ text: "Add a column.\n\n  Keep this.", log_id: "main" }]));
});

test("a request that is being written is still there after a look at the notes", async () => {
  const SEND = "POST /api/v1/projects/p/agents/alpha/message";
  const keys: (string | null)[] = [];
  const over: Record<string, Handler> = { [SEND]: (_u, init) => { keys.push(new Headers(init!.headers).get("Idempotency-Key")); throw new TypeError("connection lost"); } };
  open("/inbox?to=p", [note("n1", "We keep SQLite.")], over);
  fireEvent.change(await screen.findByRole("textbox"), { target: { value: "Add a column." } });
  fireEvent.click(screen.getByRole("link", { name: "Change them" }));
  await list();
  cleanup();
  open("/inbox?to=p", [], over);
  expect(await screen.findByRole("textbox")).toHaveValue("Add a column.");
  click("Send to Alpha");
  expect(await screen.findByText(/No answer arrived/)).toBeInTheDocument();
  cleanup();
  open("/inbox?to=p", [], over); // the same words again keep their key, other words get a new one
  await screen.findByRole("textbox");
  click("Send to Alpha");
  await waitFor(() => expect(keys).toHaveLength(2));
  expect(keys[1]).toBe(keys[0]);
  cleanup();
  open("/inbox?to=p", [], over);
  fireEvent.change(await screen.findByRole("textbox"), { target: { value: "Add two columns." } });
  click("Send to Alpha");
  await waitFor(() => expect(keys).toHaveLength(3));
  expect(keys[2]).not.toBe(keys[0]);
  cleanup();
  open("/agents/p?agent=alpha");
  for (const [tab, label] of [["chat", "Message to Alpha"], ["call", "Note (one sentence, optional)"]] as const) {
    fireEvent.click(await screen.findByRole("button", { name: tab }));
    fireEvent.change(screen.getByLabelText(label), { target: { value: `Text of ${tab}` } });
  }
  cleanup();
  open("/agents/p?agent=alpha");
  for (const [tab, label] of [["chat", "Message to Alpha"], ["call", "Note (one sentence, optional)"]] as const) {
    fireEvent.click(await screen.findByRole("button", { name: tab }));
    expect(screen.getByLabelText(label)).toHaveValue(`Text of ${tab}`);
  }
});

test("without notes a request says so, and a relayed agent needs them by hand", async () => {
  open("/inbox?to=p");
  expect(await screen.findByText(/^No project notes go with it/)).toBeInTheDocument();
  cleanup();
  const relay = agentView("alpha", "Alpha");
  relay.config = { ...relay.config, harness: "relay", launch_mode: "manual" };
  open("/inbox?to=p", [note("n1", "We keep SQLite.")], { "GET /api/v1/projects/p/agents": () => ({ items: [relay], event_cursor: "0" }) });
  expect(await screen.findByText(/MAS does not start Alpha, so pass these notes on by hand, too/)).toBeInTheDocument();
});

test("a message and a call on the agents page show the notes too", async () => {
  open("/agents/p?agent=alpha", [note("n1", "We keep SQLite.")]);
  for (const tab of ["chat", "call"]) {
    fireEvent.click(await screen.findByRole("button", { name: tab }));
    expect(await screen.findByText("1 project note goes with it")).toBeInTheDocument();
  }
});
