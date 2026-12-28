// The same question about a .c file through the Owner's subscriptions and through an API address with a key.
//
//   node tests/live-chat.mjs [ollama] [claude] [codex] [agy] [gemini]      (default: only ollama, which is free)
//
// claude, codex and agy each use one short run of a small model on your subscription, so this is not
// part of npm test. "ollama" needs Ollama on this computer; its key is made up. "gemini" asks Google with the
// key in GEMINI_API_KEY; its model is in Google's free tier, but Google may bill a project that has billing on.
// Both keys go through the app into Windows Credential Manager and are deleted at the end.
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { it, until, withProject } from "./app.mjs";

const WAYS = {
  ollama: { name: "Ollama with a key", model: "qwen3.5:latest", login: /API key/,
    connection: { provider: "openai_compatible", base_url: "http://127.0.0.1:11434/v1", key: "made-up-key-for-a-test-0042" } },
  claude: { name: "Claude subscription", model: "claude-haiku-5-5", effort: "low", login: /^Claude / },
  codex: { name: "ChatGPT subscription (Codex)", model: "gpt-6-luna", effort: "low", login: /ChatGPT/ },
  agy: { model: "gemini-4-neon-low", login: /Google/ },
  gemini: { name: "Gemini with a key", model: "gemini-3.6-flash", login: /API key/, connection: { provider: "google", key: process.env.GEMINI_API_KEY } },
};
const chosen = process.argv.slice(2).length ? process.argv.slice(2) : ["ollama"];
const QUESTION = "Which baud rate does main pass to uart_init? And in which other file is uart_init declared: look for it in the folder, and give its path and line as path:line. Answer in at most two sentences.";

const hashes = (root) => Object.fromEntries(fs.readdirSync(root, { recursive: true, withFileTypes: true }).filter((e) => e.isFile())
  .map((e) => path.join(e.parentPath, e.name)).sort().map((file) => [file, crypto.hash("sha256", fs.readFileSync(file))]));

it("live chat", async ({ folder, app }) => {
  const { one, ui, root } = await withProject(folder, app, { MAS_DESKTOP_ENGINE_ARGS: '["--real-adapters"]' });
  const before = hashes(root), { page } = one;
  const declared = fs.readFileSync(path.join(root, "include/uart.h"), "utf8").split(/\r?\n/).findIndex((line) => line.includes("uart_init")) + 1;
  assert.ok(declared > 0);
  const { body: { items } } = await one.api("GET", "/connections");
  WAYS.agy.name = items.find((c) => c.connection_id === "agy").name;
  const failed = [], keys = [];
  try {
    for (const { name, connection } of chosen.map((id) => WAYS[id]).filter((way) => way.connection)) {
      assert.ok(connection.key, `${name}: no key in the environment`);
      const made = await one.api("POST", "/connections", { name, ...connection });
      assert.equal(made.status, 201, `${name}: ${made.body?.error?.message ?? made.status}`);
      keys.push(made.body.connection_id);
    }
    if (keys.length) await page.reload();
    // The engine starts a CLI only after its own free test of the installed version.
    await until("the tests of the CLIs", async () => (await one.api("GET", "/capabilities")).body.adapters
      .filter((a) => chosen.includes(a.harness)).every((a) => a.closed_run?.state !== "checking"), 180_000);
    await ui.open("main.c");
    for (const id of chosen) {
      const way = WAYS[id], chat = page.getByRole("region", { name: "Chat", exact: true });
      try {
        if (!(await chat.count())) await page.keyboard.press("Control+j");
        await chat.getByRole("button", { name: "New chat" }).click();
        await ui.text.click();
        await page.keyboard.press("Control+Home");
        await page.keyboard.press("Control+l"); // nothing is selected: the whole file goes along
        await chat.getByLabel("Added to the question").waitFor();
        await chat.getByRole("radio", { name: new RegExp("^" + way.name.replace(/[()]/g, "\\$&")) }).check();
        const model = chat.getByRole("combobox", { name: /^Model/ }), effort = chat.getByRole("combobox", { name: /^Effort/ });
        await model.locator(`option[value="${way.model}"]`).waitFor({ state: "attached", timeout: 30_000 });
        await model.selectOption(way.model);
        if (way.effort) await effort.selectOption(way.effort, { timeout: 5_000 });
        await chat.getByRole("button", { name: "Start the chat" }).click();
        await chat.getByRole("textbox", { name: "Question" }).fill(QUESTION);
        await chat.getByRole("button", { name: "Send" }).click();
        const answer = chat.getByRole("article", { name: "Answer of " + way.name });
        await answer.waitFor();
        const begun = Date.now();
        await until("the end of the answer", async () => !(await answer.locator(".chat__working").count()), 300_000);
        await page.screenshot({ path: path.join(folder, `answer-${id}.png`) });
        const text = await answer.innerText(), by = await answer.locator(".chat__by").innerText();
        console.log(`\n--- ${id}, ${((Date.now() - begun) / 1000).toFixed(1)} s\n${text}`);
        assert.match(text, /115200|115,200/);
        assert.match(text, new RegExp(`include/uart\\.h:${declared}\\b`));
        assert.ok(by.includes(way.name), by);
        const { project_id } = (await one.api("GET", "/projects")).body.items[0];
        const { body: { config } } = await one.api("GET", "/projects/" + project_id);
        const place = `/projects/${project_id}/folders/${config.folders[0].id}/chats`;
        const { body: list } = await one.api("GET", place);
        const { body: doc } = await one.api("GET", `${place}/${list.items[0].chat_id}`);
        const last = doc.messages.at(-1);
        assert.deepEqual([last.state, last.reason, last.connection.name], ["done", null, way.name]);
        assert.match(last.login, way.login);
        assert.deepEqual(hashes(root), before, "the folder was changed");
      } catch (error) {
        failed.push(id);
        await page.screenshot({ path: path.join(folder, `failed-${id}.png`) });
        console.error(`${id}:`, error);
      }
    }
  } finally {
    for (const key of keys) assert.equal((await one.api("DELETE", "/connections/" + key)).status, 200, "a key of this test is still in Credential Manager");
  }
  assert.deepEqual(failed, []);
  one.command("close");
  assert.equal(await one.ended(), 0);
}, 900_000);
