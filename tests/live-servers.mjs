// Real agents use the one MCP server that the Owner chose for them; an agent without it cannot.
//
//   node tests/live-servers.mjs [--send] with:claude with:codex with:agy without:claude without:codex
//
// Without --send everything is set up but no message is sent, which is free. With --send each word is one
// short run of a small model on your subscription, so this is not part of npm test.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { it, team, until, withProject } from "./app.mjs";

const ENGINE = path.resolve(import.meta.dirname, "../engine/backend");
const PYTHON = path.join(ENGINE, ".venv/Scripts/python.exe"), SERVER = path.join(ENGINE, "tests/fixtures/mcp_server.py");
const MODELS = { claude: { model: "claude-haiku-5-5", effort: "low" }, codex: { model: "gpt-6-luna", effort: "low" }, agy: { model: "gemini-4-neon-low" } };
const words = process.argv.slice(2), send = words.includes("--send");
const cases = words.filter((w) => w !== "--send").map((w) => { const [kind, harness] = w.split(":"); return { kind, harness }; });
const LAST = "if you do not have this tool.";
const TASK = "Call the tool \"look\" of the MCP server \"notes\" once. Use no other way to get its result and change no file. Then answer in the thread with one short sentence: the exact text that the tool returned, or NO SUCH TOOL " + LAST;

it("live servers", async ({ folder, app }) => {
  const { one } = await withProject(folder, app, { MAS_DESKTOP_ENGINE_ARGS: '["--real-adapters"]' });
  const log = path.join(folder, "server.log");
  const events = () => (fs.existsSync(log) ? fs.readFileSync(log, "utf8").trim().split("\n").filter(Boolean).map(JSON.parse) : []);
  const ok = (answer, status = 200) => { assert.equal(answer.status, status, JSON.stringify(answer.body)); return answer.body; };

  const made = ok(await one.api("POST", "/mcp-servers", { name: "notes", kind: "local", command: PYTHON, arguments: [SERVER, "--log", log], values: [] }), 201);
  ok(await one.api("POST", `/mcp-servers/${made.server_id}/approve`, { digest: made.digest }));
  const tested = ok(await one.api("POST", `/mcp-servers/${made.server_id}/test`));
  assert.equal(tested.last_test.ok, true, JSON.stringify(tested.last_test));
  assert.deepEqual(tested.tools.map((t) => t.name).sort(), ["look", "note.add", "wipe"]);

  await until("the tests of the CLIs", async () => (await one.api("GET", "/capabilities")).body.adapters
    .filter((a) => cases.some((c) => c.harness === a.harness)).every((a) => a.closed_run.state !== "checking"), 180_000);
  const failed = [];
  for (const { kind, harness } of cases) {
    try {
      const root = path.join(folder, `${kind} ${harness}`);
      const made_ = await team(one, root, (agent) => { delete agent.effort; Object.assign(agent, { harness, permission_profile: "member" }, MODELS[harness]); });
      const place = `/projects/${made_.project}/agents/${made_.agent}`;
      const items = kind === "with" ? [{ server_id: made.server_id, tools: ["look"] }] : [];
      const chosen = ok(await one.api("PUT", `${place}/mcp-servers`, { items }));
      assert.deepEqual(chosen.items.map((i) => [i.name, i.tools, i.problem]), kind === "with" ? [["notes", ["look"], null]] : []);
      console.log(`${kind} ${harness}: set up`);
      if (!send) continue;
      const before = events().length, begun = Date.now();
      const sent = ok(await one.api("POST", `${made_.url}/agents/${made_.agent}/message`, { text: TASK, log_id: made_.log }), 202);
      let call;
      await until("the end of the run", async () => {
        call = (await one.api("GET", `${made_.url}/calls`)).body.items.find((c) => c.delivery_id === sent.delivery_id);
        return call && ["completed", "failed", "cancelled", "uncertain"].includes(call.state);
      }, 240_000);
      const seen = events().slice(before);
      console.log(`\n--- ${kind} ${harness}, ${((Date.now() - begun) / 1000).toFixed(0)} s\ncall: ${JSON.stringify(call)}\nserver: ${JSON.stringify(seen.map((e) => [e.event, e.tool ?? e.method]))}`);
      const threads = fs.readdirSync(root, { recursive: true }).filter((f) => f.endsWith(".md"))
        .map((f) => fs.readFileSync(path.join(root, f), "utf8")).filter((text) => text.includes(LAST));
      assert.equal(threads.length, 1, "one thread holds the message");
      const reply = threads[0].slice(threads[0].lastIndexOf(LAST) + LAST.length);
      console.log(reply);
      const called = seen.filter((e) => e.event === "called").map((e) => e.tool);
      assert.equal(call.state, "completed");
      if (kind === "with") {
        assert.deepEqual(called, ["look"]);
        assert.match(reply, /done: look/);
      } else {
        assert.deepEqual(seen, [], "the server was started for an agent that does not have it");
        assert.match(reply, /NO SUCH TOOL/);
        assert.doesNotMatch(reply, /done: look/);
      }
    } catch (error) {
      failed.push(`${kind} ${harness}`);
      console.error(`${kind} ${harness}:`, error);
    }
  }
  assert.deepEqual(failed, []);
  one.command("close");
  assert.equal(await one.ended(), 0);
}, 900_000);
