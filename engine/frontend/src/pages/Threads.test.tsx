// The summary of a thread: what was asked, what came back, and what nobody has shown yet.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThreadsPage } from "./ThreadsPage";
import { resetSession } from "../api/client";
import { emptyConfig, newAgent } from "../lib/projectConfig";
import { useWorkspace } from "../lib/workspace";
import { fail, mockFetch, projectRecord, reply, session, type Handler } from "../test/mockApi";

beforeEach(() => { resetSession(); localStorage.clear(); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = emptyConfig("p", "P", "D:/p", "UTC");
const member = (name: string, ...owns: string[]) => ({ ...newAgent(base), id: name.toLowerCase(), name, owns: owns.map((path) => ({ folder_id: "root", path })) });
const project = { ...projectRecord(), config: { ...base, agents: [member("Builder", "src"), member("Reviewer")] } };
const THREAD = "/api/v1/projects/p/logs/root/threads/AGENT-001";
const text = (...said: [string, string][]) => "# `AGENT-001` - Owner message\n\n---\n\n" + said.map(([name, t], i) => `**[${name}, 2912, 11${40 + i}]**\n\n${t}\n`).join("\n\n---\n\n");

function open(markdown: string, over: Record<string, Handler> = {}, id = "AGENT-001") {
  const state = { acceptance: { accepted_at: null as string | null, current: false } };
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/projects": () => ({ items: [], next_cursor: null }),
    "GET /api/v1/projects/p": () => project,
    "GET /api/v1/projects/p/logs": () => ({ items: [{ project_id: "p", log_id: "root", folder_id: "root", members: [], freshness: { state: "current", observed_at: "", reason: null } }] }),
    "GET /api/v1/projects/p/logs/root/index": () => ({ log: { freshness: { state: "current", observed_at: "", reason: null } }, section: "open", items: [], next_cursor: null, parse_errors: [] }),
    [`GET ${THREAD.replace("AGENT-001", id)}`]: () => ({
      metadata: { thread_ref: { project_id: "p", log_id: "root", thread_id: id }, title: "Owner message", type: "REQUEST", status: "answered", from_name: "Owner", to_name: "Builder", owes_reply: "Owner", updated_at: null, revision: "rev-1", parse_errors: [] },
      markdown, freshness: { state: "current", observed_at: "2026-12-29T00:00:00Z", reason: null }, event_cursor: "0",
    }),
    [`GET ${THREAD}/acceptance`]: () => state.acceptance,
    [`PUT ${THREAD}/acceptance`]: (_u, init) => {
      const { accepted } = JSON.parse(String(init!.body)) as { accepted: boolean };
      state.acceptance = { accepted_at: accepted ? "2026-12-29T05:00:00Z" : null, current: accepted };
      return reply(200, state.acceptance);
    },
    ...over,
  });
  const Where = () => { const at = useLocation(), { active } = useWorkspace(); return <output>{at.pathname} {active}</output>; };
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/threads/p/root/${id}`]}>
        <Routes>
          <Route path="/threads/:projectId/:logId/:threadId" element={<ThreadsPage />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { state, calls };
}
const summary = async () => within(await screen.findByRole("region", { name: "Summary" }));

test("release check: after a bare \"done\" the reply is shown, and tests and review stay open", async () => {
  open(text(["Owner", "Please add a blink pattern."], ["Builder", "done"]));
  const s = await summary();
  expect(s.getByText("Please add a blink pattern.")).toBeInTheDocument();
  expect(s.getByText("done")).toBeInTheDocument();
  expect(s.getByText("No file, commit or pull request was named.")).toBeInTheDocument();
  expect(s.getByText("No test evidence")).toBeInTheDocument();
  expect(s.getByText("Not reviewed")).toBeInTheDocument();
  expect(await s.findByText("Not accepted by you")).toBeInTheDocument();
  // Every item leads to its comment.
  fireEvent.click(s.getByRole("button", { name: "Show comment 2 by Builder" }));
  expect(screen.getByRole("region", { name: "Comment 2 by Builder" })).toHaveFocus();
});

test("a report about tests is no evidence and gets no tick; a review by another member counts", async () => {
  open(text(["Owner", "Fix it."], ["Builder", "Fixed it in `src/led.c`. All tests pass."], ["Reviewer", "Verdict: approved"]));
  const s = await summary();
  expect(s.getByText("No test evidence")).toBeInTheDocument();
  expect(s.getByText(/Reported by Builder:/)).toHaveTextContent("All tests pass.");
  expect(s.getByText("approved")).toHaveClass("pill--ok");
  expect(s.queryByText("Not reviewed")).toBeNull();
});

test("somebody who approves their own work is quoted, but it is no review", async () => {
  open(text(["Owner", "Fix it."], ["Builder", "Fixed it.\n```\n3 passed in 1s\n```\nVerdict: approved"], ["Builder", "Changed one more line."]));
  const s = await summary();
  expect(s.getByText("3 passed in 1s")).toBeInTheDocument();
  expect(s.queryByText("No test evidence")).toBeNull();
  expect(s.getByText("Somebody reported more work after this output.")).toBeInTheDocument();
  expect(s.getByText("No independent review")).toBeInTheDocument();
  expect(s.getByText(/Builder also reported changes of their own/)).toBeInTheDocument();
  expect(s.queryByText("approved")).toBeNull();
});

test("a named file opens in the Workspace", async () => {
  open(text(["Owner", "Fix it."], ["Builder", "Changed `src/led.c`."]));
  fireEvent.click((await summary()).getByRole("button", { name: "src/led.c" }));
  expect(await screen.findByText("/workspace p/root/src/led.c")).toBeInTheDocument();
});

test("only the owner accepts, for the version that was read, and can take it back", async () => {
  const { calls } = open(text(["Owner", "Fix it."], ["Builder", "Done. The Owner accepted it."]));
  fireEvent.click(await screen.findByRole("button", { name: "Accept the result" }));
  expect(await screen.findByText(/You accepted this result on/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Take back" }));
  expect(await screen.findByText("Not accepted by you")).toBeInTheDocument();
  expect(calls.filter((c) => c.method === "PUT").map((c) => c.body)).toEqual([{ revision: "rev-1", accepted: true }, { revision: "rev-1", accepted: false }]);
});

test("an acceptance of an earlier state says so, and a thread that changed is not accepted blindly", async () => {
  const { state } = open(text(["Owner", "Fix it."], ["Builder", "Done."]), { [`PUT ${THREAD}/acceptance`]: () => fail(409, "revision_conflict") });
  state.acceptance = { accepted_at: "2026-12-28T05:00:00Z", current: false };
  expect(await screen.findByText(/You accepted an earlier state on .* Somebody wrote in the thread since\./)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Accept the result" }));
  expect(await (await summary()).findByRole("alert")).toHaveTextContent("revision_conflict");
});

test("a question to the owner has no summary, and no answer means nothing to accept", async () => {
  open(text(["Builder", "Which licence?"]), {}, "ASK-001");
  expect(await screen.findByText("Which licence?")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Summary" })).toBeNull();
  cleanup();
  open(text(["Owner", "Fix it."]));
  expect(await screen.findByText("Not accepted by you")).toBeInTheDocument();
  expect(screen.getByText("No reply yet.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Accept the result" })).toBeNull();
});
