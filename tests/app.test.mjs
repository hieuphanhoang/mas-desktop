// The real app from outside: start, close, quit, crash, and what its page may do.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { describe } from "node:test";
import { it, python, PYTHON, readJson, slash, sleep, startRun, team, until, Workspace } from "./app.mjs";

const SLOW = JSON.stringify(["--fake-adapter", "--fake-delay", "1.5"]); // a run takes about 6 s

/** Windows paths, where the drive letter may come in either case. */
const assertSamePath = (seen, wanted) => assert.equal(path.resolve(seen).toLowerCase(), path.resolve(wanted).toLowerCase());

describe("app", { concurrency: 6 }, () => {
  it("first start on a clean PC asks nothing, and the page has no extra rights", async ({ app }) => {
    const one = await app().start();
    assert.deepEqual(one.dialogs(), []);
    assertSamePath(one.settings().stateDir, path.join(one.data, "state"));
    assert.equal(new URL(one.page.url()).pathname, "/workspace");

    const rights = await one.page.evaluate(async () => {
      const state = async (name) => (await navigator.permissions.query({ name })).state;
      const load = (url) => fetch(url, { mode: "no-cors" }).then(() => "loaded", () => "blocked");
      const image = (src) => new Promise((resolve) => { const i = new Image(); i.onload = () => resolve("loaded"); i.onerror = () => resolve("blocked"); i.src = src; });
      return {
        bridge: Object.keys(window.masDesktop).sort(), node: typeof require + typeof process,
        opened: window.open("https://example.com/") === null,
        geolocation: await state("geolocation"), notifications: await state("notifications"),
        internet: await load("https://example.com/"), image: await image("https://example.com/a.png"),
        status: await window.masDesktop.engineStatus(),
        links: [await window.masDesktop.openLink("https://example.com/docs"), await window.masDesktop.openLink("http://example.com/"),
          await window.masDesktop.openLink("file:///C:/Windows/notepad.exe"), await window.masDesktop.openLink("https://bank.com@evil.example/")],
      };
    });
    assert.deepEqual(rights, {
      bridge: ["engineStatus", "openLink", "pickFolders", "quit"], node: "undefinedundefined", opened: true,
      geolocation: "denied", notifications: "denied", internet: "blocked", image: "blocked", status: { state: "running" }, links: [true, false, false, false],
    });
    await until("the browser", () => one.stub("open-external").length >= 2);
    assert.deepEqual(new Set(one.stub("open-external").map((e) => e.url)), new Set(["https://example.com/", "https://example.com/docs"]));
    await one.page.evaluate(() => { location.href = "https://example.com/"; });
    await sleep(300);
    assert.equal(new URL(one.page.url()).hostname, "127.0.0.1");

    // A second start only shows the window of the first.
    await one.page.evaluate(() => localStorage.setItem("kept", "yes"));
    const shown = one.stub("shown").length;
    const second = await app().spawn();
    assert.equal(await second.ended(), 0);
    await until("the first window", () => one.stub("shown").length > shown);

    one.command("close"); // no agent works, so the X ends the app
    assert.equal(await one.ended(), 0);
    assert.equal(fs.existsSync(path.join(one.data, "state/instance.json")), false);
    const { port } = one.settings();
    const again = await app().start();
    assert.equal(again.settings().port, port);
    assert.equal(await again.page.evaluate(() => localStorage.getItem("kept")), "yes");
    await again.page.evaluate(() => window.masDesktop.quit());
    assert.equal(await again.ended(), 0);
  });

  /** Made-up MAS data with one project, and an app that finds it. */
  async function withOldData(folder, app, choice) {
    const old = path.join(folder, "old");
    fs.mkdirSync(path.join(folder, "project"));
    await python(path.join(import.meta.dirname, "make_state.py"), old, slash(path.join(folder, "project")));
    const before = fs.readFileSync(path.join(old, "registry.sqlite3"));
    const env = { MAS_DESKTOP_EXISTING: JSON.stringify([path.join(folder, "nothing-here"), old]) };
    const one = app(env);
    one.answer(["already on this computer", choice]);
    await one.start();
    const names = (await one.api("GET", "/projects")).body.items.map((p) => p.name);
    one.command("close");
    assert.equal(await one.ended(), 0);
    return { old, one, names, env, unchanged: before.equals(fs.readFileSync(path.join(old, "registry.sqlite3"))) };
  }

  it("fresh start leaves existing data alone", async ({ folder, app }) => {
    const { one, names, unchanged } = await withOldData(folder, app, "Start fresh");
    assert.deepEqual(names, []);
    assert.deepEqual([one.dialogs().length, one.dialogs()[0].buttons], [1, ["Use it", "Move it", "Start fresh", "Quit"]]);
    assert.match(one.dialogs()[0].detail, /1 project/);
    assertSamePath(one.settings().stateDir, path.join(one.data, "state"));
    assert.ok(unchanged);
  });

  it("existing data can be used where it is", async ({ folder, app }) => {
    const { one, old, names } = await withOldData(folder, app, "Use it");
    assert.deepEqual(names, ["Old project"]);
    assertSamePath(one.settings().stateDir, old);
  });

  it("moved data works, and a later fresh start never overwrites it", async ({ folder, app }) => {
    const { one, old, names, env } = await withOldData(folder, app, "Move it");
    assert.deepEqual(names, ["Old project"]);
    assertSamePath(one.settings().stateDir, path.join(one.data, "state"));
    assertSamePath(readJson(path.join(old, "migrated.json")).migrated_to, path.join(one.data, "state"));

    fs.rmSync(path.join(one.data, "settings.json")); // settings lost: the app's own data is offered
    const again = app(env);
    again.answer(["already on this computer", "Start fresh"]);
    await again.start();
    assertSamePath(again.settings().stateDir, path.join(one.data, "state-2"));
    again.command("close");
    assert.equal(await again.ended(), 0);

    // Settings lost once more: the newer data is offered first, and the older one is still there.
    fs.rmSync(path.join(one.data, "settings.json"));
    const third = app(env);
    third.answer(["state-2", "Show the next data"], ["already on this computer", "Quit"]);
    await third.spawn();
    assert.equal(await third.ended(), 0);
    assert.deepEqual(third.dialogs().map((d) => d.detail.split("\n")[0].split(/[\\/]/).at(-1)), ["state-2", "state"]);
    const last = app(env);
    last.answer(["state-2", "Use it"]);
    await last.start();
    assertSamePath(last.settings().stateDir, path.join(one.data, "state-2"));
    last.command("close");
    assert.equal(await last.ended(), 0);
  });

  it("other data never shows the folders and files of the last one", async ({ folder, app }) => {
    const [first, other] = ["first", "other"].map((name) => path.join(folder, name, "sample"));
    for (const root of [first, other]) { fs.mkdirSync(root, { recursive: true }); fs.writeFileSync(path.join(root, "main.c"), "int same;\n"); }
    const open = async (one, root) => {
      fs.writeFileSync(path.join(one.data, "folders.json"), JSON.stringify([root]));
      await one.page.getByRole("button", { name: "Open folder", exact: true }).first().click();
      const row = one.page.getByRole("treeitem", { level: 1 });
      await row.waitFor();
      assertSamePath(await row.evaluate((el) => (el.title || el.querySelector("[title]").title).replace(/\/$/, "")), root);
      await new Workspace(one.page).open("main.c");
    };
    const one = await app().start();
    await open(one, first);
    one.command("close");
    assert.equal(await one.ended(), 0);
    // As the README says for choosing the data again. The address stays the same, so the page still has its old view.
    const { stateDir: _, ...settings } = one.settings();
    fs.writeFileSync(path.join(one.data, "settings.json"), JSON.stringify(settings));

    const two = app();
    two.answer(["already on this computer", "Start fresh"]);
    await two.start();
    assert.equal(two.settings().port, settings.port);
    await two.page.getByRole("button", { name: "Open folder", exact: true }).first().waitFor();
    assert.deepEqual([await two.page.getByRole("treeitem").count(), await two.page.getByRole("tab").count()], [0, 0]);
    await open(two, other); // the same name, so the same project id
    const ui = new Workspace(two.page);
    await ui.typeFirstLine("// mine");
    await ui.save("main.c");
    assert.deepEqual([first, other].map((root) => fs.readFileSync(path.join(root, "main.c"), "utf8")), ["int same;\n", "// mine\nint same;\n"]);
    two.command("close");
    assert.equal(await two.ended(), 0);
  });

  it("waiting tasks block the move and are announced", async ({ folder, app }) => {
    const old = path.join(folder, "old");
    await python(path.join(import.meta.dirname, "make_state.py"), old, slash(folder), "2");
    const one = app({ MAS_DESKTOP_EXISTING: JSON.stringify([old]) });
    one.answer(["already on this computer", "Quit"]);
    await one.spawn();
    assert.equal(await one.ended(), 0);
    const [question] = one.dialogs();
    assert.deepEqual(question.buttons, ["Use it", "Start fresh", "Quit"]);
    assert.match(question.detail, /2 tasks are waiting.*use your model quota/s);
    assert.match(question.detail, /Moving is not possible now, because it still has 2 waiting tasks/);
    assert.equal(fs.existsSync(path.join(one.data, "settings.json")), false);
  });

  it("closing hides the window while an agent works, and quit can wait for it", async ({ folder, app }) => {
    const one = await app({ MAS_DESKTOP_ENGINE_ARGS: SLOW }).start();
    const ids = await team(one, path.join(folder, "project"));
    const call = await startRun(one, ids);
    one.command("close");
    await until("hidden", () => one.stub("hidden").length === 1);
    await until("the notice", () => one.stub("balloon").length > 0); // it comes just after the window is hidden
    assert.equal(one.stub("balloon").length, 1);
    assert.equal((await one.page.evaluate(() => window.masDesktop.engineStatus())).state, "running");

    one.answer(["still working. Quit", "Do not quit"]);
    await one.page.evaluate(() => window.masDesktop.quit());
    await until("the question", () => one.dialogs().length === 1);
    assert.match(one.dialogs()[0].detail, /in project, since/);
    await until("the answer", () => one.log().some((e) => e.event === "answer"));
    one.answer(["still working. Quit", "Quit when they finish"]);
    await one.page.evaluate(() => window.masDesktop.quit());
    await until("two questions", () => one.dialogs().length === 2);
    assert.equal(await one.ended(), 0);

    const again = await app().start();
    const { body: done } = await again.api("GET", `${ids.url}/calls/${call}`);
    assert.equal(done.process_outcome, "succeeded");
    again.command("close");
    assert.equal(await again.ended(), 0);
  });

  it("the installer can ask the app to quit, and a working agent is still asked about", async ({ folder, app }) => {
    const idle = await app().spawn("--quit-for-update"); // nothing runs, so there is nothing to end
    assert.equal(await idle.ended(), 0);
    assert.deepEqual([idle.log(), idle.stub("shown")], [[], []]);

    const one = await app({ MAS_DESKTOP_ENGINE_ARGS: SLOW }).start();
    await startRun(one, await team(one, path.join(folder, "project")));
    one.answer(["still working. Quit", "Do not quit"]);
    const ask = async () => assert.equal(await (await app().spawn("--quit-for-update")).ended(), 0);
    await ask();
    await until("the answer", () => one.log().some((e) => e.event === "answer" && e.answer === "stay"));
    assert.equal(one.child.exitCode, null);
    one.answer(["still working. Quit", "Quit when they finish"]);
    await ask();
    assert.equal(await one.ended(), 0);
  });

  it("quit can stop a working agent and leaves nothing unknown", async ({ folder, app }) => {
    const one = await app({ MAS_DESKTOP_ENGINE_ARGS: SLOW }).start();
    const ids = await team(one, path.join(folder, "project"));
    const call = await startRun(one, ids);
    one.answer(["still working. Quit", "Stop them and quit"]);
    await one.page.evaluate(() => window.masDesktop.quit());
    assert.equal(await one.ended(10_000), 0);

    const again = await app().start();
    assert.equal((await again.api("GET", `${ids.url}/calls/${call}`)).body.state, "cancelled");
    const { status } = (await again.api("GET", ids.url + "/agents")).body.items[0];
    assert.deepEqual([status.state, status.queue_paused], ["idle", false]);
    again.command("close");
    assert.equal(await again.ended(), 0);
  });

  it("quit counts a chat that is still answering, and can wait for it or stop it", async ({ folder, app }) => {
    const one = await app({ MAS_DESKTOP_ENGINE_ARGS: SLOW }).start();
    const { url, project } = await team(one, path.join(folder, "project"));
    const { body: { config } } = await one.api("GET", url);
    const chats = `/projects/${project}/folders/${config.folders[0].id}/chats`;
    const last = async (at, chat) => (await at.api("GET", `${chats}/${chat}`)).body.messages.at(-1);
    const quitWhileAnswering = async (at, choice) => {
      const { body: chat } = await at.api("POST", chats, { connection_id: "claude", model: "haiku" });
      assert.equal((await at.api("POST", `${chats}/${chat.chat_id}/messages`, { text: "Which pins?" })).status, 202);
      assert.equal((await last(at, chat.chat_id)).state, "running");
      at.answer(["1 chat is still working. Quit", choice]);
      await at.page.evaluate(() => window.masDesktop.quit());
      assert.equal(await at.ended(), 0);
      assert.match(at.dialogs()[0].detail, /Chat ".+" in project, since/);
      return chat.chat_id;
    };
    const first = await quitWhileAnswering(one, "Quit when they finish");
    const again = await app({ MAS_DESKTOP_ENGINE_ARGS: SLOW }).start(), done = await last(again, first);
    assert.equal(done.state, "done");
    assert.match(done.text, /simulated answer/);
    const second = await quitWhileAnswering(again, "Stop them and quit");
    const third = await app().start(), stopped = await last(third, second);
    assert.deepEqual([stopped.state, stopped.reason.code], ["failed", "interrupted"]);
    third.command("close");
    assert.equal(await third.ended(), 0);
  });

  it("unsaved text stops a quit until the Owner decides", async ({ app }) => {
    const one = await app().start();
    await one.page.evaluate(() => { document.body.insertAdjacentHTML("beforeend", "<button id=edit>Edit</button>"); addEventListener("beforeunload", (e) => e.preventDefault()); });
    await one.page.click("#edit"); // browsers ask only on pages that were used
    one.answer(["not saved", "Go back"]);
    one.command("close");
    await until("the question", () => one.dialogs().length === 1);
    await sleep(500);
    assert.equal((await one.api("GET", "/service")).body.state, "running");
    one.answer(["not saved", "Continue without saving"]);
    one.command("close");
    assert.equal(await one.ended(), 0);
    assert.equal(one.dialogs().length, 2);
  });

  it("a crashed engine starts again under the same page", async ({ app }) => {
    const one = await app().start();
    await one.page.evaluate(() => { window.unsaved = "still here"; });
    const { pid } = readJson(path.join(one.data, "state/instance.json"));
    process.kill(pid);
    await until("the question", () => one.dialogs().length === 1);
    assert.match(one.dialogs()[0].message, /stopped unexpectedly/);
    one.answer(["stopped unexpectedly", "Start it again"]);
    await until("a new engine", () => one.log().filter((e) => e.event === "engine" && e.ok).length === 2);
    assert.equal((await one.api("GET", "/projects")).status, 200);
    assert.equal(await one.page.evaluate(() => window.unsaved), "still here");
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a crashed page can be loaded again, and the app can still quit", async ({ app }) => {
    const one = await app().start();
    const crash = () => one.page.context().newCDPSession(one.page).then((cdp) => cdp.send("Page.crash")).catch(() => undefined);
    one.answer(["page of MAS Desktop stopped", "Load the page again"]);
    void crash();
    await until("the answer", () => one.log().some((e) => e.event === "answer"));
    await one.connect();
    assert.equal((await one.api("GET", "/service")).body.state, "running");
    one.answer(["page of MAS Desktop stopped", "Quit"]);
    void crash();
    assert.equal(await one.ended(), 0);
    assert.equal(one.dialogs().length, 2);
  });

  it("a page that does not load is tried again, and in the end the Owner is asked", async ({ app }) => {
    const one = app({ STUB_FAILED_LOADS: "5" });
    one.answer(["page of MAS Desktop could not be loaded", "Load the page again"]);
    await one.start();
    assert.equal(one.log().filter((e) => e.event === "window-failed").length, 5);
    assert.equal(one.dialogs().length, 2); // after four tries, and after the one that the Owner asked for
    assert.equal((await one.api("GET", "/service")).body.state, "running");
    await one.page.evaluate(() => window.masDesktop.quit());
    assert.equal(await one.ended(), 0);
  });

  it("work the Owner wants to finish is not cancelled because the engine answers late", async ({ folder, app }) => {
    const one = await app({ MAS_DESKTOP_ENGINE_ARGS: SLOW }).start();
    const ids = await team(one, path.join(folder, "project"));
    const call = await startRun(one, ids);
    const { pid } = readJson(path.join(one.data, "state/instance.json"));
    const engine = (action) => python("-c", "import psutil, sys; getattr(psutil.Process(int(sys.argv[1])), sys.argv[2])()", String(pid), action);
    await one.page.evaluate(() => window.masDesktop.quit());
    await until("the question", () => one.dialogs().length === 1);
    await engine("suspend"); // after the app knew about the work, before the answer
    one.answer(["still working. Quit", "Quit when they finish"], ["does not answer", "Keep waiting"]);
    await until("the second question", () => one.dialogs().length === 2 || one.child.exitCode !== null, 30_000);
    assert.equal(one.child.exitCode, null, "the app gave up");
    assert.deepEqual(one.dialogs()[1].buttons, ["Stop everything and quit", "Keep waiting"]);
    await until("the answer", () => one.log().filter((e) => e.event === "answer").length === 2);
    await engine("resume");
    assert.equal(await one.ended(), 0);

    const again = await app().start();
    assert.equal((await again.api("GET", `${ids.url}/calls/${call}`)).body.process_outcome, "succeeded");
    again.command("close");
    assert.equal(await again.ended(), 0);
  });

  it("an engine that hangs is ended only when the Owner says so", async ({ app }) => {
    const one = await app().start();
    const { pid } = readJson(path.join(one.data, "state/instance.json"));
    await python("-c", "import psutil, sys; psutil.Process(int(sys.argv[1])).suspend()", String(pid));
    one.answer(["does not answer", "Do not quit"]);
    one.command("close");
    await until("the answer", () => one.log().some((e) => e.event === "answer"), 15_000);
    assert.equal(one.child.exitCode, null);
    one.answer(["does not answer", "Stop everything and quit"]);
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("an engine of the mas command on the same data is stopped only when asked", async ({ folder, app }) => {
    const state = path.join(folder, "shared");
    const serve = async () => {
      const child = spawn(PYTHON, ["-I", "-X", "utf8", "-m", "mas_backend", "serve", "--fake-adapter", "--port", "0", "--state-dir", state], { stdio: "ignore" });
      const ended = new Promise((resolve) => child.once("exit", resolve));
      await until("mas serve", () => fs.existsSync(path.join(state, "instance.json")));
      return { child, ended };
    };
    const other = await serve();
    const one = app();
    fs.writeFileSync(path.join(one.data, "settings.json"), JSON.stringify({ stateDir: state }));
    one.answer(["already running on this data", "Open it in the browser"]);
    await one.spawn();
    assert.equal(await one.ended(), 0);
    assert.match(one.stub("open-external")[0].url, /^http:\/\/127\.0\.0\.1:\d+\/#start=[0-9a-f]{48}$/);
    assert.equal(other.child.exitCode, null);

    const two = app();
    two.answer(["already running on this data", "Stop it and start here"]);
    await two.start();
    assert.equal(await other.ended, 0);
    assert.equal((await two.api("GET", "/service")).body.started_by, "desktop");
    two.command("close");
    assert.equal(await two.ended(), 0);
  });

  it("a busy port is replaced, and the Owner is told", async ({ app }) => {
    const busy = net.createServer();
    const port = await new Promise((resolve) => busy.listen(0, "127.0.0.1", () => resolve(busy.address().port)));
    const one = app();
    fs.writeFileSync(path.join(one.data, "settings.json"), JSON.stringify({ port }));
    try {
      await one.start();
      assert.notEqual(one.settings().port, port);
      assert.ok(one.settings().port >= 20_000 && one.settings().port < 40_000);
      assert.match(one.stub("balloon")[0].content, /new one/);
    } finally {
      busy.close(); // or the test never ends
    }
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a failed start gives the reason and does not hang", async ({ folder, app }) => {
    const one = app();
    const moved = path.join(folder, "moved");
    fs.mkdirSync(moved);
    fs.writeFileSync(path.join(moved, "migrated.json"), JSON.stringify({ migrated_to: "D:/elsewhere" }));
    fs.writeFileSync(path.join(one.data, "settings.json"), JSON.stringify({ stateDir: moved }));
    one.answer(["could not start", "Choose the data again"]);
    await one.start(); // no other data exists, so it starts fresh
    assert.match(one.dialogs()[0].detail, /already migrated to D:\/elsewhere/);
    assertSamePath(one.settings().stateDir, path.join(one.data, "state"));
    one.command("close");
    assert.equal(await one.ended(), 0);

    const missing = app({ MAS_DESKTOP_ENGINE: path.join(folder, "no-engine") });
    missing.answer(["engine was not found", "Quit"]);
    await missing.spawn();
    assert.equal(await missing.ended(), 0);
  });
});
