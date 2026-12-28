// Starts the real app on throwaway data with a simulated engine, and looks at it from outside.
import { execFile, spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { test } from "node:test";
import { promisify } from "node:util";
import { chromium } from "playwright-core";

const run = promisify(execFile);
export const APP = path.join(import.meta.dirname, "..");
export const ENGINE = process.env.MAS_DESKTOP_ENGINE ?? path.join(APP, "engine");
export const PYTHON = path.join(ENGINE, "backend/.venv/Scripts/python.exe");
const ELECTRON = path.join(APP, "node_modules/electron/dist/electron.exe");
const WORK = path.join(APP, "work/app-tests");

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const lines = (file) => (fs.existsSync(file) ? fs.readFileSync(file, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)) : []);
export const readJson = (file) => JSON.parse(fs.readFileSync(file, "utf8"));
export const slash = (file) => file.replaceAll("\\", "/");

export async function until(what, check, ms = 20_000) {
  for (const end = Date.now() + ms; ;) {
    const value = await check();
    if (value) return value;
    if (Date.now() > end) throw new Error("timed out: " + what);
    await sleep(50);
  }
}

export const freePort = () => new Promise((resolve) => {
  const probe = net.createServer().listen(0, "127.0.0.1", () => { const { port } = probe.address(); probe.close(() => resolve(port)); });
});

export const python = async (...args) => (await run(PYTHON, ["-I", "-X", "utf8", ...args], { maxBuffer: 1024 * 1024 })).stdout;

/** Processes whose command line contains the text: [[pid, parent, name], ...]. */
export const processes = async (text) => JSON.parse(await python(path.join(import.meta.dirname, "processes.py"), text));

/** An empty folder for one test. Only folders below work/app-tests are ever deleted. */
function fresh(name) {
  const folder = path.join(WORK, name);
  fs.rmSync(folder, { recursive: true, force: true, maxRetries: 10 });
  fs.mkdirSync(path.join(folder, "data"), { recursive: true });
  return folder;
}

export class App {
  constructor(folder, env = {}) {
    this.data = path.join(folder, "data");
    this.env = env;
  }

  /** Answers for native dialogs: [text in the question, button]. An unanswered dialog stays open. */
  answer(...rules) { fs.writeFileSync(path.join(this.data, "answers.json"), JSON.stringify(rules)); }
  log() { return lines(path.join(this.data, "logs/desktop.log")).slice(this.logFrom); }
  stub(event) { return lines(path.join(this.data, "stub.jsonl")).slice(this.stubFrom).filter((e) => e.event === event); }
  dialogs() { return this.stub("dialog"); }
  settings() { return readJson(path.join(this.data, "settings.json")); }
  command(name) { fs.writeFileSync(path.join(this.data, "command.json"), JSON.stringify({ id: (this.commands = (this.commands ?? 0) + 1), name })); }

  /** Starts the process only. */
  async spawn(...args) {
    this.logFrom = lines(path.join(this.data, "logs/desktop.log")).length;
    this.stubFrom = lines(path.join(this.data, "stub.jsonl")).length;
    fs.rmSync(path.join(this.data, "command.json"), { force: true });
    this.commands = 0;
    this.debug = await freePort();
    const { ELECTRON_RUN_AS_NODE: _, ...env } = process.env; // set in terminals of Electron programs; it would turn the app into plain Node
    this.child = spawn(ELECTRON, ["-r", path.join(import.meta.dirname, "stub.cjs"), `--remote-debugging-port=${this.debug}`, APP, ...args], {
      stdio: "ignore",
      env: { ...env, MAS_DESKTOP_DATA: this.data, MAS_DESKTOP_ENGINE: ENGINE, MAS_DESKTOP_EXISTING: "[]",
        MAS_DESKTOP_ENGINE_ARGS: JSON.stringify(["--fake-adapter", "--fake-delay", "0.3"]), ...this.env },
    });
    this.exited = new Promise((resolve) => this.child.once("exit", resolve));
    return this;
  }

  /** Starts the app and waits until its page is there. */
  async start() {
    await this.spawn();
    await until("the page", () => this.log().some((e) => e.event === "window-loaded"), 40_000);
    return this.connect();
  }

  async connect() {
    await this.browser?.close();
    this.browser = await chromium.connectOverCDP(`http://127.0.0.1:${this.debug}`);
    this.page = this.browser.contexts()[0].pages()[0];
    return this;
  }

  /** The exit code, or a failure if the app does not end. */
  async ended(ms = 25_000) {
    let timer;
    const late = new Promise((resolve) => { timer = setTimeout(() => resolve("still running"), ms); });
    const code = await Promise.race([this.exited, late]);
    clearTimeout(timer);
    if (code === "still running") throw new Error("the app did not end");
    return code;
  }

  /** One request the way the MAS pages send it. */
  async api(method, url, body, revision) {
    return this.page.evaluate(async ([method, url, body, revision]) => {
      const { csrf_token } = await (await fetch("/api/v1/session")).json();
      const headers = { "X-MAS-CSRF": csrf_token, "Idempotency-Key": crypto.randomUUID(), "Content-Type": "application/json" };
      if (revision) headers["If-Match"] = `"${revision}"`;
      const answer = await fetch("/api/v1" + url, { method, headers, body: body && JSON.stringify(body) });
      return { status: answer.status, body: await answer.json() };
    }, [method, url, body, revision]);
  }

  /** Ends whatever a failed test left behind; only processes of this test's own folder. */
  async clean() {
    await this.browser?.close().catch(() => undefined);
    if (this.child?.exitCode === null) this.child.kill();
    for (const [pid] of await processes(this.data)) { try { process.kill(pid); } catch { /* already gone */ } }
  }
}

/** Runs a test on its own folder and leaves no process of it behind, whatever happens. */
export const it = (name, body, timeout = 120_000) => test(name, { timeout }, async () => {
  const folder = fresh(name.replace(/[^a-z]+/gi, "-").slice(0, 30));
  const apps = [];
  const app = (env) => { const one = new App(folder, env); apps.push(one); return one; };
  try {
    await body({ folder, app });
    await until("no process left", async () => (await processes(folder)).length === 0, 5_000);
  } finally {
    for (const one of apps) await one.clean();
    for (const [pid] of await processes(folder)) { try { process.kill(pid); } catch { /* already gone */ } } // an engine the test started itself
  }
});

/** Registers a folder as a project with one of the suggested teams and returns its ids. */
export async function team(app, root, change = () => undefined, preset = "solo") {
  if (!fs.existsSync(path.join(root, "src"))) {
    fs.mkdirSync(path.join(root, "src"), { recursive: true });
    fs.writeFileSync(path.join(root, "src/main.c"), "int main(void) { return 0; }\n");
  }
  const { body: seen } = await app.api("POST", "/projects/inspect-folder", { root: slash(root) });
  const { config } = seen.presets.find((p) => p.id === preset);
  change(config.agents[0], config);
  const { body: created } = await app.api("POST", "/projects", config);
  const url = "/projects/" + config.project.id;
  const { body: preview } = await app.api("POST", url + "/preview", {}, created.revision);
  const applied = await app.api("POST", url + "/apply", { preview_id: preview.preview_id }, created.revision);
  if (applied.status !== 200) throw new Error(JSON.stringify(applied));
  return { url, agent: config.agents[0].id, log: config.logs[0].id, project: config.project.id };
}

/** Gives the agent a task and waits until its simulated run is going. */
export async function startRun(app, { url, agent, log }, text = "Look at src.") {
  const sent = await app.api("POST", `${url}/agents/${agent}/message`, { text, log_id: log });
  if (sent.status !== 202) throw new Error(JSON.stringify(sent));
  await until("a running agent", async () => (await app.api("GET", "/service")).body.runs.length === 1);
  return sent.body.delivery_id;
}

/** The app with a made-up C project, opened through the native folder dialog. */
export async function withProject(folder, app, env, before = async () => undefined) {
  const root = path.join(folder, "Lamp board é");
  const { files } = JSON.parse(await python(path.join(import.meta.dirname, "make_project.py"), root));
  const one = await app(env).start();
  const extra = await before(one, root);
  fs.writeFileSync(path.join(one.data, "folders.json"), JSON.stringify([root]));
  await one.page.getByRole("button", { name: "Open folder", exact: true }).click();
  await one.page.getByRole("treeitem", { name: "src" }).waitFor();
  return { one, ui: new Workspace(one.page), root, files, extra };
}

export class Workspace {
  constructor(page) { this.page = page; }
  get panel() { return this.page.locator(".file--on"); }
  get text() { return this.panel.locator(".cm-content").first(); }
  get status() { return this.panel.locator(".file__status"); }
  tab(name) { return this.page.getByRole("tab", { name, exact: true }); }
  row(name) { return this.page.getByRole("treeitem", { name, exact: true }); }
  button(name) { return this.panel.getByRole("button", { name, exact: true }); }
  rows() { return this.page.getByRole("treeitem").allTextContents(); }

  /** Finds and opens a file with Ctrl+P. */
  async open(name) {
    await this.page.keyboard.press("Control+p");
    await this.page.getByRole("combobox", { name: "File name" }).fill(name);
    await this.page.keyboard.press("Enter");
    await this.panel.locator(".file__path b", { hasText: path.posix.basename(name) }).waitFor();
    await this.status.waitFor();
  }

  /** Types a new first line. */
  async typeFirstLine(line) {
    await this.text.click();
    await this.page.keyboard.press("Control+Home");
    await this.page.keyboard.type(line);
    await this.page.keyboard.press("Enter");
  }

  async save(name) {
    await this.page.keyboard.press("Control+s");
    await this.tab(name).waitFor();
  }
}
