// Installs, uses, upgrades and removes a test build of the installer. Not part of `npm test`: it needs
// two installers named "MAS Desktop Test" (packaging/build.py --name "MAS Desktop Test" --version ...):
//
//   node tests/installed.mjs <older setup.exe> <newer setup.exe>
//
// The test product has its own folders, registry keys and Start menu entry, so a real MAS Desktop is not
// touched. The app runs with an emptied environment: no Python, Node, uv or agent CLI can be found.
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";
import { App, APP, freePort, processes, python, readJson, slash, startRun, team, until, Workspace } from "./app.mjs";

const NAME = "MAS Desktop Test";
const [older, newer] = process.argv.slice(2).map((file) => path.resolve(file));
const version = (setup) => readJson(setup.replace(/\.exe$/, ".json")).version;
for (const setup of [older, newer]) assert.match(path.basename(setup ?? ""), /^mas-desktop-test-setup-/, "only a test build may be used here");

const WORK = path.join(APP, "work/installed-test");
const HOME = path.join(WORK, "Người dùng é"); // stands for %LOCALAPPDATA%
const DATA = path.join(HOME, NAME);
const TARGET = path.join(WORK, "Cài đặt é", "MAS app");
const EXE = path.join(TARGET, NAME + ".exe");
const ENGINE = path.join(TARGET, "resources/engine");
const MENU = path.join(process.env.APPDATA, "Microsoft/Windows/Start Menu/Programs", NAME + ".lnk");
const UPDATER = path.join(process.env.LOCALAPPDATA, "mas-desktop-test-updater");
const ROAMING = [NAME, "mas-desktop-test"].map((name) => path.join(process.env.APPDATA, name));

/** What a program from the Start menu gets, without anything that this PC has installed. */
const BARE = Object.fromEntries(["SystemRoot", "SystemDrive", "windir", "ComSpec", "PATHEXT", "USERPROFILE", "USERNAME", "APPDATA", "ProgramData", "ProgramFiles"]
  .map((name) => [name, process.env[name]]));
Object.assign(BARE, { PATH: `${process.env.SystemRoot}\\System32;${process.env.SystemRoot}`, LOCALAPPDATA: HOME, TEMP: path.join(WORK, "temp"), TMP: path.join(WORK, "temp"), MAS_PATH_ONLY: "1" });

const run = promisify(execFile);
const step = (text) => console.log(`${((Date.now() - started) / 1000).toFixed(0).padStart(4)} s  ${text}`);
const started = Date.now();
const registry = async (key) => { try { return (await run("reg", ["query", key, "/s", "/f", NAME, "/d"])).stdout.match(/^HKEY.*$/gm) ?? []; } catch { return []; } };
const keys = async () => [...await registry("HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall"),
  ...(await run("reg", ["query", "HKCU\\Software"])).stdout.match(/^HKEY.*\\[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/gm) ?? []];
/** The exit code. NSIS wants /D last and without quotes. */
const setup = (file, folder = TARGET) => new Promise((resolve) => {
  spawn(file, ["/S", "/D=" + folder], { env: BARE, windowsVerbatimArguments: true, stdio: "ignore" }).once("exit", resolve);
});
const dialog = async (title, button) => JSON.parse(await python(path.join(import.meta.dirname, "dialog.py"), title, String(button)));
const shown = async () => (await run(path.join(process.env.SystemRoot, "System32/WindowsPowerShell/v1.0/powershell.exe"),
  ["-NoProfile", "-Command", `(Get-Item -LiteralPath $env:FILE).VersionInfo.ProductVersion`], { env: { ...process.env, FILE: EXE } })).stdout.trim();

/** The installed app, started as it is: no test code inside. */
class Installed extends App {
  constructor() { super(WORK); this.data = DATA; }
  async spawn(delay = "0.3") {
    this.logFrom = 0;
    this.logFrom = this.log().length;
    this.stubFrom = 0;
    this.debug = await freePort();
    this.child = spawn(EXE, [`--remote-debugging-port=${this.debug}`], { stdio: "ignore", env: { ...BARE,
      MAS_DESKTOP_ENGINE: "C:/not/used", MAS_DESKTOP_ENGINE_ARGS: JSON.stringify(["--fake-adapter", "--fake-delay", delay]) } });
    this.exited = new Promise((resolve) => this.child.once("exit", resolve));
    return this;
  }
  async start(delay) {
    await this.spawn(delay);
    await until("the page", () => this.log().some((e) => e.event === "window-loaded"), 60_000);
    return this.connect();
  }
}

assert.deepEqual([fs.existsSync(MENU), await registry("HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall")], [false, []], "a test build is already installed");
assert.ok(ROAMING.every((folder) => !fs.existsSync(folder)));
const before = await keys();
fs.rmSync(WORK, { recursive: true, force: true, maxRetries: 10 });
for (const folder of [BARE.TEMP, HOME, path.join(WORK, "occupied")]) fs.mkdirSync(folder, { recursive: true });
let app = new Installed();
try {
  // ---- install
  fs.writeFileSync(path.join(WORK, "occupied/thesis.txt"), "mine");
  assert.equal(await setup(older, path.join(WORK, "occupied")), 4);
  assert.deepEqual(fs.readdirSync(path.join(WORK, "occupied")), ["thesis.txt"]);
  step("refused to install into a folder with other files");

  // The app's data folder is not there yet on a new PC, so being empty does not make it a good place.
  const reserved = path.join(process.env.LOCALAPPDATA, NAME), clean = process.env.USERNAME === "WDAGUtilityAccount";
  assert.equal(fs.existsSync(reserved), false);
  const places = [reserved, reserved.toUpperCase(), path.join(reserved, "state"), path.join(reserved, "state/deeper"), ...(clean ? [path.join(process.env.LOCALAPPDATA, "mas"), path.join(process.env.LOCALAPPDATA, "mas/state")] : [])];
  const files = (folder) => fs.readdirSync(folder, { recursive: true, withFileTypes: true }).filter((entry) => !entry.isDirectory());
  try {
    // The second time each folder exists: electron-builder makes the chosen folder before anything can refuse it.
    for (const place of [...places, ...places]) assert.equal(await setup(older, path.normalize(place)), 4, place);
    assert.deepEqual(files(reserved), []);
  } finally {
    if (!files(reserved).length) fs.rmSync(reserved, { recursive: true });
  }
  step("refused to install where MAS keeps its data");

  assert.equal(await setup(older), 0);
  assert.ok(fs.existsSync(EXE) && fs.existsSync(MENU));
  assert.deepEqual(fs.readdirSync(path.join(ENGINE, "bin")), ["mas.exe"]);
  assert.equal(fs.existsSync(UPDATER), false);
  assert.equal((await keys()).length, before.length + 2);
  assert.match(await shown(), new RegExp("^" + version(older).replaceAll(".", "\\.")));
  assert.deepEqual(await processes(TARGET), []);
  step(`installed ${version(older)} silently into ${TARGET}`);

  // ---- use
  for (const name of ["python", "python3", "py", "node", "npm", "uv", "git", "claude", "codex"]) {
    await assert.rejects(run(path.join(process.env.SystemRoot, "System32/where.exe"), [name], { env: BARE }), name);
  }
  await app.start();
  assert.deepEqual(app.settings().stateDir.toLowerCase(), path.join(DATA, "state").toLowerCase());
  const engines = (await processes(path.join(DATA, "state"))).filter(([, , name]) => name === "python.exe");
  assert.equal(engines.length, 1);
  const exe = (await python("-c", "import psutil, sys; print(psutil.Process(int(sys.argv[1])).exe())", String(engines[0][0]))).trim();
  assert.equal(path.resolve(exe).toLowerCase(), path.join(ENGINE, "python/python.exe").toLowerCase());
  step("the app started with the engine in its own folder");

  const root = path.join(WORK, "Lamp board é");
  await python(path.join(import.meta.dirname, "make_project.py"), root);
  // The native folder dialog is the one thing this test cannot use: the folder is opened as a project's.
  assert.equal((await app.api("POST", "/projects/open-folder", { root: slash(root) })).status, 200);
  await app.page.reload();
  const ui = new Workspace(app.page);
  await app.page.getByRole("button", { name: "From a project" }).click();
  await app.page.locator(".ws__choices button").click();
  await ui.row("src").waitFor();
  await ui.open("main.c");
  await ui.typeFirstLine("/* edited in the installed app ✓ */");
  await ui.save("main.c");
  await until("the saved file", () => fs.readFileSync(path.join(root, "src/main.c"), "utf8").startsWith("/* edited in the installed app ✓ */\r\n/* main.c"));
  step("a folder was opened, a file was edited and saved");

  const project = path.join(WORK, "Dự án é");
  const ids = await team(app, project);
  const call = await startRun(app, ids);
  await until("the end of the run", async () => (await app.api("GET", `${ids.url}/calls/${call}`)).body.process_outcome === "succeeded");
  step("a simulated agent ran");

  const mas = (args) => run(path.join(ENGINE, "bin/mas.exe"), args, { cwd: project, env: BARE });
  fs.writeFileSync(path.join(project, "reply.md"), "Xong ✓\n");
  await mas(["handoff", "new", "Port the driver", "--frm", "Owner", "--to", "Fable", "--body", "Please."]);
  const thread = fs.readdirSync(path.join(project, ".handoff/threads")).filter((name) => name.endsWith(".md")).sort().at(-1);
  await mas(["handoff", "reply", thread.match(/^AGENT-\d+/)[0], "--frm", "Fable", "--body-file", "reply.md", "--status", "answered"]);
  assert.match(fs.readFileSync(path.join(project, ".handoff/threads", thread), "utf8"), /Xong ✓/);
  await assert.rejects(mas(["call", "fable", "--thread", "AGENT-001"]), /MAS_API_URL/);
  step("mas handoff wrote a reply without Python or uv on the PC");

  const { MAS_PATH_ONLY: _, ...menu } = { ...BARE, LOCALAPPDATA: process.env.LOCALAPPDATA }; // only the registry and the vendors' folders are left
  const found = JSON.parse((await run(path.join(ENGINE, "python/python.exe"), ["-I", "-X", "utf8", "-c",
    "import json; from mas_backend.programs import find; from mas_backend.adapters import clean_environment as e; print(json.dumps([{n: bool(find(n)) for n in ('claude','codex','agy','opencode','git')}, e()['PATH'].split(';')[0]]))"], { env: menu })).stdout);
  assert.equal(path.resolve(found[1]).toLowerCase(), path.join(ENGINE, "bin").toLowerCase());
  step(`started as from the Start menu, the engine finds: ${JSON.stringify(found[0])}`);

  // ---- upgrade while an agent works
  await app.page.evaluate(() => window.masDesktop.quit());
  assert.equal(await app.ended(), 0);
  app = await new Installed().start("8");
  const long = await startRun(app, ids);
  const refused = setup(newer);
  await dialog("MAS Desktop", 2); // Do not quit
  assert.equal(await refused, 3);
  assert.match(await shown(), new RegExp("^" + version(older).replaceAll(".", "\\.")));
  assert.equal(app.child.exitCode, null);
  assert.equal(app.log().filter((e) => e.event === "answer").at(-1).answer, "stay");
  await until("the end of the run", async () => (await app.api("GET", `${ids.url}/calls/${long}`)).body.process_outcome === "succeeded", 60_000);
  step("a silent upgrade while an agent worked changed nothing, and the agent finished");

  // A request that waits over the upgrade. The queue is paused, so that it cannot start before.
  const lane = `${ids.url}/agents/${ids.agent}`;
  assert.equal((await app.api("POST", lane + "/stop")).status, 200);
  const waiting = (await app.api("POST", lane + "/message", { text: "Look at src after the upgrade.", log_id: ids.log })).body.delivery_id;

  // Since 0.2.0 there are schedules. What the older version approved is not always all that the newer one checks.
  const hour = String((new Date().getUTCHours() + 22) % 24).padStart(2, "0"); // far away in every time zone of a project
  const kept = { text: "Look at src.", repeats: "daily", weekday: null, local_time: `${hour}:00` };
  const enable = async () => {
    const { body: s } = await app.api("POST", ids.url + "/schedules", kept);
    assert.equal((await app.api("POST", `${ids.url}/schedules/${s.schedule_id}/enable`, { setup_id: s.setup_id })).body.state, "enabled");
    return s;
  };
  const old = (await app.api("GET", ids.url + "/schedules")).status === 200 ? await enable() : null;

  // ---- upgrade
  const upgrade = setup(newer);
  if (old) await dialog("MAS Desktop", 0); // Quit, although a schedule is enabled
  assert.equal(await upgrade, 0);
  assert.equal(await app.ended(), 0);
  assert.ok(app.log().some((e) => e.event === "bye"), "the app quit by itself");
  assert.match(await shown(), new RegExp("^" + version(newer).replaceAll(".", "\\.")));
  assert.equal((await keys()).length, before.length + 2);
  app = await new Installed().start();
  assert.equal((await app.api("GET", `${ids.url}/calls/${call}`)).body.process_outcome, "succeeded");
  assert.equal((await app.api("GET", "/projects")).body.items.length, 2);
  const copies = fs.readdirSync(path.join(DATA, "state/registry-backups"));
  assert.equal(copies.length, 1);
  assert.ok(copies[0].startsWith(`registry-${version(older)}-`));
  step(`upgraded the open app to ${version(newer)}: it quit first, the data is there, and so is ${copies[0]}`);

  // ---- what the older version left, with the new one
  const got = async (url) => (await app.api("GET", url)).body;
  assert.equal((await got(`${ids.url}/calls/${waiting}`)).state, "queued");
  assert.equal((await app.api("POST", lane + "/resume-queue")).status, 200);
  await until("the end of the run", async () => (await got(`${ids.url}/calls/${waiting}`)).process_outcome === "succeeded");
  const used = (await got("/usage?period=week")).items;
  assert.deepEqual([used.reduce((sum, i) => sum + i.runs, 0), used.some((i) => i.model === null)], [3, !old]); // before 0.2.0 no model was noted
  await app.page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Inbox" }).click();
  await app.page.getByRole("list", { name: "Needs attention" }).getByText(/did not reply/).first().waitFor();
  step("a request that waited over the upgrade ran, and the older runs are in Usage and in the Inbox");

  if (old) {
    const [s] = (await got(ids.url + "/schedules")).items, one = `${ids.url}/schedules/${s.schedule_id}`;
    if (version(older) === "0.2.0") assert.deepEqual([s.state, s.changed], ["changed", ["role_files"]]);
    assert.equal((await app.api("POST", one + "/enable", { setup_id: s.setup_id })).body.state, "enabled");
    assert.equal((await app.api("DELETE", one)).status, 200);
    step("a schedule of the older version is kept, and waits for the Owner when more is checked now");
  }
  assert.equal((await app.api("POST", ids.url + "/notes", { kind: "note", text: "Kept ✓" })).status, 201);
  const plan = await enable();

  // ---- an older version on newer data. The open app asks first, because it would miss a scheduled request
  const back = setup(older);
  await dialog("MAS Desktop", 0); // Quit
  assert.equal(await back, 0);
  assert.equal(await app.ended(), 0);
  assert.equal(app.log().filter((e) => e.event === "answer").at(-1).answer, "finish");
  app = await new Installed().spawn();
  await dialog("MAS Desktop", 3); // Quit
  assert.equal(await app.ended(), 0);
  assert.match(app.log().find((e) => e.event === "engine").message, new RegExp(`last used by MAS ${version(newer)}, and this is MAS ${version(older)}`));
  assert.equal(await setup(newer), 0);
  app = await new Installed().start();
  assert.equal((await app.api("GET", "/projects")).body.items.length, 2);
  assert.deepEqual([(await got(ids.url + "/notes")).items.map((n) => n.text), (await got(ids.url + "/schedules")).items.map((s) => s.state)], [["Kept ✓"], ["enabled"]]);
  assert.equal((await app.api("POST", `${ids.url}/schedules/${plan.schedule_id}/pause`)).body.state, "paused");
  step("the older version refused the newer data, and the newer one still works");

  // ---- uninstall, the way Windows Settings starts it
  const gone = spawn(path.join(TARGET, `Uninstall ${NAME}.exe`), ["/currentuser"], { env: BARE, stdio: "ignore" });
  const sure = await dialog(NAME, 0);
  const told = await dialog(NAME, 0);
  assert.match(told.text, /projects and your MAS data stay on this computer/);
  assert.ok(gone.pid && sure.text);
  assert.equal(await app.ended(), 0);
  await until("the end of the uninstaller", async () => !fs.existsSync(TARGET) && !fs.existsSync(MENU) && (await keys()).length === before.length, 60_000);
  assert.deepEqual(await keys(), before);
  assert.ok([UPDATER, ...ROAMING].every((folder) => !fs.existsSync(folder)));
  assert.ok(fs.existsSync(path.join(DATA, "state/registry.sqlite3")));
  assert.ok(fs.readFileSync(path.join(root, "src/main.c"), "utf8").includes("edited in the installed app"));
  step(`uninstalled: no files, Start menu entry or registry keys are left; the data is\n        "${told.text.replaceAll(/\s+/g, " ")}"`);
  console.log(`\nPASS on Windows ${os.release()} ${process.env.USERNAME === "WDAGUtilityAccount" ? "in Windows Sandbox, a clean Windows" : "with an emptied environment. This is not a clean Windows"}.`);
} catch (error) {
  console.error(error);
  process.exitCode = 1;
} finally {
  await app.clean();
  const uninstaller = path.join(TARGET, `Uninstall ${NAME}.exe`);
  if (fs.existsSync(uninstaller)) {
    spawn(uninstaller, ["/S"], { env: BARE, stdio: "ignore" });
    await until("the clean-up", () => !fs.existsSync(EXE), 60_000).catch(console.error);
  }
  if (!process.exitCode) fs.rmSync(WORK, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 });
}
