import type { ModelOption } from "../api/chats";
import type { AgentConfig, Connection, ConnectionStatus } from "../api/types";
import { connections } from "../test/mockApi";
import { WORK, findConnection, findModel, reviews, teamAdvice, workOf, type Candidate, type Work } from "./recommend";

test.each<[string, Work | null]>([
  ["Review the driver. Do not change any file.", "review"],
  ["Can you review my last change?", "review"],
  ["Write a review of the parser", "review"],
  ["Check the tests and fix what fails", "fault"],
  ["Implement the parser and have it reviewed", "change"],
  ["Add a checksum to the file", "change"],
  ["Make a plan for the move to SQLite", "plan"],
  ["Plan and implement the parser", "change"],
  ["Implement the plan in docs/plan.md", "change"],
  ["Why does the build fail?", "question"],
  ["Explain how to add a module", "question"],
  ["What changed since yesterday?", "question"],
  ["Please fix a typo in the README", "small"],
  ["Rename count to total", "small"],
  ["The app crashes when I close the window.", "fault"],
  ["Could you fix the crash?", "fault"],
  ["Look at the memory use, read-only", "question"],
  ["How does the app write the config file?", "question"],
  ["Which modules update the cache? And where do we create the window?", "question"],
  ["The build fails. Why?", "question"],
  ["The build fails. Please fix it.", "fault"],
  ["Fix the crash, but do not change the public API", "fault"],
  ["Refactor the parser without changing its behaviour", "change"],
  ["Make the config read-only", "change"],
  ["Refactor the storage layer and rename its tables", "change"],
  ["Implement a spelling checker", "change"],
  ["Add error handling to the parser", "change"],
  ["Do not touch the code. Compare the two drivers.", "plan"],
  ["Add a blink pattern", "change"],
  ["Bitte den Treiber aufräumen", null],
  ["", null],
])("the kind of work of %j", (request, work) => expect(workOf(request)).toBe(work));

const agent = (over: Partial<AgentConfig> = {}): AgentConfig => ({
  id: "builder", name: "Builder", level_id: "team", role: "Implement the task.", harness: "claude", model: "opus", cwd_folder_id: "root", owns: [{ folder_id: "root", path: "src" }],
  reads: [], log_ids: ["main"], skills: [], log_duty: "member", invocation: "callable", launch_mode: "managed", permission_profile: "member", ...over,
});
const reviewer = agent({ id: "reviewer", name: "Reviewer", role: "Review the implementation.", harness: "codex", owns: [] });

test("who checks the work of others", () => {
  expect(reviews(reviewer, [agent(), reviewer])).toBe(true);
  expect(reviews(agent({ role: "Implement the task and ask for a review." }), [agent(), reviewer])).toBe(false);
  expect(reviews(agent({ id: "x", name: "Ada", role: "Advise.", owns: [] }), [agent()])).toBe(true);
  expect(reviews(agent({ owns: [] }), [agent({ owns: [] })])).toBe(false); // a team whose paths are not filled in yet
});

test("the size of the team: one agent for small work, and a reviewer who does not write when the request asks for one", () => {
  const preset = (label: string, ...agents: AgentConfig[]) => ({ label, config: { agents } as never });
  const presets = [preset("Solo", agent()), preset("Builder + Reviewer", agent(), reviewer)];
  expect(teamAdvice([agent()], "Add a pattern and have it reviewed", presets, false)).toContain('The team "Builder + Reviewer"');
  expect(teamAdvice([agent()], "Add a pattern and have it reviewed", [], false)).toContain("Add an agent that owns no path");
  expect(teamAdvice([agent(), reviewer], "Add a pattern and have it reviewed", presets, false)).toBeNull();
  expect(teamAdvice([agent(), reviewer], "Fix a typo", presets, false)).toContain('one agent is enough for it. You could use the team "Solo"');
  expect(teamAdvice([agent(), reviewer], "Fix a typo", presets, true)).toBeNull(); // a saved team stays as it is
  expect(teamAdvice([agent()], "Fix a typo", presets, false)).toBeNull();
  expect(teamAdvice([agent()], "", presets, false)).toBeNull();
});

const list = (states: Record<string, ConnectionStatus["state"]>, ...stored: Partial<Connection>[]): Candidate[] =>
  connections(...stored).items.map((connection) => ({ connection, status: { connection_id: connection.connection_id, state: states[connection.connection_id] ?? "ready", version: null, account: null, detail: "", checked_at: "" } }));
const OUT = { claude: "sign_in_needed", codex: "not_installed", agy: "unsupported", opencode: "sign_in_needed" } as const;

test("the connection in use stays while it is ready, also when it is an API key", () => {
  expect(findConnection(list({}, {}), "work").connection?.connection_id).toBe("work");
  expect(findConnection(list({}), "codex")).toEqual({ connection: expect.objectContaining({ connection_id: "codex" }), reasons: [], others: [] });
});

test("another subscription can take its place, but never an API key or opencode", () => {
  expect(findConnection(list({ claude: "sign_in_needed" }, {}), "claude")).toMatchObject({ connection: { connection_id: "codex" }, reasons: ["Claude subscription is not signed in."] });
  const none = findConnection(list({ ...OUT, opencode: "ready" }, {}), "claude");
  expect(none.connection).toBeNull();
  expect(none.others).toEqual([
    "Logins stored in opencode is ready. It can be billed for each use, so it is not chosen for you.",
    "Work key (API key) is ready. The provider bills each use, so it is not chosen for you.",
  ]);
  expect(findConnection(list(OUT, { name: "Lab server", key_hint: null }), "claude").others).toEqual(["Lab server is ready. MAS does not know what its models can do, so it is not chosen for you."]);
});

test("release check: a connection that does not fit is explained, and nothing is chosen", () => {
  const found = findConnection(list(OUT, {}), "codex", reviewer);
  expect(found).toEqual({
    connection: null, others: [],
    reasons: ["ChatGPT subscription (Codex) is not installed on this computer.", "Work key (API key) works only with agents of the type claude or opencode."],
  });
  expect(findConnection(list({ ...OUT, claude: "ready" }), "codex", reviewer).others).toEqual(["Claude subscription is ready, for an agent of the type claude."]);
  const oc = agent({ harness: "opencode", model: "google/x" });
  expect(findConnection(list(OUT, {}), "work", oc).reasons).toContain("Work key (API key) does not fit the model google/x.");
  expect(findConnection([{ connection: connections().items[0] }], "claude").reasons).toEqual(["Claude subscription did not say whether it is ready."]);
});

const option = (model: string, description: string | null = null, efforts: string[] = [], label = model.toUpperCase()): ModelOption => ({ model, label, efforts, description });
const by = (id: string) => connections({}).items.find((c) => c.connection_id === id)!;
const ALL = ["low", "medium", "high", "max"], NOTHING = { model: "", effort: null };

test("careful work gets the model that the program recommends, small work one that it calls fast", () => {
  const options = [option("one", "For complex work", ALL), option("old", "Legacy fast model", ALL), option("two", "Fast and affordable.", ["high", "medium"]), option("three", "Fastest", ALL)];
  expect(findModel(options, by("codex"), "review", NOTHING)).toEqual({ model: "one", label: "ONE", effort: "high", why: 'Codex lists this model first: "For complex work".' });
  expect(findModel(options, by("codex"), "change", { model: "x", effort: "max" })).toMatchObject({ model: "one", effort: "medium" });
  expect(findModel(options, by("claude"), "small", NOTHING)).toEqual({ model: "two", label: "TWO", effort: "medium", why: 'Claude Code says about this model: "Fast and affordable".' });
  expect(findModel([option("only")], by("claude"), "small", NOTHING)).toEqual({ model: "only", label: "ONLY", effort: null, why: "Claude Code lists this model first." });
});

test("a list with one name for each effort gives the name with the right effort", () => {
  const options = ["neon-high", "neon-xhigh", "neon-medium", "neon-low", "carbon-low"].map((m) => option(m));
  expect(findModel(options, by("agy"), "review", NOTHING)).toMatchObject({ model: "neon-high", label: "NEON-HIGH", effort: null });
  expect(findModel(options, by("agy"), "small", NOTHING)).toMatchObject({ model: "neon-low", effort: null });
});

test("a connection that does not rank its models keeps the chosen model", () => {
  const options = [option("a"), option("b", null, ALL)];
  expect(findModel(options, by("work"), "review", { model: "b", effort: null })).toMatchObject({ model: "b", effort: "high", why: expect.stringContaining("so your model stays") });
  expect(findModel(options, by("work"), "review", { model: "typed", effort: "xhigh" })).toMatchObject({ model: "typed", effort: "xhigh" }); // its efforts are not known
  expect(findModel(options, by("opencode"), "review", { model: " ", effort: null })).toBeNull();
  expect(findModel([], by("claude"), "review", { model: "opus", effort: "low" })).toMatchObject({ model: "opus", effort: "low", why: "MAS could not get the list of models, so your model stays." });
});

test("each kind of work has its words, and no rule names a model", () => {
  expect(Object.keys(WORK)).toEqual(["review", "plan", "question", "small", "fault", "change"]);
  expect(JSON.stringify(Object.values(WORK).map((w) => [w.label, w.why, w.words.source]))).not.toMatch(/claude|opus|sonnet|haiku|gpt|gemini|codex/i);
});
