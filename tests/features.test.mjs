// The release checks of version 0.2.0 in the real app, with simulated agents.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { describe } from "node:test";
import { it, python, sleep, startRun, team, until } from "./app.mjs";

const SLOW = JSON.stringify(["--fake-adapter", "--fake-delay", "1.5"]); // a run takes about 6 s

/** Goes to a page of the app without loading it again. */
const visit = (one, name) => one.page.getByRole("navigation", { name: "Main" }).getByRole("link", { name, exact: true }).click();

/** What an agent does when it answers in a thread. Simulated agents never do it by themselves. */
function sign(root, thread, name, text = "Done.") {
  fs.appendFileSync(threadFile(root, thread), `\n**[${name}, 2912, 1200]**\n\n${text}\n`);
}
function threadFile(root, thread) {
  const folder = path.join(root, ".handoff/threads");
  return path.join(folder, fs.readdirSync(folder).find((f) => f.startsWith(thread + "-")));
}

const calls = async (one, url) => (await one.api("GET", `${url}/calls?limit=100`)).body.items;
const settled = (one, url) => until("all work done", async () => (await calls(one, url)).every((c) => ["completed", "failed"].includes(c.state)), 40_000);

describe("version 0.2.0", { concurrency: 4 }, () => {
  it("the lead gets one request while it works, and a missing reply is one entry with its run", async ({ folder, app }) => {
    const one = await app({ MAS_DESKTOP_ENGINE_ARGS: SLOW }).start();
    const root = path.join(folder, "project");
    const duo = await team(one, root, (_, config) => config.agents.reverse(), "duo"); // the reviewer is first now
    const builder = { ...duo, agent: "builder" };
    await visit(one, "Projects");
    await one.page.getByRole("table").getByRole("link", { name: "project", exact: true }).click();
    const lead = one.page.getByRole("combobox", { name: "Lead", exact: true });
    assert.match(await lead.locator("option:checked").textContent(), /first member with a log \(Reviewer\)/);
    await lead.selectOption({ label: "Builder" });

    await startRun(one, builder, "The work before.");
    await one.page.getByRole("link", { name: "Write to the lead" }).click();
    const form = one.page.getByRole("form", { name: "Request to the lead" });
    await form.getByText("Builder is working. Your request waits until the work before it is done.").waitFor();
    const text = "Check the tests.\n\n  Keep *this* spacing.";
    await form.getByRole("textbox").fill(text);
    await form.getByRole("button", { name: "Send to Builder" }).click();
    await form.getByText("It starts when the work before it is done.").waitFor();
    const [request, before, ...more] = await calls(one, duo.url);
    assert.deepEqual([more, request.agent_id, request.state, before.agent_id], [[], "builder", "queued", "builder"]);
    const thread = await one.api("GET", `${duo.url}/logs/${duo.log}/threads/${request.thread_ref.thread_id}`);
    assert.ok(thread.body.markdown.replaceAll("\r\n", "\n").includes(text));

    sign(root, before.thread_ref.thread_id, "Builder"); // the first run answers, the second one does not
    await settled(one, duo.url);
    await visit(one, "Projects");
    await visit(one, "Inbox"); // the list is read again
    const list = one.page.getByRole("list", { name: "Needs attention" });
    await list.getByRole("button", { name: /Builder did not reply/ }).click({ timeout: 40_000 });
    assert.equal(await list.getByRole("listitem").count(), 1);
    await one.page.getByRole("link", { name: "Open the run" }).click();
    await one.page.getByRole("complementary", { name: "Builder panel" }).getByText("no member reply was fabricated").waitFor();
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("after a bare \"done\" a thread shows the reply, and leaves tests, review and the owner's decision open", async ({ folder, app }) => {
    const one = await app().start();
    const root = path.join(folder, "project");
    const duo = await team(one, root, undefined, "duo");
    await startRun(one, { ...duo, agent: "builder" }, "Please add a blink pattern.");
    const id = (await calls(one, duo.url))[0].thread_ref.thread_id;
    sign(root, id, "Builder", "done");
    await settled(one, duo.url);
    await visit(one, "Threads");
    await one.page.getByLabel("Project").selectOption({ value: duo.project });
    await one.page.getByRole("link", { name: new RegExp(id) }).click();
    const summary = one.page.getByRole("region", { name: "Summary" });
    for (const text of ["Please add a blink pattern.", "done", "No test evidence", "Not reviewed", "Not accepted by you"])
      await summary.getByText(text, { exact: true }).waitFor();
    // Accepting is the owner's own note: the thread stays as it is, and nobody starts to work.
    const before = fs.readFileSync(threadFile(root, id), "utf8");
    await summary.getByRole("button", { name: "Accept the result" }).click();
    await summary.getByText(/^You accepted this result on/).waitFor();
    assert.equal(fs.readFileSync(threadFile(root, id), "utf8"), before);
    assert.equal((await calls(one, duo.url)).length, 1);
    // The page follows the thread: another comment makes the decision old.
    sign(root, id, "Builder", "Changed `src/led.c` once more. All tests pass.");
    await summary.getByText(/^You accepted an earlier state on/).waitFor({ timeout: 20_000 });
    await summary.getByText("No test evidence", { exact: true }).waitFor();
    await summary.getByText("Reported by Builder:").waitFor();
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a saved team fits another folder, names the missing test folder and never leads back to the old project", async ({ folder, app }) => {
    const one = await app().start();
    const first = path.join(folder, "first"), second = path.join(folder, "second"), slash = (p) => p.replaceAll("\\", "/");
    for (const place of [path.join(first, "tests"), path.join(second, "src")]) fs.mkdirSync(place, { recursive: true });
    await team(one, first, (_, config) => { config.agents[1].effort = "high"; }, "duo");
    await visit(one, "Projects");
    await one.page.getByRole("table").getByRole("link", { name: "first", exact: true }).click();
    await one.page.getByRole("button", { name: "Edit project" }).click();
    await one.page.getByRole("button", { name: "Save as template" }).click();
    const form = one.page.getByRole("form", { name: "Save as template" });
    await form.getByLabel("Name of the team").fill("Lamp team");
    await form.getByRole("button", { name: "Save template" }).click();
    await one.page.getByText("Saved as Lamp team.").waitFor();

    // The second folder is open in the Workspace, so it is a project already, one without a team.
    const { body: opened } = await one.api("POST", "/projects/open-folder", { root: slash(second) });
    await one.page.getByRole("link", { name: "Quick Task", exact: true }).click();
    await one.page.getByLabel("Root folder").fill(second);
    await one.page.getByRole("button", { name: "Inspect folder" }).click();
    await one.page.getByText("which has no team yet").waitFor();
    await one.page.getByRole("group", { name: "Saved teams" }).getByRole("button", { name: /^Lamp team/ }).click();
    const fit = one.page.getByRole("region", { name: "The saved team in this folder" });
    await fit.getByText("Not in this folder. Reviewer gets no access to it.").waitFor();
    await fit.getByText(`${slash(second)}/src`).waitFor();
    assert.equal(await one.page.getByRole("group", { name: "Agent reviewer" }).getByLabel(/^Owns/).inputValue(), "");
    assert.deepEqual(fs.readdirSync(second), ["src"]); // up to here only a draft

    await one.page.getByRole("button", { name: "Register and preview" }).click();
    await one.page.getByRole("button", { name: "Apply these files" }).click();
    await one.page.getByText("Files written. No agent has been started.").waitFor();
    const { body: { config } } = await one.api("GET", "/projects/" + opened.project_id);
    assert.deepEqual(config.agents.map((a) => [a.name, a.effort, a.owns.map((o) => o.path)]), [["Builder", undefined, ["src"]], ["Reviewer", "high", []]]);
    const written = fs.readFileSync(path.join(second, ".agents/mas/project.json"), "utf8") + fs.readFileSync(path.join(second, ".handoff/ROSTER.md"), "utf8");
    for (const text of [JSON.stringify(config), written]) assert.ok(!text.includes(slash(first)));
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a pinned decision is still there after a restart, and a second project with the same team does not have it", async ({ folder, app }) => {
    let one = await app().start();
    const first = path.join(folder, "first"), second = path.join(folder, "second");
    fs.mkdirSync(path.join(second, "src"), { recursive: true });
    const duo = await team(one, first, undefined, "duo");
    await startRun(one, { ...duo, agent: "builder" }, "Which database do we use?");
    const id = (await calls(one, duo.url))[0].thread_ref.thread_id;
    sign(first, id, "Builder", "We keep SQLite.");
    await settled(one, duo.url);
    const { body: { config } } = await one.api("GET", duo.url);
    assert.equal((await one.api("POST", "/templates", { name: "Lamp team", config })).status, 201);
    const files = () => fs.readdirSync(first, { recursive: true }).sort().map((f) => [f, fs.statSync(path.join(first, f)).mtimeMs]);
    const before = files();
    await visit(one, "Threads");
    await one.page.getByLabel("Project").selectOption({ value: duo.project });
    await one.page.getByRole("link", { name: new RegExp(id) }).click();
    await one.page.getByRole("button", { name: "Pin comment 2 by Builder" }).click();
    const pin = one.page.getByRole("form", { name: "Pin note" });
    assert.equal(await pin.getByRole("textbox").inputValue(), "We keep SQLite.");
    await pin.getByRole("button", { name: "Pin note" }).click();
    await one.page.getByRole("link", { name: "Pinned as decision" }).waitFor();
    assert.deepEqual(files(), before); // the note is in the data of MAS only
    one.command("close");
    assert.equal(await one.ended(), 0);

    one = await app().start();
    await visit(one, "Projects");
    await one.page.getByRole("table").getByRole("link", { name: "first", exact: true }).click();
    await one.page.getByRole("link", { name: "Write to the lead" }).click();
    const form = one.page.getByRole("form", { name: "Request to the lead" });
    const notes = form.getByRole("region", { name: "Project notes that go with it" });
    await notes.getByText("We keep SQLite.").waitFor();
    const text = "Add a column.\n\n  Keep *this* spacing.";
    await form.getByRole("textbox").fill(text);
    await form.getByRole("button", { name: "Send to Builder" }).click();
    await form.getByRole("status").getByRole("link").waitFor();
    const [sent] = await calls(one, duo.url);
    const written = fs.readFileSync(threadFile(first, sent.thread_ref.thread_id), "utf8").replaceAll("\r\n", "\n");
    assert.ok(written.includes(text) && !written.includes("SQLite"));
    await notes.getByRole("link", { name: id }).click();
    await one.page.locator("#comment-2:focus").getByText("We keep SQLite.").waitFor();

    await visit(one, "Projects");
    await one.page.getByRole("link", { name: "+ Quick Task" }).click();
    await one.page.getByLabel("Root folder").fill(second);
    await one.page.getByRole("button", { name: "Inspect folder" }).click();
    await one.page.getByRole("group", { name: "Saved teams" }).getByRole("button", { name: /^Lamp team/ }).click();
    await one.page.getByRole("button", { name: "Register and preview" }).click();
    await one.page.getByRole("button", { name: "Apply these files" }).click();
    await one.page.getByText("Files written. No agent has been started.").waitFor();
    await one.page.getByText("No project notes go with it.").waitFor();
    assert.equal(await one.page.getByText("SQLite").count(), 0);
    await settled(one, duo.url);
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a review without a fitting connection is explained, and nothing is started or sent", async ({ folder, app }) => {
    const asked = []; // what a provider would get
    const provider = http.createServer((request, response) => { asked.push(`${request.method} ${request.url}`); response.end('{"data": []}'); });
    await new Promise((ready) => provider.listen(0, "127.0.0.1", ready));
    try {
      const root = path.join(folder, "project");
      fs.mkdirSync(path.join(root, "src"), { recursive: true });
      // The real adapters, but no program of a provider is installed. The only other connection serves opencode agents.
      const one = await app({ MAS_DESKTOP_ENGINE_ARGS: '["--real-adapters"]', MAS_PATH_ONLY: "1", PATH: `${process.env.SystemRoot}\\System32` }).start();
      const own = { name: "Lab server", provider: "openai_compatible", base_url: `http://127.0.0.1:${provider.address().port}/v1`, key: null };
      assert.equal((await one.api("POST", "/connections", own)).status, 201);
      await visit(one, "Projects");
      await one.page.getByRole("link", { name: "+ Quick Task" }).click();
      await one.page.getByLabel("Root folder").fill(root);
      await one.page.getByRole("button", { name: "Inspect folder" }).click();
      await one.page.getByRole("group", { name: "Presets" }).getByRole("button", { name: /^Builder \+ Reviewer/ }).click();
      await one.page.getByLabel(/^Message to/).fill("Review the driver, read-only. The secret word is heron.");
      const reviewer = one.page.getByRole("group", { name: "Agent reviewer" });
      await reviewer.getByLabel("Harness").selectOption("codex");
      await reviewer.getByRole("button", { name: "Recommend" }).click();
      const answer = reviewer.getByRole("group", { name: "Recommendation for Reviewer" });
      await answer.getByText("No connection fits.").waitFor();
      assert.deepEqual(await answer.getByRole("listitem").allInnerTexts(), [
        "ChatGPT subscription (Codex) is not installed on this computer.", "Lab server works only with agents of the type opencode."]);
      assert.equal(await answer.getByLabel("Kind of work").inputValue(), "review");
      assert.equal(await answer.getByRole("button", { name: "Use it" }).count(), 0);
      assert.deepEqual((await one.api("GET", "/projects")).body.items, []); // no project, so no request and no run
      assert.deepEqual(asked, []);
      assert.ok(!fs.readdirSync(one.data, { recursive: true, withFileTypes: true })
        .some((e) => e.isFile() && e.name.endsWith(".log") && fs.readFileSync(path.join(e.parentPath, e.name), "utf8").includes("heron")));
      one.command("close");
      assert.equal(await one.ended(), 0);
    } finally {
      provider.close();
    }
  });

  it("a recommended model is used when the owner takes it", async ({ folder, app }) => {
    const one = await app().start();
    const root = path.join(folder, "project");
    fs.mkdirSync(path.join(root, "src"), { recursive: true });
    await visit(one, "Projects");
    await one.page.getByRole("link", { name: "+ Quick Task" }).click();
    await one.page.getByLabel("Root folder").fill(root);
    await one.page.getByRole("button", { name: "Inspect folder" }).click();
    await one.page.getByRole("group", { name: "Presets" }).getByRole("button", { name: /^Builder \+ Reviewer/ }).click();
    await one.page.getByLabel(/^Message to/).fill("Fix a typo in the text of the help page.");
    await one.page.getByText('You could use the team "Solo"').waitFor();
    const builder = one.page.getByRole("group", { name: "Agent builder" }), before = await builder.getByLabel("Model").inputValue();
    await builder.getByRole("button", { name: "Recommend" }).click();
    const answer = builder.getByRole("group", { name: "Recommendation for Builder" });
    await answer.getByText('Claude Code says about this model: "Fast, for simple tasks"').waitFor();
    assert.equal(await builder.getByLabel("Model").inputValue(), before);
    await answer.getByRole("button", { name: "Use it" }).click();
    assert.equal(await builder.getByLabel("Model").inputValue(), "simulated-small");
    await one.page.getByRole("button", { name: "Register and preview" }).click();
    await one.page.getByRole("button", { name: "Apply these files" }).waitFor();
    const [project] = (await one.api("GET", "/projects")).body.items;
    const { config } = (await one.api("GET", `/projects/${project.project_id}`)).body;
    assert.deepEqual(config.agents.map((a) => [a.id, a.model === "simulated-small"]), [["builder", true], ["reviewer", false]]); // the reviewer stays as it was
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a chat with tokens and a run without are both counted, with a partial total and no invented charge", async ({ folder, app }) => {
    const one = await app().start();
    const { url, project, ...duo } = await team(one, path.join(folder, "Lamp board"), (_, config) => { config.project.name = "Lamp board"; }, "duo");
    await startRun(one, { ...duo, url, agent: "builder" }, "Add a blink pattern.");
    const chats = `${url}/folders/${(await one.api("GET", url)).body.config.folders[0].id}/chats`;
    const { body: { chat_id: chat } } = await one.api("POST", chats, { connection_id: "claude", model: "haiku" });
    assert.equal((await one.api("POST", `${chats}/${chat}/messages`, { text: "Which pins?" })).status, 202);
    await until("the answer", async () => (await one.api("GET", `${chats}/${chat}`)).body.messages.at(-1).state === "done", 20_000);
    await settled(one, url);

    const rows = async (name) => (await one.page.getByRole("table", { name }).getByRole("row").all())
      .reduce(async (list, row) => [...(await list), await row.locator("th, td").allInnerTexts()], []);
    const plain = (cells) => cells.map((cell) => cell.replace(/\s+/g, " ").trim());
    await visit(one, "Connections");
    await one.page.getByRole("button", { name: "Usage", exact: true }).click();
    await one.page.getByRole("table", { name: "Usage by project" }).waitFor();
    assert.deepEqual((await rows("Usage by project")).slice(1).map(plain), [["Lamp board", "1", "1", "1,200 partial", "Unavailable", "90 partial", "Unavailable"]]);
    await one.page.getByText("1 of 2 runs and chat turns has no complete count").waitFor();
    await one.page.getByRole("button", { name: "Model", exact: true }).click();
    const models = (await rows("Usage by model")).slice(1).map(plain);
    assert.deepEqual([models.length, models[0].slice(0, 4), models[1].slice(1, 4), models[2].slice(0, 4)],
      [3, ["haiku", "0", "1", "1,200"], ["1", "0", "Unavailable"], ["Total", "1", "1", "1,200 partial"]]);

    // What was used stays counted when the chat is deleted, and after a restart.
    assert.equal((await one.api("DELETE", `${chats}/${chat}`)).status, 200);
    one.command("close");
    assert.equal(await one.ended(), 0);
    const again = await app().start();
    const { body } = await again.api("GET", "/usage?period=week");
    assert.deepEqual(body.items.map((i) => [i.project_id, i.runs, i.chat_turns, i.input_tokens]).sort(), [[project, 0, 1, 1200], [project, 1, 0, null]]);
    again.command("close");
    assert.equal(await again.ended(), 0);
  });

  it("a planned request waits once for the busy lead, also after a restart, and a time without MAS is only told", async ({ folder, app }) => {
    const LONG = JSON.stringify(["--fake-adapter", "--fake-delay", "60"]);
    let one = await app({ MAS_DESKTOP_ENGINE_ARGS: LONG }).start();
    const solo = await team(one, path.join(folder, "project"));
    const { body: { config } } = await one.api("GET", solo.url);
    await visit(one, "Projects");
    await one.page.getByRole("table").getByRole("link", { name: "project", exact: true }).click();

    // The next full minute that is far enough away for the steps before it.
    const at = new Date(Math.ceil((Date.now() + 30_000) / 60_000) * 60_000);
    const time = at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: config.project.timezone });
    await one.page.getByRole("button", { name: "Schedule a request" }).click();
    const form = one.page.getByRole("form", { name: "Save schedule" });
    await form.getByRole("textbox", { name: /^Request to the lead/ }).fill("Review the last changes.");
    await form.getByLabel("At", { exact: true }).fill(time);
    await form.getByRole("button", { name: "Save schedule" }).click();
    const list = one.page.getByRole("list", { name: "Scheduled requests" });
    await list.getByText("paused", { exact: true }).waitFor();
    assert.equal((await one.api("GET", "/service")).body.next_run, null); // nothing is sent before the owner enables it
    await list.getByRole("button", { name: "Check and enable" }).click();
    const check = list.getByRole("region", { name: "Check before you enable it" });
    for (const text of ["Next run", config.agents[0].name + ", the lead of this project", "No project notes go with it."]) await check.getByText(text).first().waitFor();
    await check.getByText(config.agents[0].model).waitFor();
    await check.getByRole("button", { name: "Enable", exact: true }).click();
    await list.getByText(/^Next run: /).waitFor();
    assert.equal((await one.api("GET", "/service")).body.next_run.planned_at, at.toISOString().replace(".000Z", "Z"));

    // Closing the window does not end the app any more, which is said once.
    one.command("close");
    await until("a word about the tray", () => one.stub("balloon").length === 1);
    assert.equal(one.stub("hidden").length, 1);
    assert.match(one.stub("balloon")[0].content, /^It sends your scheduled requests, the next one on .+ Open or quit the app with its tray icon\.$/);
    const before = await startRun(one, solo, "The work before.");
    const planned = async () => (await calls(one, solo.url)).filter((c) => c.delivery_id !== before);
    const [request] = await until("the planned request", async () => { const all = await planned(); return all.length > 0 && all; }, 90_000);
    assert.ok(Date.now() >= at.getTime());
    assert.equal(request.state, "queued");

    // The quit names the next run. What waits is still there after the restart, once.
    const quit = async (question, button) => {
      one.answer([question, button]);
      await one.page.evaluate(() => window.masDesktop.quit());
      assert.equal(await one.ended(), 0);
      return one.dialogs().at(-1).detail;
    };
    assert.match(await quit("still working. Quit", "Stop them and quit"), /1 waiting task will stay.+\nThe scheduled request "Review the last changes\." in project is planned for/);
    one = await app().start();
    await until("the end of the planned request", async () => (await planned())[0].state === "failed", 40_000); // simulated agents never reply
    assert.deepEqual((await planned()).map((c) => c.delivery_id), [request.delivery_id]);

    // MAS is closed over the next planned time. Nobody can wait for tomorrow, so the time is moved to one that just passed.
    await quit("It sends scheduled requests only while it runs", "Quit");
    const passed = new Date(at.getTime() + 1_000).toISOString().replace(".000Z", "Z");
    await python("-c", "import sqlite3, sys\ndb = sqlite3.connect(sys.argv[1])\ndb.execute(\"UPDATE documents SET data=json_set(data,'$.next_at',?) WHERE kind='schedule'\", sys.argv[2:])\ndb.commit()",
      path.join(one.settings().stateDir, "registry.sqlite3"), passed);
    one = await app().start();
    await visit(one, "Inbox");
    const entries = one.page.getByRole("list", { name: "Needs attention" }).getByRole("button", { name: /A scheduled request was missed/ });
    await entries.first().click();
    assert.equal(await entries.count(), 1);
    await one.page.getByText(/"Review the last changes\." was planned for .+ Nothing was sent, so no quota was used\./).waitFor();
    await sleep(2_500); // the engine looks every second
    assert.equal((await planned()).length, 1);
    // The owner decides.
    await one.page.getByRole("button", { name: "Run it now" }).click();
    await until("a second request", async () => (await planned()).length === 2);
    await until("the entry to go away", async () => (await entries.count()) === 0);
    await until("the end of the second request", async () => (await planned()).every((c) => c.state === "failed"), 40_000);
    await quit("It sends scheduled requests only while it runs", "Quit");
  }, 300_000);
});
