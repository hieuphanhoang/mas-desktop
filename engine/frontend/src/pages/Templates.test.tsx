// Saved teams: kept from the editor, used for another folder in Quick Task.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ProjectsPage } from "./ProjectsPage";
import { QuickTaskPage } from "./QuickTaskPage";
import { resetSession } from "../api/client";
import type { Connection, ProjectConfig, TemplateDraft } from "../api/types";
import { emptyConfig, newAgent } from "../lib/projectConfig";
import { Wrap, connections, fail, hostCapabilities, mockFetch, reply, session, type Handler } from "../test/mockApi";

beforeEach(() => { resetSession(); sessionStorage.clear(); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const ROOT = "D:/work/second";
const ref = (path: string, folder_id = "root") => ({ folder_id, path });
function team(root = ROOT): ProjectConfig {
  const c = emptyConfig("second", "second", root, "UTC");
  c.levels = [{ id: "team", label: "Team", order: 0 }];
  c.agents = [
    { ...newAgent(c), id: "builder", name: "Builder", role: "Builds it.", model: "claude-model", effort: "high", owns: [ref("src")] },
    { ...newAgent(c, "codex"), id: "reviewer", name: "Reviewer", role: "Checks it.", model: "codex-model", owns: [] },
  ];
  c.guard_policy.protected_paths = [ref(".git"), ref(".agents")];
  return c;
}
const saved = (over: Partial<TemplateDraft> = {}): TemplateDraft => {
  const config = team();
  return {
    template: {
      template_id: "t1", name: "Web team", saved_from: "First project", created_at: "2026-12-29T05:00:00Z", updated_at: "2026-12-29T05:00:00Z", lead_agent_id: "reviewer",
      agents: config.agents.map((a) => ({ id: a.id, name: a.name, role: a.role, harness: a.harness, model: a.model, effort: a.effort ?? null, connection: { connection_id: a.harness, name: `${a.harness} sign-in`, kind: "sign_in" } })),
    },
    config, warnings: [],
    folders: [{ agent_id: "builder", use: "edits", path: "src", problem: null }, { agent_id: "reviewer", use: "edits", path: "tests", problem: "missing" }],
    connections: [
      { agent_id: "builder", connection: { connection_id: "claude", name: "Claude subscription", kind: "sign_in" }, problem: null },
      { agent_id: "reviewer", connection: { connection_id: "gone", name: "Team key", kind: "api_key" }, problem: 'The connection "Team key" does not exist any more.' },
    ],
    ...over,
  };
};
const inspection = { root: ROOT, suggested_id: "second", suggested_name: "second", top_level_entries: ["docs", "src"], warnings: [], has_handoff: false,
  presets: [{ id: "solo", label: "Solo", description: "One builder.", warnings: [], config: { ...team(), agents: [team().agents[0]] } }] };
const record = (config: unknown, revision = "r1") => ({ config, revision, applied_revision: null, scaffold_state: "draft", event_cursor: "0" });
const summary = (over: object) => ({ project_id: "opened", name: "Opened folder", root: "d:/work/Second", revision: "r7", scaffold_state: "draft", agent_count: 0, active_run_count: 0, ...over });
const key: Partial<Connection> = { connection_id: "work", name: "Work key", provider: "openai", agent_harnesses: ["codex", "opencode"] };

function open(over: Record<string, Handler> = {}) {
  let registered: unknown = null;
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/capabilities": () => hostCapabilities(),
    "GET /api/v1/projects": () => ({ items: [], next_cursor: null }),
    "GET /api/v1/connections": () => connections(key),
    "GET /api/v1/connections/claude/status": () => ({ connection_id: "claude", state: "ready", version: "1", account: null, detail: "Fine.", checked_at: "2026-12-29T05:00:00Z" }),
    "GET /api/v1/connections/codex/status": () => ({ connection_id: "codex", state: "sign_in_needed", version: "1", account: null, detail: "No login is stored for this CLI.", checked_at: "2026-12-29T05:00:00Z" }),
    "GET /api/v1/templates": () => ({ items: [saved().template] }),
    "POST /api/v1/projects/inspect-folder": () => reply(200, inspection),
    "POST /api/v1/templates/t1/draft": () => reply(200, saved()),
    "POST /api/v1/projects": (_u, init) => { registered = JSON.parse(String(init!.body)); return reply(201, record(registered), { ETag: '"r1"' }); },
    "PUT /api/v1/projects/second/lead": () => ({ agent_id: "reviewer", name: "Reviewer", chosen: true, problem: null }),
    "PUT /api/v1/projects/second/agents/reviewer/connection": () => ({}),
    "POST /api/v1/projects/second/preview": () => reply(200, { preview_id: "pv", project_id: "second", revision: "r1", expires_at: "2026-12-29T12:00:00Z", can_apply: true, warnings: [], changes: [] }),
    ...over,
  });
  render(<Wrap path="/projects/quick" route="/projects/quick"><QuickTaskPage /></Wrap>);
  return Object.assign((route: string) => calls.filter((c) => `${c.method} ${c.url.pathname}` === route), { all: calls });
}
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const card = (id: string) => within(screen.getByRole("group", { name: `Agent ${id}` }));
async function choose() {
  fireEvent.change(screen.getByLabelText("Root folder"), { target: { value: ROOT } });
  click("Inspect folder");
  fireEvent.click(await screen.findByRole("button", { name: /^Web team/ }));
  return within(await screen.findByRole("region", { name: "The saved team in this folder" }));
}

test("release check: a missing folder is flagged before the launch, and the new team does not get it", async () => {
  const sent = open();
  const fit = await choose();
  expect(sent("POST /api/v1/templates/t1/draft")[0].body).toEqual({ root: ROOT });
  expect(fit.getByText("1 assignment is not here")).toBeInTheDocument();
  expect(fit.getByText("Not in this folder. Reviewer gets no access to it.")).toBeInTheDocument();
  expect(fit.getByText(`${ROOT}/src`)).toBeInTheDocument();
  expect(card("reviewer").getByLabelText(/^Owns/)).toHaveValue("");

  // The connection of the team is gone. MAS takes no other one by itself.
  expect(fit.getByText(/The connection "Team key" does not exist any more. Choose another one below./)).toBeInTheDocument();
  expect(screen.getByText('Choose a connection for Reviewer. The connection "Team key" does not exist any more.')).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Register and preview" })).toBeDisabled();
  fireEvent.change(card("reviewer").getByLabelText("Connection"), { target: { value: "work" } });
  expect(card("reviewer").getByText(/API key, billed by the provider, available/)).toBeInTheDocument();
  expect(sent.all.filter((c) => c.method !== "GET").map((c) => c.url.pathname)).toEqual(["/api/v1/projects/inspect-folder", "/api/v1/templates/t1/draft"]);

  click("Register and preview");
  await waitFor(() => expect(sent("POST /api/v1/projects/second/preview")).toHaveLength(1));
  const config = sent("POST /api/v1/projects")[0].body as ProjectConfig;
  expect(config.agents.map((a) => [a.id, a.owns, a.effort, a.permission_profile])).toEqual([["builder", [ref("src")], "high", "member"], ["reviewer", [], undefined, "default"]]);
  // The lead of the team and the chosen connection are saved before anything can run.
  expect(sent("PUT /api/v1/projects/second/lead")[0].body).toEqual({ agent_id: "reviewer" });
  expect(sent("PUT /api/v1/projects/second/agents/reviewer/connection")[0].body).toEqual({ connection_id: "work", start_new_session: true });
  expect(sent.all.filter((c) => c.url.pathname.endsWith("/builder/connection"))).toHaveLength(0);
});

test("a missing folder can be given to the agent on purpose", async () => {
  open();
  const fit = await choose();
  fireEvent.click(fit.getByRole("button", { name: "Assign tests to Reviewer anyway" }));
  expect(fit.getByText("Assigned. Reviewer may create it.")).toBeInTheDocument();
  expect(fit.getByText("every folder is here")).toBeInTheDocument();
  const owns = card("reviewer").getByLabelText(/^Owns/);
  expect(owns).toHaveValue("tests");
  // Typing goes on from there, and a new line is not swallowed.
  fireEvent.change(owns, { target: { value: "tests\n" } });
  expect(owns).toHaveValue("tests\n");
  fireEvent.click(card("reviewer").getByRole("button", { name: "+ docs" }));
  expect(owns).toHaveValue("tests\ndocs");
  expect(fit.getByText("Assigned. Reviewer may create it.")).toBeInTheDocument();
});

test("connections say whether they are ready, and a changed agent type starts with its own sign-in", async () => {
  open();
  await choose();
  expect(await card("builder").findByText(/Subscription, ready/)).toBeInTheDocument();
  fireEvent.change(card("reviewer").getByLabelText("Connection"), { target: { value: "codex" } });
  expect(await card("reviewer").findByText("not ready: No login is stored for this CLI.")).toBeInTheDocument();
  fireEvent.change(card("reviewer").getByLabelText("Harness"), { target: { value: "opencode" } });
  expect(card("reviewer").getByLabelText("Connection")).toHaveValue("opencode");
  // A key names its provider in the model of an opencode agent.
  fireEvent.change(card("reviewer").getByLabelText("Connection"), { target: { value: "work" } });
  fireEvent.change(card("reviewer").getByLabelText("Model"), { target: { value: "google/gemini-4" } });
  expect(screen.getByText("Reviewer: With Work key the model must start with openai/.")).toBeInTheDocument();
});

test("a folder that is open in the Workspace gets the team, with its own settings", async () => {
  const known: ProjectConfig = { ...emptyConfig("opened", "Opened folder", "d:/work/Second", "Asia/Bangkok"), logs: [], retention: { output_days: 3, event_days: 30, capture_output: false, copy_provider_transcripts: false } };
  const sent = open({
    "GET /api/v1/projects": () => ({ items: [summary({})], next_cursor: null }),
    "GET /api/v1/projects/opened": () => reply(200, record(known, "r7"), { ETag: '"r7"' }),
    "PUT /api/v1/projects/opened": (_u, init) => reply(200, record(JSON.parse(String(init!.body)), "r8"), { ETag: '"r8"' }),
    "PUT /api/v1/projects/opened/lead": () => ({ agent_id: "reviewer", name: "Reviewer", chosen: true, problem: null }),
    "PUT /api/v1/projects/opened/agents/builder/connection": () => ({}),
    "PUT /api/v1/projects/opened/agents/reviewer/connection": () => ({}),
    "POST /api/v1/projects/opened/preview": () => reply(200, { preview_id: "pv", project_id: "opened", revision: "r8", expires_at: "2026-12-29T12:00:00Z", can_apply: true, warnings: [], changes: [] }),
  });
  const root = screen.getByLabelText("Root folder");
  fireEvent.change(root, { target: { value: ROOT } });
  click("Inspect folder");
  expect(await screen.findByText(/which has no team yet. The team that you choose here is added to it./)).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: /^Web team/ }));
  await screen.findByRole("region", { name: "The saved team in this folder" });
  expect(screen.getByLabelText("Project id")).toBeDisabled();
  expect(screen.getByLabelText("Project id")).toHaveValue("opened");
  fireEvent.change(card("reviewer").getByLabelText("Connection"), { target: { value: "codex" } });
  click("Register and preview");
  await waitFor(() => expect(sent("POST /api/v1/projects/opened/preview")).toHaveLength(1));
  expect(sent("POST /api/v1/projects")).toHaveLength(0);
  const put = sent("PUT /api/v1/projects/opened")[0], config = put.body as ProjectConfig;
  expect(put.headers.get("If-Match")).toBe('"r7"');
  expect(config.project).toEqual(known.project);
  expect(config.folders).toEqual([{ id: "root", path: "d:/work/Second" }]);
  expect([config.retention, config.agents.length, config.logs.length]).toEqual([known.retention, 2, 1]);
  // It may remember connections of an earlier team, so all of them are set.
  expect(sent.all.filter((c) => c.url.pathname.endsWith("/connection")).map((c) => (c.body as { connection_id: string }).connection_id)).toEqual(["claude", "codex"]);
  expect(sent("POST /api/v1/projects/opened/preview")[0].headers.get("If-Match")).toBe('"r8"');
});

test("a team for an opened folder keeps the project's own rules, and one agent alone becomes the lead", async () => {
  const known = { ...emptyConfig("opened", "Customer portal", "d:/work/Second", "Asia/Bangkok"), logs: [] };
  known.guard_policy = { ...known.guard_policy, mode: "advisory", protected_paths: [ref("src/secrets")] };
  known.call_policy = { ...known.call_policy, run_timeout_seconds: 7200 };
  const sent = open({
    "GET /api/v1/projects": () => ({ items: [summary({})], next_cursor: null }),
    "GET /api/v1/projects/opened": () => reply(200, record(known, "r7"), { ETag: '"r7"' }),
    "PUT /api/v1/projects/opened": (_u, init) => reply(200, record(JSON.parse(String(init!.body)), "r8"), { ETag: '"r8"' }),
    "PUT /api/v1/projects/opened/lead": () => ({ agent_id: "builder", name: "Builder", chosen: true, problem: null }),
    "PUT /api/v1/projects/opened/agents/builder/connection": () => ({}),
    "POST /api/v1/projects/opened/preview": () => reply(200, { preview_id: "pv", project_id: "opened", revision: "r8", expires_at: "2026-12-29T12:00:00Z", can_apply: true, warnings: [], changes: [] }),
  });
  fireEvent.change(screen.getByLabelText("Root folder"), { target: { value: ROOT } });
  click("Inspect folder");
  fireEvent.click(await screen.findByRole("button", { name: /^Solo/ }));
  expect(screen.getByLabelText("Project name")).toHaveValue("Customer portal");
  expect(screen.getByText("Protected from every agent: src/secrets, .git, .agents.")).toBeInTheDocument();
  expect(screen.getByText(/Builder cannot own src: it overlaps the protected path src\/secrets/)).toBeInTheDocument();
  fireEvent.change(card("builder").getByLabelText(/^Owns/), { target: { value: "docs" } });
  click("Register and preview");
  await waitFor(() => expect(sent("POST /api/v1/projects/opened/preview")).toHaveLength(1));
  const config = sent("PUT /api/v1/projects/opened")[0].body as ProjectConfig;
  expect(config.project).toEqual(known.project);
  expect(config.folders).toEqual([{ id: "root", path: "d:/work/Second" }]);
  expect([config.guard_policy.mode, config.call_policy.run_timeout_seconds, config.guard_policy.protected_paths.length]).toEqual(["advisory", 7200, 3]);
  expect(sent("PUT /api/v1/projects/opened/lead")[0].body).toEqual({ agent_id: "builder" });
});

test("a project that changed in the meantime is read again before the next try", async () => {
  let revision = "r7";
  const known = { ...emptyConfig("opened", "Opened folder", ROOT, "UTC"), logs: [] };
  const sent = open({
    "GET /api/v1/projects": () => ({ items: [summary({})], next_cursor: null }),
    "GET /api/v1/projects/opened": () => reply(200, record(known, revision), { ETag: `"${revision}"` }),
    "PUT /api/v1/projects/opened": (_u, init) => (new Headers(init!.headers).get("If-Match") === '"r8"' ? reply(200, record(JSON.parse(String(init!.body)), "r9"), { ETag: '"r9"' }) : fail(409, "revision_conflict")),
  });
  fireEvent.change(screen.getByLabelText("Root folder"), { target: { value: ROOT } });
  click("Inspect folder");
  fireEvent.click(await screen.findByRole("button", { name: /^Solo/ }));
  revision = "r8"; // somebody saves the project in another window
  click("Register and preview");
  expect(await screen.findByText(/This project was changed in the meantime/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Retry registration/ })).not.toBeInTheDocument();
  await waitFor(() => expect(sent("GET /api/v1/projects/opened")).toHaveLength(2));
  click("Back to edit");
  click("Register and preview");
  expect(await screen.findByText(/^Registered as/)).toBeInTheDocument();
});

test("agent types that cannot run, and what pays for opencode", async () => {
  const draft = saved();
  draft.config.agents[1].harness = "gemini";
  draft.connections = draft.connections.slice(0, 1);
  open({ "POST /api/v1/templates/t1/draft": () => reply(200, draft) });
  await choose();
  expect(card("reviewer").getByLabelText("Harness")).toHaveValue("gemini");
  expect(screen.getByText("Choose another type for Reviewer. MAS cannot start gemini yet.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Register and preview" })).toBeDisabled();
  fireEvent.change(card("reviewer").getByLabelText("Harness"), { target: { value: "opencode" } });
  expect(card("reviewer").getByText(/A login stored in opencode: a subscription, or a key that is billed per use/)).toBeInTheDocument();
  expect(within(card("reviewer").getByLabelText("Harness")).queryByRole("option", { name: "gemini" })).not.toBeInTheDocument();
});

test("a folder whose project has a team is not set up twice", async () => {
  open({ "GET /api/v1/projects": () => ({ items: [summary({ agent_count: 2 })], next_cursor: null }), "GET /api/v1/projects/opened": () => reply(200, record(team(), "r7"), { ETag: '"r7"' }) });
  fireEvent.change(screen.getByLabelText("Root folder"), { target: { value: ROOT } });
  click("Inspect folder");
  expect(await screen.findByText(/which is set up. Change its team on its page./)).toBeInTheDocument();
});

test("a project that has folders of its own is not replaced", async () => {
  const known = emptyConfig("opened", "Opened folder", "d:/work/Second", "UTC");
  known.folders.push({ id: "wishes", path: "D:/wishes" });
  open({ "GET /api/v1/projects": () => ({ items: [summary({})], next_cursor: null }), "GET /api/v1/projects/opened": () => reply(200, record(known, "r7"), { ETag: '"r7"' }) });
  fireEvent.change(screen.getByLabelText("Root folder"), { target: { value: ROOT } });
  click("Inspect folder");
  expect(await screen.findByText(/which is set up/)).toBeInTheDocument();
  expect(screen.queryByText(/has no team yet/)).not.toBeInTheDocument();
});

test("the last click wins over a slow answer", async () => {
  let answer = (_: unknown) => {};
  open({ "POST /api/v1/templates/t1/draft": () => new Promise((done) => { answer = () => done(reply(200, saved())); }) });
  fireEvent.change(screen.getByLabelText("Root folder"), { target: { value: ROOT } });
  click("Inspect folder");
  fireEvent.click(await screen.findByRole("button", { name: /^Web team/ }));
  expect(await screen.findByText("Looking at the folder...")).toBeInTheDocument();
  click(/^Solo/);
  answer(null);
  await waitFor(() => expect(screen.queryByText("Looking at the folder...")).not.toBeInTheDocument());
  expect(screen.queryByRole("group", { name: "Agent reviewer" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "The saved team in this folder" })).not.toBeInTheDocument();
});

test("a saved team is deleted after a question", async () => {
  let items = [saved().template];
  const sent = open({ "GET /api/v1/templates": () => ({ items }), "DELETE /api/v1/templates/t1": () => { items = []; return { template_id: "t1", deleted: true }; } });
  await choose();
  click("Delete Web team");
  const box = within(screen.getByRole("group", { name: "Delete the saved team Web team" }));
  expect(box.getByText(/keep their team/)).toBeInTheDocument();
  fireEvent.click(box.getByRole("button", { name: "Delete now" }));
  expect(await screen.findByText(/To use a team again, edit its project and choose Save as template/)).toBeInTheDocument();
  expect(sent("DELETE /api/v1/templates/t1")).toHaveLength(1);
});

test("the editor saves the team as it is shown, and replaces a saved one only on request", async () => {
  const config = { ...team("D:/work/first"), project: { ...team().project, id: "first", name: "First project", root: "D:/work/first" } };
  let n = 0;
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/capabilities": () => hostCapabilities(),
    "GET /api/v1/projects/first": () => reply(200, record(config), { ETag: '"r1"' }),
    "GET /api/v1/projects/first/lead": () => ({ agent_id: "builder", name: "Builder", chosen: false, problem: null }),
    "POST /api/v1/templates": () => (++n === 1 ? fail(409, "name_taken", 'You already saved a team called "Web team".') : reply(201, saved().template)),
  });
  render(<Wrap path="/projects/first" route="/projects/:projectId"><ProjectsPage /></Wrap>);
  fireEvent.click(await screen.findByRole("button", { name: "Edit project" }));
  fireEvent.change(screen.getByLabelText("Effort"), { target: { value: "max" } });
  for (const value of ["agent-", "agent-x"]) fireEvent.change(screen.getByLabelText("Id"), { target: { value } });
  click("Save as template");
  const form = within(screen.getByRole("form", { name: "Save as template" }));
  expect(form.getByLabelText("Name of the team")).toHaveValue("First project team");
  expect(form.getByText(/keys, sessions, conversations, notes, scheduled requests, permissions/)).toBeInTheDocument();
  fireEvent.change(form.getByLabelText("Name of the team"), { target: { value: "Web team" } });
  fireEvent.click(form.getByRole("button", { name: "Save template" }));
  fireEvent.click(await form.findByRole("button", { name: "Replace the saved team" }));
  expect(await screen.findByText(/^Saved as Web team/)).toBeInTheDocument();
  const [first, second] = calls.filter((c) => c.method === "POST").map((c) => c.body as { name: string; replace: boolean; config: ProjectConfig; renamed: object });
  expect([first.name, first.replace, second.replace, second.renamed]).toEqual(["Web team", false, true, { "agent-x": "builder" }]);
  // An edit that was not saved yet is in the template, and the project stays as it was.
  expect(second.config.agents[0].effort).toBe("max");
  expect(calls.some((c) => c.method === "PUT")).toBe(false);
});
