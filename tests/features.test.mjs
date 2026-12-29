// The release checks of version 0.2.0 in the real app, with simulated agents.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe } from "node:test";
import { it, startRun, team, until } from "./app.mjs";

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
});
