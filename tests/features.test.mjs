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
  const folder = path.join(root, ".handoff/threads");
  const file = path.join(folder, fs.readdirSync(folder).find((f) => f.startsWith(thread + "-")));
  fs.appendFileSync(file, `\n**[${name}, 2912, 1200]**\n\n${text}\n`);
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
});
