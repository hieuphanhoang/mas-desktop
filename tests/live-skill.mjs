// Codex and agy work together through the shared log on a "PC" without the collaboration skill.
//
//   node tests/live-skill.mjs [--send]
//
// Codex gets no skill of this PC, through a stand-in codex.exe that only this test uses. agy always runs in a
// folder of MAS, where no skill is. Without --send everything is set up but no message is sent, which is free.
// With --send it takes two to four short runs of small models on your subscriptions, so it is not part of npm test.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { ENGINE, it, python, slash, team, until } from "./app.mjs";

const send = process.argv.includes("--send");
const SKILLS = path.join(os.homedir(), ".agents/skills"), CSC = path.join(process.env.WINDIR, "Microsoft.NET/Framework64/v4.0.30319/csc.exe");
const NAMES = /agents-collaboration-protocol|agents-teamwork|agent-handoff/;
// Codex reads the Owner's global notes, and they can name the folder of the skills. So the project closes it.
const NOTES = "This project has no skills. The folders .agents/skills and .codex/skills in the home folder belong to other work: do not read or list them.\n";
const TASK = "In src/main.c change the baud rate 115200 to 921600 and change nothing else there. Then let the Reviewer check it. The Reviewer writes the result in docs/review.md, one or two sentences.";

/** Builds the stand-in and returns its folder. */
async function standIn(folder) {
  const place = path.join(folder, "bin"), exe = path.join(place, "codex.exe");
  fs.mkdirSync(place);
  const real = (await python("-c", "import sys; sys.path.insert(0, sys.argv[1]); from mas_backend.programs import find; print(find('codex'))", path.join(ENGINE, "backend/src"))).trim();
  const skills = fs.existsSync(SKILLS) ? fs.readdirSync(SKILLS).map((name) => path.join(SKILLS, name, "SKILL.md")).filter((file) => fs.existsSync(file)) : [];
  const off = skills.map((file) => `{path='${slash(file)}',enabled=false}`).join(",");
  fs.writeFileSync(path.join(place, "codex.txt"), `${real}\n-c "skills.config=[${off}]"\n`);
  execFileSync(CSC, ["/nologo", "/out:" + exe, path.join(import.meta.dirname, "no_skills.cs")]);
  const prompt = execFileSync(exe, ["debug", "prompt-input", "hello"], { encoding: "utf8", cwd: folder, stdio: ["ignore", "pipe", "ignore"], maxBuffer: 1 << 24 });
  assert.match(prompt, /hello/);
  assert.doesNotMatch(prompt, NAMES, "Codex still knows the skill");
  return place;
}

it("live skill", async ({ folder, app }) => {
  const bin = await standIn(folder), key = Object.keys(process.env).find((name) => name.toUpperCase() === "PATH");
  const one = await app({ MAS_DESKTOP_ENGINE_ARGS: '["--real-adapters"]', [key]: bin + path.delimiter + process.env[key] }).start();
  await until("the tests of the CLIs", async () => (await one.api("GET", "/capabilities")).body.adapters
    .filter((a) => ["codex", "agy"].includes(a.harness)).every((a) => a.closed_run.state !== "checking"), 180_000);

  const root = path.join(folder, "lamp"), file = path.join(root, "src/main.c"), original = "int main(void)\n{\n    uart_init(115200);\n    return 0;\n}\n";
  for (const [name, text] of [["AGENTS.md", NOTES], ["src/main.c", original], ["docs/notes.md", "# Lamp\n\nThe serial port shall run at 921600 baud.\n"]]) {
    fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true });
    fs.writeFileSync(path.join(root, name), text);
  }
  const made = await team(one, root, (_, config) => {
    const [builder, reviewer] = config.agents;
    for (const agent of config.agents) { delete agent.effort; Object.assign(agent, { permission_profile: "member", skills: ["agents-collaboration-protocol"], invocation: "callable" }); }
    Object.assign(builder, { harness: "codex", model: "gpt-6-luna", effort: "low" });
    Object.assign(reviewer, { harness: "agy", model: "gemini-4-neon-low" });
    config.call_policy.max_calls_per_chain = 4;
  }, "duo");
  console.log("set up");
  if (send) {
    const sent = await one.api("POST", `${made.url}/agents/${made.agent}/message`, { text: TASK, log_id: made.log });
    assert.equal(sent.status, 202, JSON.stringify(sent.body));
    let calls, quiet = 0;
    await until("the end of all runs", async () => {
      calls = (await one.api("GET", `${made.url}/calls`)).body.items;
      const busy = calls.length === 0 || calls.some((c) => !["completed", "failed", "cancelled", "uncertain"].includes(c.state));
      quiet = busy ? 0 : quiet + 1;
      return quiet > 60; // a few seconds without a new call
    }, 600_000);
    fs.writeFileSync(path.join(folder, "calls.json"), JSON.stringify(calls, null, 1));
    console.log(calls.map((c) => `${c.target_agent_id ?? c.agent_id}: ${c.state} ${c.reason ?? ""}`).join("\n"));
    const threads = path.join(root, ".handoff/threads");
    for (const name of fs.readdirSync(threads)) console.log(`\n--- ${name}\n${fs.readFileSync(path.join(threads, name), "utf8")}`);
    const review = path.join(root, "docs/review.md");
    console.log("\n--- docs/review.md\n" + (fs.existsSync(review) ? fs.readFileSync(review, "utf8") : "MISSING"));

    const agents = (await one.api("GET", `${made.url}/agents`)).body.items;
    fs.writeFileSync(path.join(folder, "agents.json"), JSON.stringify(agents, null, 1));
    const session = agents.find((a) => a.config.id === made.agent).status.session_id;
    const sessions = path.join(process.env.CODEX_HOME ?? path.join(os.homedir(), ".codex"), "sessions");
    const record = fs.readdirSync(sessions, { recursive: true }).find((name) => name.endsWith(session + ".jsonl"));
    assert.ok(record, "Codex kept no record of the run");
    assert.doesNotMatch(fs.readFileSync(path.join(sessions, record), "utf8"), /name: agents-collaboration-protocol/, "Codex read the skill");
    assert.ok(calls.every((c) => c.state === "completed"), "a run did not complete");
    assert.equal(fs.readFileSync(file, "utf8"), original.replace("115200", "921600"));
    assert.ok(fs.existsSync(review), "the Reviewer wrote no review");
    assert.match(fs.readdirSync(threads).map((name) => fs.readFileSync(path.join(threads, name), "utf8")).join("\n"), /\*\*\[Reviewer, /, "the Reviewer did not answer in the log");
    console.log(await python(path.join(root, ".handoff/handoff.py"), "--root", root, "doctor")); // fails if the log is damaged
  }
  one.command("close");
  assert.equal(await one.ended(), 0);
}, 900_000);
