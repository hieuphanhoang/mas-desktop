// Rules that need no window: what gets the secret, what the page may load, damaged settings, moves.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { freshFolder, dataQuestion, moveBlocker, ownFolders } from "../dist/firstStart.js";
import { clean, SettingsFile } from "../dist/settings.js";
import { mayRequest, webLink, withSecret } from "../dist/window.js";
import { busy, needed, otherEngineQuestion, quitQuestion, quitScheduleQuestion, unsavedQuestion, whyInTray } from "../dist/words.js";

const engine = { origin: "http://127.0.0.1:23456", secret: "5e".repeat(32) };
const SESSION = engine.origin + "/api/v1/session";

test("only a session request of the main frame carries the secret", () => {
  const sent = (url, mainFrame = true, to = engine) => withSecret({ Accept: "x" }, url, mainFrame, to)["X-MAS-Owner-Secret"];
  assert.equal(sent(SESSION), engine.secret);
  assert.equal(sent(SESSION + "?x=1"), engine.secret);
  for (const url of [engine.origin + "/api/v1/projects", engine.origin + "/api/v1/session/", "http://127.0.0.1:23457/api/v1/session",
    "http://localhost:23456/api/v1/session", "https://127.0.0.1:23456/api/v1/session"]) assert.equal(sent(url), undefined, url);
  assert.equal(sent(SESSION, false), undefined);
  assert.equal(sent(SESSION, true, null), undefined);
});

test("a page cannot send the header itself", () => {
  const headers = withSecret({ "x-mas-owner-secret": "guess", "X-Mas-Owner-Secret": "guess", Accept: "x" }, engine.origin + "/api/v1/projects", true, engine);
  assert.deepEqual(headers, { Accept: "x" });
  assert.equal(Object.values(withSecret({ "x-mas-owner-secret": "guess" }, SESSION, true, engine)).join(), engine.secret);
});

test("the page loads from its engine only", () => {
  for (const url of [engine.origin + "/assets/a.js", "data:image/png;base64,AA==", "devtools://devtools/bundled/x.js"]) assert.ok(mayRequest(url, engine), url);
  for (const url of ["https://example.com/", "http://127.0.0.1:1/", "http://127.0.0.1:23456.evil.example/", "file:///C:/Users", "ws://127.0.0.1:23456/", "ftp://127.0.0.1:23456/"]) {
    assert.ok(!mayRequest(url, engine), url);
  }
  assert.ok(!mayRequest(engine.origin + "/", null));
});

test("only plain https links leave the app", () => {
  assert.equal(webLink("https://example.com/a b"), "https://example.com/a%20b");
  for (const url of ["http://example.com", "javascript:alert(1)", "file:///C:/x", "ms-settings:", "https://user@example.com/", "https://", "", null, {}]) assert.equal(webLink(url), null, String(url));
});

test("damaged settings are ignored, good ones survive an update", () => {
  assert.deepEqual(clean(null), {});
  assert.deepEqual(clean({ stateDir: "relative", port: 80, window: { width: "wide" } }), {});
  assert.deepEqual(clean({ port: 70_000, window: { width: 10, height: 10, x: 1.5, y: 2 } }), { window: { width: 400, height: 300, maximized: false } });
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "mas-desktop-"));
  try {
    const file = path.join(folder, "new", "settings.json");
    const settings = new SettingsFile(file);
    assert.deepEqual(settings.read(), {});
    settings.update({ port: 23456 });
    settings.update({ stateDir: "D:\\data" });
    assert.deepEqual(settings.read(), { port: 23456, stateDir: "D:\\data" });
    fs.writeFileSync(file, "{ half");
    assert.deepEqual(settings.read(), {});
    assert.deepEqual(fs.readdirSync(path.dirname(file)), ["settings.json"]);
  } finally {
    fs.rmSync(folder, { recursive: true });
  }
});

test("a fresh start never lands on old data", () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "mas-desktop-"));
  try {
    assert.equal(freshFolder(folder), path.join(folder, "state"));
    for (const [name, file] of [["state", "registry.sqlite3"], ["state-2", "migrated.json"]]) {
      fs.mkdirSync(path.join(folder, name));
      fs.writeFileSync(path.join(folder, name, file), "");
    }
    assert.equal(freshFolder(folder), path.join(folder, "state-3"));
    for (const name of ["state-10", "state-x", "window"]) fs.mkdirSync(path.join(folder, name));
    assert.deepEqual(ownFolders(folder).map((one) => path.basename(one)), ["state-10", "state-2", "state"]);
    assert.deepEqual(ownFolders(path.join(folder, "nothing")), [path.join(folder, "nothing", "state")]);
  } finally {
    fs.rmSync(folder, { recursive: true });
  }
});

test("dialogs end with the safe answer, and offer a move only when it can work", () => {
  const info = { path: "D:\\old", registry: true, in_use: false, projects: 1, queued: 0, unfinished: 0, terminals: 0, problem: null };
  assert.equal(moveBlocker(info), null);
  assert.equal(moveBlocker({ ...info, unfinished: 1, terminals: 2 }), "it still has 1 unfinished run, 2 open terminals");
  assert.equal(moveBlocker({ ...info, in_use: true, projects: null, queued: null, unfinished: null, terminals: null }), "MAS is using it now");
  assert.deepEqual(dataQuestion(info, true).buttons.map((b) => b.id), ["use", "move", "fresh", "other", "quit"]);
  assert.deepEqual(dataQuestion({ ...info, queued: 1 }, false).buttons.map((b) => b.id), ["use", "fresh", "quit"]);

  const run = { project_id: "p", project_name: "Firmware", agent_id: "a", agent_name: "Fable", delivery_id: "d", started_at: "2026-12-25T10:00:00Z" };
  const work = { state: "running", started_by: "command", runs: Array(9).fill(run), queued_count: 1, terminals: [run] };
  const quit = quitQuestion(work);
  assert.equal(quit.buttons.at(-1).id, "stay");
  assert.match(quit.message, /^9 agents are still working/);
  assert.match(quit.detail, /and 1 more/);
  assert.match(quit.detail, /1 waiting task will stay.*\n1 terminal you opened/);
  assert.match(quitQuestion({ ...work, runs: [run] }).message, /^1 agent is still working/);
  // Chat answers count too; an engine without them still works (all cases above).
  const chat = { project_name: "Firmware", chat_title: "Pins", started_at: run.started_at };
  assert.match(quitQuestion({ ...work, runs: [], answers: [chat] }).message, /^1 chat is still working/);
  assert.match(quitQuestion({ ...work, runs: [], answers: [chat] }).detail, /Chat "Pins" in Firmware, since/);
  assert.match(quitQuestion({ ...work, runs: [run, run], answers: [chat] }).message, /^2 agents and 1 chat are still working/);
  assert.deepEqual([busy(null), busy({ ...work, answers: [] }), busy({ ...work, answers: [chat] })], [0, 9, 10]);
  // A schedule needs the app, too, and a quit names the run that it can cost. An older engine knows none.
  const idle = { ...work, runs: [], queued_count: 0, terminals: [] };
  const next_run = { project_name: "Firmware", title: "Review the last changes.", planned_at: "2027-01-04T02:00:00Z" };
  assert.deepEqual([needed(idle), needed({ ...idle, next_run: null }), needed(work), needed({ ...idle, next_run })], [false, false, true, true]);
  const planned = /"Review the last changes\." in Firmware is planned for \w{3},? \d Jan, \d\d:\d\d\. It is missed if MAS Desktop does not run then\./;
  const only = quitScheduleQuestion({ ...idle, next_run });
  assert.match(only.detail, planned);
  assert.deepEqual(only.buttons.map((b) => b.id), ["finish", "stay"]);
  assert.match(quitQuestion({ ...work, next_run }).detail, planned);
  assert.match(whyInTray({ ...idle, next_run }), /^It sends your scheduled requests, the next one on \w{3},? \d Jan, \d\d:\d\d\. Open or quit/);
  assert.match(whyInTray({ ...work, runs: [run], next_run }), /^1 agent is working\. Open or quit/);
  assert.match(otherEngineQuestion("D:\\old", { ...work, runs: [], answers: [chat] }, true).buttons[0].label, /when they finish/);
  assert.equal(unsavedQuestion.buttons.at(-1).id, "back");
  assert.deepEqual(otherEngineQuestion("D:\\old", null, true).buttons.map((b) => b.id), ["again", "quit"]);
  assert.deepEqual(otherEngineQuestion("D:\\old", work, true).buttons.map((b) => b.id), ["finish", "browser", "quit"]);
});
