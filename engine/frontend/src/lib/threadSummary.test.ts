import { emptyConfig, newAgent } from "./projectConfig";
import { excerpt, namedFile, splitThread, summarize } from "./threadSummary";

const HEAD = "# `AGENT-001` - Owner message\n\n| | |\n|---|---|\n| **From -> To** | Owner -> Builder |\n| **Status** | answered |\n\n---\n\n";
/** A thread as the handoff CLI writes it. */
const thread = (...said: [string, string][]) => HEAD + said.map(([name, text], i) => `**[${name}, 2912, 11${40 + i}]**\n\n${text}\n`).join("\n\n---\n\n");

const base = emptyConfig("p", "P", "D:/p", "UTC");
const member = (name: string, ...owns: string[]) => ({ ...newAgent(base), id: name.toLowerCase(), name, owns: owns.map((path) => ({ folder_id: "root", path })) });
const builder = member("Builder", "src"), reviewer = member("Reviewer", "tests"), reader = member("Reader");
const config = { ...base, folders: [...base.folders, { id: "docs", path: "D:/docs" }], agents: [builder, reviewer, reader] };
const of = (...said: [string, string][]) => summarize(splitThread(thread(...said)).comments, "Builder", config)!;
const TASK: [string, string] = ["Owner", "Please add a blink pattern."];

test("the comments are found and together are the whole text", () => {
  const text = thread(TASK, ["Builder", "Done:\n\n```\n**[Reviewer, 2912, 1200]**\n\nVerdict: approved\n```"], ["Reviewer", "Seen."]);
  const { head, comments } = splitThread(text);
  expect([head, ...comments.map((c) => c.source)].join("\n")).toBe(text);
  expect(comments.map((c) => [c.n, c.name, c.time])).toEqual([[1, "Owner", "29-12 11:40"], [2, "Builder", "29-12 11:41"], [3, "Reviewer", "29-12 11:42"]]);
  expect(comments[0].body).toBe("Please add a blink pattern.");
  expect(splitThread(text.replace(/\n/g, "\r\n")).comments).toEqual(comments);
  expect(splitThread("# no comment").comments).toEqual([]);
  expect(summarize([], "Builder", config)).toBeNull();
});

test("release check: only \"done\" leaves tests and review open", () => {
  const s = of(TASK, ["Builder", "done"]);
  expect(s.request).toEqual({ n: 1, name: "Owner", time: "29-12 11:40", text: "Please add a blink pattern." });
  expect(s.reply).toMatchObject({ n: 2, name: "Builder", text: "done" });
  expect(s).toMatchObject({ changes: [], evidence: [], claims: [], reviews: [], owner: null });
});

test("a request without an answer, and what the owner wrote after the answer", () => {
  expect(of(TASK).reply).toBeNull();
  expect(of(TASK, ["Owner", "Any news?"]).owner).toBeNull();
  expect(of(TASK, ["Builder", "done"], ["Owner", "ok"])).toMatchObject({ reply: { n: 2 }, owner: { n: 3, text: "ok" } });
});

test("\"tests pass\" is a report and never evidence", () => {
  for (const claim of ["All tests pass.", "I ran the tests and they are green.", "Tests: not run", "The change is untested.", "| pytest | 12 passed |",
    "Two tests fail when the timer is 0.", "The tests failed once, then passed.", "I wrote the tests as in https://vitest.dev/guide/ but did not run them."]) {
    const s = of(TASK, ["Builder", `Fixed it.\n\n${claim}`]);
    expect(s.evidence).toEqual([]);
    expect(s.claims).toHaveLength(1);
    expect(s.claims[0]).toMatchObject({ n: 2, name: "Builder" });
  }
  for (const other of ["Please make sure the tests pass.", "If a test fails, tell me.", "The tests must pass first.", "Run `npm test` to check it.", "Did the tests pass?", "> All tests pass.", "The test board is on the desk."])
    expect(of(TASK, ["Builder", other]).claims).toEqual([]);
});

test.each([
  ["pytest", "tests/test_a.py ..  [100%]\n===== 12 passed, 1 skipped in 3.20s =====", "12 passed, 1 skipped in 3.20s"],
  ["Vitest", " Test Files  2 passed (2)\n      Tests  14 passed (14)", "Test Files 2 passed (2) - Tests 14 passed (14)"],
  ["node", "\u2139 tests 32\n\u2139 pass 31\n\u2139 fail 1", "\u2139 tests 32 - \u2139 pass 31 - \u2139 fail 1"],
  ["cargo", "test result: FAILED. 3 passed; 1 failed;", "test result: FAILED. 3 passed; 1 failed;"],
  ["go", "ok  \texample/led\t0.012s", "ok example/led 0.012s"],
  ["go with a failure", "FAIL\texample/a\t0.1s\nok  \texample/b\t0.1s\nok  \texample/c\t0.1s\nok  \texample/d\t0.1s", "FAIL example/a 0.1s - ok example/b 0.1s - ok example/c 0.1s - ok example/d 0.1s"],
  ["TAP", "not ok 1 - timer\nok 2 - led\nok 3 - key\nok 4 - beep\nok 5 - end", "not ok 1 - timer - ok 3 - key - ok 4 - beep - ok 5 - end"],
  ["Unity", "12 Tests 0 Failures 0 Ignored\nOK", "12 Tests 0 Failures 0 Ignored"],
])("pasted output of %s is evidence, with the line that says how it ended", (_, output, line) => {
  const s = of(TASK, ["Builder", `All tests pass:\n\n\`\`\`\n${output}\n\`\`\``]);
  expect(s.evidence).toEqual([{ n: 2, name: "Builder", time: "29-12 11:41", text: line }]);
});

test("a failure that is reported beside a passing output is shown, and before other reports", () => {
  const s = of(TASK, ["Builder", "All unit tests pass.\n\n```\n3 passed in 1s\n```\n\nThe integration tests fail."]);
  expect(s.evidence).toHaveLength(1);
  expect(s.claims.map((c) => c.text)).toEqual(["The integration tests fail.", "All unit tests pass."]);
});

test("other blocks and links are no test evidence", () => {
  for (const text of ["Done. The device answers:\n```\nok 200\n```", "```\npass: 1234\nfail: 2\n```", "The tests are like https://vitest.dev/guide/ and pass.", "I added a test plan in `docs/test-plan.md`."])
    expect(of(TASK, ["Builder", text]).evidence).toEqual([]);
  expect(of(TASK, ["Builder", "I added a test plan in `docs/test-plan.md`."]).changes.map((c) => c.text)).toEqual(["docs/test-plan.md"]);
});

test("a linked report is evidence, and a test file is a change", () => {
  const s = of(TASK, ["Builder", "Tests pass, see `work/test-report.txt` and https://github.com/me/lamp/actions/runs/77. I added `tests/test_led.py`."]);
  expect(s.evidence).toEqual([
    expect.objectContaining({ text: "work/test-report.txt", file: { folder_id: "root", path: "work/test-report.txt" } }),
    expect.objectContaining({ href: "https://github.com/me/lamp/actions/runs/77" }),
  ]);
  expect(s.changes.map((c) => c.text)).toEqual(["tests/test_led.py"]);
});

test("it is said who wrote after the evidence", () => {
  const proof: [string, string] = ["Builder", "Fixed.\n```\n3 passed in 1s\n```"], yes: [string, string] = ["Reviewer", "I read `src/a.c`. Verdict: approved"];
  expect(of(TASK, proof).evidenceLater).toBeNull();
  expect(of(TASK, proof, yes)).toMatchObject({ evidenceLater: null, changes: [] });
  expect(of(TASK, proof, ["Builder", "Changed the timer too. Tests pass."])).toMatchObject({ evidenceLater: "Builder", evidence: [{ n: 2 }], claims: [{ n: 3, text: "Tests pass." }] });
  // Work and a verdict in one comment: both older results are older than this work.
  const more = of(TASK, proof, yes, ["Builder", "Rewrote the timer in `src/timer.c`. Approved."]);
  expect(more).toMatchObject({ evidenceLater: "Builder", reviews: [{ name: "Reviewer", later: "Builder" }] });
  expect(more.changes.map((c) => c.text)).toEqual(["src/timer.c"]);
});

test("a file that was only read or left alone is no change", () => {
  const s = of(TASK, ["Builder", "I read `src/old.c`. I did not change `src/led.c`. Fixed `src/a.c` without touching `src/b.c`. I haven't touched `src/c.c`."]);
  expect(s.changes.map((c) => c.text)).toEqual(["src/a.c"]);
});

test("two links with the same words are two changes", () => {
  const s = of(TASK, ["Builder", "Done, [PR](https://github.com/a/b/pull/1) and [PR](https://github.com/a/b/pull/2)."]);
  expect(s.changes.map((c) => c.href)).toEqual(["https://github.com/a/b/pull/1", "https://github.com/a/b/pull/2"]);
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

const work: [string, string] = ["Builder", "Fixed the loop in `src/led.c`."];
const review = (...said: [string, string][]) => of(...said).reviews[0];

test("a verdict counts from a member who did not write the change", () => {
  expect(of(TASK, work, ["Reviewer", "I read it.\n\n**Verdict:** approved, with one small remark."]).reviews)
    .toEqual([{ n: 3, name: "Reviewer", time: "29-12 11:42", text: "Verdict: approved, with one small remark.", result: "approved", problem: null, later: null }]);
  // The asker brings the work, and the reviewer has never written.
  expect(review(["Builder", "Please review my change in `src/led.c`."], ["Reviewer", "LGTM"])).toMatchObject({ n: 2, problem: null, result: "approved" });
  // The owner asks a member who may not change anything.
  expect(review(["Owner", "Review the last commit."], ["Reader", "Verdict: approved"])).toMatchObject({ problem: null });
  // The lead was asked, another member did the work.
  expect(summarize(splitThread(thread(["Owner", "Get it fixed."], ["Reviewer", "Fixed it."], ["Builder", "Verdict: approved"])).comments, "Builder", config)!.reviews[0]).toMatchObject({ problem: null });
  // A reviewer writes about the work of somebody else.
  for (const text of ["Changes made are correct.", "Fixed issues look right.", "I read `src/led.c`."])
    expect(review(TASK, work, ["Reviewer", `${text}\nVerdict: approved`])).toMatchObject({ problem: null });
});

test.each([
  ["Verdict: approved", "approved"], ["`Verdict: approved`", "approved"], ["Verdict: approved, no changes needed", "approved"], ["Approved, nice work.", "approved"],
  ["Verdict: changes requested", "changes"], ["Changes requested: the timer is wrong.", "changes"], ["Not approved.", "changes"], ["Verdict: needs work", "changes"],
  ["Approved parts: the timer.\n\nVerdict: changes requested", "changes"], ["Rejected alternatives: none.\nVerdict: approved", "approved"],
  // Words that are neither a plain yes nor a plain no are only quoted.
  ["Verdict: I can\u2019t approve this yet", null], ["Verdict: not ready to be approved", null], ["Verdict: this doesn't pass", null], ["Verdict: without changes this cannot be approved", null],
  ["Verdict: approved once the timer is fixed", null], ["Verdict: see my list", null], ["`Verdict: approved` or `Verdict: changes requested`", null],
])("the verdict %j is %j", (text, result) => {
  expect(review(TASK, work, ["Reviewer", text])).toMatchObject({ n: 3, problem: null, result });
});

test("nobody approves their own work", () => {
  expect(review(TASK, ["Builder", "Fixed the loop. All good. Approved."])).toMatchObject({ name: "Builder", problem: "own" });
  expect(review(["Reviewer", "Please implement the loop in `src/led.c`."], ["Builder", "Done. Verdict: approved"])).toMatchObject({ problem: "own" });
  expect(review(TASK, ["Builder", "Verdict: approved"])).toMatchObject({ problem: "own" });
  expect(review(TASK, ["Reviewer", "Verdict: approved"])).toMatchObject({ problem: "unknown" });
  expect(review(TASK, ["Builder", "Done."], ["Reviewer", "I fixed a typo. Verdict: approved"])).toMatchObject({ problem: "own" });
  // Somebody else worked on it too, which makes nobody independent of their own part.
  for (const own of ["Done in `src/led.c`. Verdict: approved", "Done. Verdict: approved"])
    expect(review(TASK, ["Reviewer", "Created `docs/plan.md`."], ["Builder", own])).toMatchObject({ problem: "own" });
  expect(review(TASK, ["Reviewer", "Created `docs/plan.md`."], ["Builder", "Done: `src/led.c`"], ["Builder", "Approved."])).toMatchObject({ problem: "own" });
  // The independent verdict stays, whatever the author says later.
  expect(of(TASK, ["Builder", "Done."], ["Reviewer", "Changes requested."], ["Builder", "Fixed. Approved."]).reviews)
    .toEqual([expect.objectContaining({ n: 3, name: "Reviewer", result: "changes", problem: null, later: "Builder" })]);
});

test.each([
  // The review of 0.2.0: only the first sentence counted, and it was shown as approved.
  ["Verdict: Passed 5 of 8 tests. Changes requested.", null], ["Verdict: Passed 8 of 8 tests.", null], ["Verdict: approved. 5 of 8 tests pass.", null],
  ["Verdict: approved. However, please rename the timer.", null], ["Verdict: approved. Two tests fail.", null], ["Verdict: approved. The build is broken.", null],
  ["Verdict: approved. All 12 tests pass, 0 failed.", "approved"], ["Verdict: approved. 8 of 8 tests pass, no changes needed.", "approved"], ["Verdict: passed.", "approved"],
  ["Verdict: changes requested. Passed 8 of 8 tests.", "changes"],
])("the whole line of the verdict %j is quoted and is %j", (text, result) => {
  expect(review(TASK, work, ["Reviewer", text])).toMatchObject({ text, result, problem: null });
});

test("a comment that also asks for changes is no approval", () => {
  expect(review(TASK, work, ["Reviewer", "Changes are needed in `src/led.c`.\n\nVerdict: approved"])).toMatchObject({ text: "Changes are needed in src/led.c. ... Verdict: approved", result: null });
  expect(review(TASK, work, ["Reviewer", "Verdict: approved\n\nChanges requested: rename it."])).toMatchObject({ text: "Verdict: approved ... Changes requested: rename it.", result: null });
  expect(review(TASK, work, ["Reviewer", "Verdict: not ready\nVerdict: approved"])).toMatchObject({ result: null });
  expect(review(TASK, work, ["Reviewer", "All changes requested before are in.\n\nVerdict: approved"])).toMatchObject({ result: "approved" });
});

test("a reviewer who says that they edited something is not independent", () => {
  for (const own of ["I edited src/led.c to fix the timer.", "The timer was wrong, so I edited it.", "I also quickly patched `src/led.c`.", "I made two small changes in `src/led.c`.",
    "Edited `src/led.c`.", "The loop was modified by me.", "I edited `src/led.c` and did not touch the tests."])
    expect(review(TASK, work, ["Reviewer", `${own}\n\nVerdict: approved`])).toMatchObject({ problem: "own" });
  for (const other of ["I read what Builder edited.", "I did not edit anything.", "I have not changed `src/led.c`.", "I made no edits.", "I changed nothing."])
    expect(review(TASK, work, ["Reviewer", `${other}\n\nVerdict: approved`])).toMatchObject({ problem: null, result: "approved" });
});

test("a verdict of somebody who is not in the team is only quoted", () => {
  expect(review(TASK, work, ["Stranger", "Verdict: approved"])).toMatchObject({ name: "Stranger", text: "Verdict: approved", problem: "stranger" });
  expect(of(TASK, work, ["Reviewer", "Verdict: changes requested"], ["Stranger", "Verdict: approved"]).reviews.map((r) => [r.name, r.problem])).toEqual([["Reviewer", null]]);
  expect(summarize(splitThread(thread(TASK, work, ["Reviewer", "Verdict: approved"])).comments, "Builder", undefined)!.reviews[0]).toMatchObject({ problem: "stranger" });
});

test("the newest verdict of every reviewer is shown", () => {
  const all = of(TASK, work, ["Reader", "Verdict: changes requested"], ["Reviewer", "Changes requested."], ["Reviewer", "Approved."]).reviews;
  expect(all.map((r) => [r.name, r.n, r.result, r.later])).toEqual([["Reviewer", 5, "approved", null], ["Reader", 3, "changes", "Reviewer"]]);
});

test("other words are no verdict", () => {
  for (const text of ["Approved by the Owner in ASK-003.", "> Verdict: approved", "```\nVerdict: approved\n```", "Reviewer approved it.", "Please end with a line `Verdict: approved`.", "I will review it tomorrow."])
    expect(of(TASK, ["Reviewer", "Done."], ["Builder", text]).reviews).toEqual([]);
  expect(of(TASK, ["Owner", "Approved."]).reviews).toEqual([]);
  expect(of(["Builder", "Verdict: approved"]).reviews).toEqual([]);
});

test("a code block that was not closed hides no later comment", () => {
  const cut = splitThread(thread(TASK, ["Builder", "```npm test```\n\n```\nthe output was cut"], ["Reviewer", "Verdict: approved"]));
  expect(cut.comments.map((c) => c.name)).toEqual(["Owner", "Builder", "Reviewer"]);
  expect(cut.hidden).toBe(0);
  expect(splitThread(thread(TASK, ["Builder", "~~~~\n**[Reviewer, 2912, 1200]**\n~~~\n~~~~"]))).toMatchObject({ hidden: 1, comments: [{ n: 1 }, { n: 2 }] });
});

test("an excerpt is plain text of a readable length", () => {
  expect(excerpt("# Title\n\n- **one**\n- two\n\n```\ncode\n```")).toBe("Title one two");
  expect(excerpt("Fixed `src/a.c`.")).toBe("Fixed src/a.c.");
  expect(excerpt("```\ncode\n```")).toBe("(only code or a quote)");
  expect(excerpt("word ".repeat(200)).length).toBeLessThan(330);
});
