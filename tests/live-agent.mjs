// A real Claude agent changes a C file while the Owner has the same file open with unsaved text.
//
//   node tests/live-agent.mjs
//
// It uses one short run of the "haiku" model on your Claude subscription, so it is not part of npm test.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { it, startRun, team, until, withProject } from "./app.mjs";

const TASK = "In src/main.c change the baud rate 115200 to 921600. Change nothing else, start no other program and ask nothing. Then answer in the thread with one short sentence.";

it("live agent and Owner on the same file", async ({ folder, app }) => {
  const { one, ui, root, extra } = await withProject(folder, app, { MAS_DESKTOP_ENGINE_ARGS: '["--real-adapters"]' },
    (one, root) => team(one, root, (agent) => Object.assign(agent, { harness: "claude", model: "haiku", effort: "low", permission_profile: "member" })));
  const file = path.join(root, "src/main.c"), original = fs.readFileSync(file, "utf8");
  const shot = (name) => one.page.screenshot({ path: path.join(folder, name + ".png") });
  await ui.open("main.c");
  await ui.typeFirstLine("// mine");

  await startRun(one, extra, TASK);
  await until("the warning", async () => /Builder is running and could change this file/.test(await ui.status.innerText()));
  await shot("1-warning");
  await ui.tab("main.c, unsaved, changed on disk").waitFor({ timeout: 180_000 });
  const theirs = fs.readFileSync(file, "utf8");
  assert.equal(theirs, original.replace("115200", "921600"), "the agent changed something else");

  await one.page.keyboard.press("Control+s");
  const compare = one.page.getByRole("region", { name: "Compare versions" });
  await compare.waitFor();
  assert.equal(fs.readFileSync(file, "utf8"), theirs, "the save overwrote the agent's change");
  await shot("2-both-versions");
  await compare.getByRole("button", { name: "Copy this change into your version" }).last().click();
  await compare.getByRole("button", { name: "Save my version over it" }).click();
  await ui.tab("main.c").waitFor();
  assert.equal(fs.readFileSync(file, "utf8"), "// mine\r\n" + theirs);
  await shot("3-saved");

  await until("the end of the run", async () => (await one.api("GET", "/service")).body.runs.length === 0, 180_000);
  const { body } = await one.api("GET", `${extra.url}/calls`);
  console.log("the agent's run:", body.items.map((c) => [c.state, c.process_outcome, c.reason]));
  one.command("close");
  assert.equal(await one.ended(), 0);
}, 420_000);
