// Phase 0 spike: smallest Electron shell that starts the engine, owns it, and loads its page.
// Settings come from the environment so the test driver can point it at throwaway folders.
const { app, BrowserWindow, session, ipcMain } = require("electron");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

const HERE = __dirname;
const WORK = process.env.SPIKE_WORK;            // user data, state and logs of this test
const ENGINE = path.join(HERE, "engine");
const PYTHON = path.join(ENGINE, "backend/.venv/Scripts/python.exe");
const STOP_MS = 12_000;

app.setPath("userData", path.join(WORK, "user-data"));
const log = (event, data = {}) => fs.appendFileSync(path.join(WORK, "shell.jsonl"), JSON.stringify({ at: Date.now(), event, ...data }) + "\n");

if (!app.requestSingleInstanceLock()) { log("second-instance-refused"); app.exit(0); }

let engine = null;     // { child, pid, secret, origin }
let win = null;
let quitting = false;

const settingsFile = path.join(WORK, "user-data", "shell.json");
const readSettings = () => { try { return JSON.parse(fs.readFileSync(settingsFile, "utf8")); } catch { return {}; } };

/** One free port, chosen once; the page's origin (and so its saved settings) then never changes. */
async function port() {
  const saved = readSettings().port;
  if (saved) return saved;
  const free = await new Promise((resolve, reject) => {
    const s = net.createServer().once("error", reject).listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); });
  });
  fs.mkdirSync(path.dirname(settingsFile), { recursive: true });
  fs.writeFileSync(settingsFile, JSON.stringify({ port: free }));
  return free;
}

async function startEngine() {
  const secret = randomBytes(32).toString("hex");
  const p = await port();
  const err = fs.openSync(path.join(WORK, "engine.log"), "a");
  const child = spawn(PYTHON, ["-m", "mas_backend", "serve", "--shell", "--port", String(p), "--fake-adapter",
    "--state-dir", path.join(WORK, "state"), "--contract-dir", path.join(ENGINE, "docs/contract"), "--static-dir", path.join(ENGINE, "frontend/dist")],
    { cwd: WORK, stdio: ["pipe", "pipe", err], windowsHide: true });
  fs.closeSync(err);
  child.stdin.on("error", () => {});
  child.stdin.write(JSON.stringify({ secret }) + "\n");
  const own = { child, pid: null, secret, origin: `http://127.0.0.1:${p}` };
  engine = own;
  own.exited = new Promise((resolve) => child.once("exit", (code, signal) => { log("engine-exit", { code, signal, quitting }); if (engine === own) engine = null; resolve(); }));
  let buffer = "";
  const first = await new Promise((resolve) => {
    child.stdout.on("data", (d) => {
      buffer += d;
      for (let i; (i = buffer.indexOf("\n")) >= 0; buffer = buffer.slice(i + 1)) resolve(JSON.parse(buffer.slice(0, i)));
    });
    void own.exited.then(() => resolve({ event: "exited" }));
  });
  own.pid = first.pid ?? null;
  log("engine-" + first.event, { launcher: child.pid, pid: own.pid, port: first.port, code: first.code });
  return first.event === "ready";
}

async function stopEngine() {
  const own = engine;
  if (!own) return;
  own.child.stdin.end();                                  // the engine stops itself at end of input
  const done = await Promise.race([own.exited.then(() => true), new Promise((r) => setTimeout(() => r(false), STOP_MS))]);
  if (!done) { log("engine-kill"); own.child.kill(); }
}

function guard(contents) {
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
  contents.on("will-navigate", (e) => { if (!engine || new URL(e.url).origin !== engine.origin) e.preventDefault(); });
  contents.on("will-attach-webview", (e) => e.preventDefault());
}

async function open() {
  const s = session.defaultSession;
  s.setPermissionRequestHandler((_c, _p, done) => done(false));
  s.setPermissionCheckHandler(() => false);
  s.webRequest.onBeforeSendHeaders({ urls: ["http://127.0.0.1/*"] }, (d, done) => {
    const headers = { ...d.requestHeaders };
    for (const k of Object.keys(headers)) if (k.toLowerCase() === "x-mas-owner-secret") delete headers[k];
    const main = win && d.webContentsId === win.webContents.id && d.frame && d.frame === win.webContents.mainFrame;
    const target = new URL(d.url);
    if (engine && main && target.origin === engine.origin && target.pathname === "/api/v1/session") headers["X-MAS-Owner-Secret"] = engine.secret;
    done({ requestHeaders: headers });
  });
  win = new BrowserWindow({ width: 1200, height: 800, show: process.env.SPIKE_HIDDEN !== "1",
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, webviewTag: false, preload: path.join(HERE, "preload.cjs") } });
  await win.loadURL(engine.origin + "/");
  log("window-loaded", { url: win.webContents.getURL() });
}

app.on("web-contents-created", (_e, contents) => guard(contents));
app.on("window-all-closed", () => app.quit());
app.on("before-quit", (e) => {
  if (quitting) return;
  e.preventDefault();
  quitting = true;
  log("quit-asked");
  void stopEngine().then(() => { log("quit-done"); app.exit(0); });
});
ipcMain.handle("spike:restart-engine", async () => { await stopEngine(); return startEngine(); });
ipcMain.handle("spike:quit", () => app.quit());

app.whenReady().then(async () => {
  log("app-ready", { pid: process.pid, electron: process.versions.electron, node: process.versions.node });
  if (!(await startEngine())) return app.quit();
  await open();
});
