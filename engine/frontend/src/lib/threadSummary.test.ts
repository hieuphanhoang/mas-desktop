import { emptyConfig, newAgent } from "./projectConfig";
import { excerpt, namedFile, splitThread, summarize } from "./threadSummary";

const HEAD = "# `AGENT-001` - Owner message\n\n| | |\n|---|---|\n| **From -> To** | Owner -> Builder |\n| **Status** | answered |\n\n---\n\n";
/** A thread as the handoff CLI writes it. */
const thread = (...said: [string, string][]) => HEAD + said.map(([name, text], i) => `**[${name}, 2912, 11${40 + i}]**\n\n${text}\n`).join("\n\n---\n\n");

const base = emptyConfig("p", "P", "D:/p", "UTC");
const member = (name: string, ...owns: string[]) => ({ ...newAgent(base), id: name.toLowerCase(), name, owns: owns.map((path) => ({ folder_id: "root", path })) });
const builder = member("Builder", "src"), reviewer = member("Reviewer", "tests"), reader = member("Reader");
const config = { ...base, folders: [...base.folders, { id: "docs", path: "D:/docs" }], agents: [builder, reviewer, reader] };
const of = (...said: [string, string][]) => summarize(splitThread(thread(...said)).comments, config)!;
const TASK: [string, string] = ["Owner", "Please add a blink pattern."];

test("the comments are found and together are the whole text", () => {
  const text = thread(TASK, ["Builder", "Done:\n\n```\n**[Reviewer, 2912, 1200]**\n\nVerdict: approved\n```"], ["Reviewer", "Seen."]);
  const { head, comments } = splitThread(text);
  expect([head, ...comments.map((c) => c.source)].join("\n")).toBe(text);
  expect(comments.map((c) => [c.n, c.name, c.time])).toEqual([[1, "Owner", "29-12 11:40"], [2, "Builder", "29-12 11:41"], [3, "Reviewer", "29-12 11:42"]]);
  expect(comments[0].body).toBe("Please add a blink pattern.");
  expect(splitThread(text.replace(/\n/g, "\r\n")).comments).toEqual(comments);
  expect(splitThread("# no comment").comments).toEqual([]);
  expect(summarize([], config)).toBeNull();
});

test("release check: only \"done\" leaves tests and review open", () => {
  const s = of(TASK, ["Builder", "done"]);
  expect(s.request).toEqual({ n: 1, name: "Owner", time: "29-12 11:40", text: "Please add a blink pattern." });
  expect(s.reply).toMatchObject({ n: 2, name: "Builder", text: "done" });
  expect(s).toMatchObject({ changes: [], evidence: [], claims: [], review: null, owner: null });
});

test("a request without an answer, and what the owner wrote after the answer", () => {
  expect(of(TASK).reply).toBeNull();
  expect(of(TASK, ["Owner", "Any news?"]).owner).toBeNull();
  expect(of(TASK, ["Builder", "done"], ["Owner", "ok"])).toMatchObject({ reply: { n: 2 }, owner: { n: 3, text: "ok" } });
});

test("\"tests pass\" is a report and never evidence", () => {
  for (const claim of ["All tests pass.", "I ran the tests and they are green.", "Tests: not run", "The change is untested.", "| pytest | 12 passed |"]) {
    const s = of(TASK, ["Builder", `Fixed it.\n\n${claim}`]);
    expect(s.evidence).toEqual([]);
    expect(s.claims).toHaveLength(1);
    expect(s.claims[0]).toMatchObject({ n: 2, name: "Builder" });
  }
  for (const other of ["Please make sure the tests pass.", "Run `npm test` to check it.", "Did the tests pass?", "> All tests pass.", "The test board is on the desk."])
    expect(of(TASK, ["Builder", other]).claims).toEqual([]);
});

test.each([
  ["pytest", "tests/test_a.py ..  [100%]\n===== 12 passed, 1 skipped in 3.20s =====", "12 passed, 1 skipped in 3.20s"],
  ["Vitest", " Test Files  2 passed (2)\n      Tests  14 passed (14)", "Test Files 2 passed (2) - Tests 14 passed (14)"],
  ["node", "\u2139 tests 32\n\u2139 pass 31\n\u2139 fail 1", "\u2139 tests 32 - \u2139 pass 31 - \u2139 fail 1"],
  ["cargo", "test result: FAILED. 3 passed; 1 failed;", "test result: FAILED. 3 passed; 1 failed;"],
  ["go", "ok  \texample/led\t0.012s", "ok example/led 0.012s"],
  ["Unity", "12 Tests 0 Failures 0 Ignored\nOK", "12 Tests 0 Failures 0 Ignored"],
])("pasted output of %s is evidence, with the line that says how it ended", (_, output, line) => {
  const s = of(TASK, ["Builder", `All tests pass:\n\n\`\`\`\n${output}\n\`\`\``]);
  expect(s.evidence).toEqual([{ n: 2, name: "Builder", time: "29-12 11:41", text: line }]);
  expect(s.claims).toEqual([]);
});

test("a linked report is evidence, and a test file is a change", () => {
  const s = of(TASK, ["Builder", "Tests pass, see `work/test-report.txt` and https://github.com/me/lamp/actions/runs/77. I added `tests/test_led.py`."]);
  expect(s.evidence).toEqual([
    expect.objectContaining({ text: "work/test-report.txt", file: { folder_id: "root", path: "work/test-report.txt" } }),
    expect.objectContaining({ href: "https://github.com/me/lamp/actions/runs/77" }),
  ]);
  expect(s.changes.map((c) => c.text)).toEqual(["tests/test_led.py"]);
});

test("evidence is marked as old after more work", () => {
  const proof: [string, string] = ["Builder", "Fixed.\n```\n3 passed in 1s\n```"];
  expect(of(TASK, proof).evidenceOld).toBe(false);
  expect(of(TASK, proof, ["Reviewer", "I read `src/a.c`. Verdict: approved"]).evidenceOld).toBe(false);
  const later = of(TASK, proof, ["Builder", "Changed the timer too. Tests pass."]);
  expect(later).toMatchObject({ evidenceOld: true, evidence: [{ n: 2 }], claims: [{ n: 3, text: "Tests pass." }] });
});

test("files, commits and pull requests that agents name are links; commands and other words are not", () => {
  const s = of(["Owner", "Look at `src/old.c`"], ["Builder", [
    "Changed `src/led.c:12-20`, `docs:guide.md`, src/led.h, `D:\\p\\src\\main.c`, `src/__init__.py` and [the plan](docs/plan.md).",
    "Commit `a1b2c3d4`, see https://github.com/me/lamp/pull/7.",
    "I ran `npm test`, `git push origin/main`, `self.blink`, `.handoff/threads/AGENT-001-x.md`, `reply.md`, `/api/v1/health`, `../out.txt`, `1.2.3` and and/or.",
  ].join("\n")]);
  expect(s.changes.map((c) => c.text)).toEqual(["src/led.c", "guide.md", "src/led.h", "src/main.c", "src/__init__.py", "docs/plan.md", "a1b2c3d4", "https://github.com/me/lamp/pull/7"]);
  expect(s.changes[1].file).toEqual({ folder_id: "docs", path: "guide.md" });
  expect(s.changes[7].href).toBe("https://github.com/me/lamp/pull/7");
  expect(s.changes[6]).toMatchObject({ n: 2, name: "Builder", file: undefined });
  expect(namedFile("src/a.c", { ...builder, cwd_folder_id: "docs" }, config)).toEqual({ folder_id: "docs", path: "src/a.c" });
  expect(namedFile("src/a.c", undefined, undefined)).toBeNull();
});

test("a verdict counts from a member who did not write the change", () => {
  const work: [string, string] = ["Builder", "Fixed the loop in `src/led.c`."];
  expect(of(TASK, work, ["Reviewer", "I read it.\n\n**Verdict:** approved, with one small remark."]).review)
    .toEqual({ n: 3, name: "Reviewer", time: "29-12 11:42", text: "Verdict: approved, with one small remark.", result: "approved", old: false, problem: null });
  expect(of(TASK, work, ["Reviewer", "Changes requested: the timer is wrong."]).review).toMatchObject({ result: "changes", problem: null });
  expect(of(TASK, work, ["Reviewer", "Not approved."]).review).toMatchObject({ result: "changes" });
  expect(of(TASK, work, ["Reviewer", "Verdict: approved, no changes needed"]).review).toMatchObject({ result: "approved" });
  expect(of(TASK, work, ["Reviewer", "Verdict: see my list"]).review).toMatchObject({ result: null });
  // The asker brings the work, and the reviewer has never written.
  expect(of(["Builder", "Please review my change in `src/led.c`."], ["Reviewer", "LGTM"]).review).toMatchObject({ n: 2, problem: null });
  // The owner asks a member who may not change anything.
  expect(of(["Owner", "Review the last commit."], ["Reader", "Verdict: approved"]).review).toMatchObject({ problem: null });
});

test("nobody approves their own work", () => {
  expect(of(TASK, ["Builder", "Fixed the loop. All good. Approved."]).review).toMatchObject({ name: "Builder", problem: "own" });
  expect(of(["Reviewer", "Please implement the loop in `src/led.c`."], ["Builder", "Done. Verdict: approved"]).review).toMatchObject({ problem: "unknown" });
  expect(of(TASK, ["Builder", "Done."], ["Reviewer", "I fixed a typo. Verdict: approved"]).review).toMatchObject({ problem: "own" });
  // The independent verdict stays, whatever the author says later.
  expect(of(TASK, ["Builder", "Done."], ["Reviewer", "Changes requested."], ["Builder", "Fixed. Approved."]).review)
    .toMatchObject({ n: 3, name: "Reviewer", result: "changes", problem: null });
});

test("other words are no verdict", () => {
  for (const text of ["Approved by the Owner in ASK-003.", "> Verdict: approved", "```\nVerdict: approved\n```", "Reviewer approved it.", "Please end with a line `Verdict: approved`.", "I will review it tomorrow."])
    expect(of(TASK, ["Reviewer", "Done."], ["Builder", text]).review).toBeNull();
  expect(of(TASK, ["Owner", "Approved."]).review).toBeNull();
  expect(of(["Builder", "Verdict: approved"]).review).toBeNull();
});

test("a verdict is marked as old after more work", () => {
  const until: [string, string][] = [TASK, ["Builder", "Done."], ["Reviewer", "Changes requested: `src/led.c` blinks too fast."]];
  expect(of(...until).review?.old).toBe(false);
  expect(of(...until, ["Builder", "Thanks."]).review?.old).toBe(false);
  expect(of(...until, ["Builder", "Slowed it down in `src/led.c`."]).review?.old).toBe(true);
});

test("an excerpt is plain text of a readable length", () => {
  expect(excerpt("# Title\n\n- **one**\n- two\n\n```\ncode\n```")).toBe("Title one two");
  expect(excerpt("Fixed `src/a.c`.")).toBe("Fixed src/a.c.");
  expect(excerpt("```\ncode\n```")).toBe("(only code or a quote)");
  expect(excerpt("word ".repeat(200)).length).toBeLessThan(330);
});
