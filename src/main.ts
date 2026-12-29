// MAS Desktop: one window, a tray icon and one MAS engine. The order of a start is data choice,
// engine, page; the order of a quit is running work, unsaved text, engine, app.
import { app, dialog, ipcMain, Menu, shell, Tray, type BrowserWindow, type IpcMainInvokeEvent } from "electron";
import fs from "node:fs";
import path from "node:path";
import { choosePort, Engine, type Work } from "./engine";
import { chooseData } from "./firstStart";
import { OtherEngine } from "./otherEngine";
import { APP_ID, DATA, engineMode, existingData, findEngine, INSTALLED, LOGS } from "./paths";
import { SettingsFile, type Settings } from "./settings";
import { createWindow, currentPlace, lockContents, lockSession, openLink } from "./window";
import { busy, crashQuestion, finishingQuestion, needed, otherEngineQuestion, pageCrashQuestion, pageFailedQuestion, quitQuestion, quitScheduleQuestion, silentQuestion, startFailedQuestion, stillSilentQuestion, unsavedQuestion, waitingForOther, when, whyInTray, workers, workersAre, type Question } from "./words";

const ICONS = path.join(__dirname, "../assets");
/** The installer starts the app once more with this switch and waits: the running app then asks and quits as usual. */
const QUIT_FOR_UPDATE = "--quit-for-update";
const settings = new SettingsFile(path.join(DATA, "settings.json"));

let engine: Engine | null = null;
let win: BrowserWindow | null = null;
let tray: Tray | null = null;
let closing: ((closed: boolean) => void) | null = null; // set while the quit closes the window
let quitting = false; // the Owner decided; the engine may still finish its runs
let asking = false; // one quit question at a time
const toldInTray = new Set<"work" | "schedule">();

function log(event: string, data: Record<string, unknown> = {}) {
  try {
    fs.mkdirSync(LOGS, { recursive: true });
    fs.appendFileSync(path.join(LOGS, "desktop.log"), JSON.stringify({ at: new Date().toISOString(), event, ...data }) + "\n");
  } catch { /* a full disk must not stop the app */ }
}

/** What cannot be saved is asked or chosen again at the next start. */
function remember(change: Settings) {
  try {
    settings.update(change);
  } catch (error) {
    log("settings-not-saved", { message: String(error) });
  }
}

// ---- dialogs ------------------------------------------------------------

const options = (q: Question) => ({
  type: "question" as const, title: "MAS Desktop", message: q.message, detail: q.detail, noLink: true,
  buttons: q.buttons.map((b) => b.label), cancelId: q.buttons.length - 1,
  defaultId: q.preferred ? q.buttons.findIndex((b) => b.id === q.preferred) : 0,
});

async function ask<Id extends string>(q: Question<Id>, signal?: AbortSignal): Promise<Id> {
  const box = { ...options(q), signal };
  const { response } = win?.isVisible() ? await dialog.showMessageBox(win, box) : await dialog.showMessageBox(box);
  log("answer", { question: q.message, answer: q.buttons[response].id });
  return q.buttons[response].id;
}

// ---- engine -------------------------------------------------------------

/** What the engine is doing, or null when it cannot say. */
const work = async (): Promise<Work | null> => engine?.work().catch(() => null) ?? null;

/** Waits until the engine of the mas command is gone, then lets this app start its own. */
async function waitForOther(other: OtherEngine, stateDir: string) {
  await other.finish();
  const done = new AbortController();
  void ask(waitingForOther(await other.work().catch(() => null)), done.signal).catch(() => undefined);
  while (await OtherEngine.find(stateDir)) await new Promise((resolve) => setTimeout(resolve, 500));
  done.abort();
  await new Promise((resolve) => setTimeout(resolve, 1_000)); // it still closes its database
}

/** True: try to start again. */
async function settleLock(stateDir: string): Promise<boolean> {
  const other = await OtherEngine.find(stateDir);
  const answer = await ask(otherEngineQuestion(stateDir, await other?.work().catch(() => null) ?? null, other !== null));
  if (answer === "finish") await waitForOther(other!, stateDir).catch((error: unknown) => log("other-engine", { message: String(error) }));
  if (answer === "browser") {
    const address = await other!.startAddress();
    if (address) await shell.openExternal(address);
  }
  return answer === "finish" || answer === "again";
}

async function dataFolder(engineDir: string, again: boolean): Promise<string | null> {
  const chosen = again ? undefined : settings.read().stateDir;
  if (chosen) return chosen;
  const stateDir = await chooseData(engineDir, DATA, existingData(), ask);
  if (stateDir) remember({ stateDir });
  return stateDir;
}

/** Starts the engine, settling whatever is in the way with the Owner. False: quit. */
async function startEngine(engineDir: string): Promise<boolean> {
  let chooseAgain = false;
  for (let busy = 0; ;) {
    const stateDir = await dataFolder(engineDir, chooseAgain);
    if (!stateDir) return false;
    chooseAgain = false;
    const saved = settings.read().port;
    const port = saved && busy < 2 ? saved : await choosePort();
    const next = new Engine(engineDir, port, stateDir, engineMode(), path.join(LOGS, "engine.log"));
    const start = await next.start();
    log("engine", { port, stateDir, ...start });
    if (start.ok) {
      if (port !== saved) remember({ port });
      if (saved && port !== saved) {
        tray?.displayBalloon({ title: "MAS Desktop", content: "Another program took its local address, so it uses a new one. Open tabs and view settings start fresh." });
      }
      engine = next;
      void next.exited.then((code) => engineEnded(next, engineDir, code));
      return true;
    }
    if (start.code === "port_unavailable") {
      // The engine of a crashed app may need a moment to let go of it.
      if (busy++ === 0) await new Promise((resolve) => setTimeout(resolve, 1_500));
    } else if (start.code === "state_locked") {
      if (!(await settleLock(stateDir))) return false;
    } else {
      const answer = await ask(startFailedQuestion(start.message));
      if (answer === "logs") void shell.openPath(LOGS);
      if (answer === "quit") return false;
      chooseAgain = answer === "data";
    }
  }
}

async function engineEnded(ended: Engine, engineDir: string, code: number | null) {
  if (engine !== ended) return;
  engine = null;
  log("engine-ended", { code, quitting });
  if (quitting) return leave();
  for (;;) {
    const answer = await ask(crashQuestion);
    if (answer === "logs") { void shell.openPath(LOGS); continue; }
    if (answer === "restart" && await startEngine(engineDir)) {
      // The page stays as it is, unsaved text included, and connects to the new engine by itself.
      if (engine!.origin !== ended.origin) await loadPage();
      return;
    }
    quitting = true;
    if (await closeWindow()) return leave();
    quitting = false;
  }
}

// ---- window -------------------------------------------------------------

function show() {
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

/** Opens at once and stays empty until the engine is ready, so a slow start is visible. */
function openWindow() {
  const place = settings.read().window;
  win = createWindow(place, path.join(ICONS, "icon.ico"));
  const contents = win.webContents;
  win.on("close", (event) => {
    if (win) remember({ window: currentPlace(win) });
    if (closing) return;
    event.preventDefault();
    void closeAsked();
  });
  win.on("closed", () => { win = null; closing?.(true); });
  contents.on("will-prevent-unload", (event) => {
    // The page holds unsaved text. The answer must come before this handler returns.
    show();
    const answer = unsavedQuestion.buttons[dialog.showMessageBoxSync(win!, options(unsavedQuestion))].id;
    log("answer", { question: unsavedQuestion.message, answer });
    if (answer === "discard") event.preventDefault(); // "prevent" here means: unload anyway
    else closing?.(false);
  });
  contents.on("render-process-gone", (_event, details) => {
    log("page-gone", { reason: details.reason });
    if (quitting || details.reason === "clean-exit") return;
    void ask(pageCrashQuestion).then((answer) => (answer === "reload" ? contents.reload() : quit()));
  });
  if (place?.maximized) win.maximize();
  show();
}

/** Windows can be out of network buffers for a moment, so a load that fails is tried again. In the end the Owner is
 *  asked: an empty window would not say what is wrong. */
async function loadPage() {
  const from = engine!;
  for (const pauses = [500, 1_500, 3_000]; win && !quitting && engine === from;) {
    const failed = await win.loadURL(from.origin + "/workspace").then(() => null, (error: unknown) => String(error));
    if (!failed) return log("window-loaded");
    log("window-failed", { message: failed });
    if (quitting || failed.includes("ERR_ABORTED")) return; // the window is closing, or another load took its place
    const pause = pauses.shift();
    if (pause) await new Promise((resolve) => setTimeout(resolve, pause));
    else if (await ask(pageFailedQuestion(failed)) === "quit") return quit();
  }
}

/** The X button: while agents run or a schedule is enabled, the app goes on in the tray; otherwise it ends. */
async function closeAsked() {
  const now = await work();
  if (!now || !needed(now)) return quit(false, now);
  win?.hide();
  log("hidden", { runs: busy(now), next_run: now.next_run?.planned_at });
  const why = busy(now) ? "work" : "schedule";
  if (toldInTray.has(why)) return;
  toldInTray.add(why);
  tray?.displayBalloon({ title: "MAS Desktop keeps running", content: whyInTray(now) });
}

/** False when the Owner goes back to unsaved text. */
function closeWindow(): Promise<boolean> {
  if (!win) return Promise.resolve(true);
  return new Promise((resolve) => {
    closing = (closed) => { closing = null; resolve(closed); };
    win!.close();
  });
}

// ---- quit ---------------------------------------------------------------

async function quit(now = false, known?: Work | null) {
  if (asking) return;
  asking = true;
  try {
    const doing = known === undefined ? await work() : known;
    if (quitting) { // already waiting for the last runs
      const answer = now ? "stop" : !engine || (doing && !busy(doing)) ? "wait" : await ask(doing ? finishingQuestion(doing) : stillSilentQuestion);
      if (answer === "stop") await engine?.stop(doing ? undefined : 3_000);
      return;
    }
    const answer = engine && !doing ? await ask(silentQuestion)
      : doing && needed(doing) ? await (busy(doing) ? ask(quitQuestion(doing)) : ask(quitScheduleQuestion(doing))) : "finish";
    if (answer === "stay") return;
    quitting = true;
    if (!(await closeWindow())) { quitting = false; return; }
    log("quit", { answer });
    if (!engine) return leave(); // otherwise the end of the engine ends the app
    if (answer === "finish") void finishWork(engine);
    else await engine.stop(doing ? undefined : 3_000);
  } finally {
    asking = false;
  }
}

/** Lets the engine end after its work. A late answer never cancels that work; only the Owner does. */
async function finishWork(current: Engine) {
  for (let tries = 1; engine === current; tries++) {
    try {
      const last = await current.finish();
      if (busy(last)) tray?.setToolTip(`MAS Desktop quits when ${workers(last)} finished`);
      return;
    } catch (error) {
      log("engine-silent", { tries, message: String(error) });
    }
    tray?.setToolTip("MAS Desktop waits for an answer of the MAS engine, then quits");
    if (tries % 3 === 0) await quit(); // asks whether to go on waiting
    await new Promise((resolve) => setTimeout(resolve, 1_000));
  }
}

function leave() {
  log("bye");
  tray?.destroy();
  app.exit(0);
}

// ---- tray, menu and bridge ----------------------------------------------

function openTray() {
  tray = new Tray(path.join(ICONS, "icon.ico"));
  tray.setToolTip("MAS Desktop");
  tray.on("click", () => (win ? show() : void quit()));
  tray.on("right-click", async () => {
    const now = await work();
    const running = now && busy(now) ? `${workersAre(now)} working` : "No agent is working";
    tray?.popUpContextMenu(Menu.buildFromTemplate([
      { label: running, enabled: false },
      ...(now?.next_run && !quitting ? [{ label: `Next scheduled request: ${when(now.next_run.planned_at)}`, enabled: false }] : []),
      { type: "separator" },
      ...(win ? [{ label: "Open MAS Desktop", click: show }] : []),
      { label: quitting ? "Stop now and quit" : "Quit", click: () => void quit(quitting) },
    ]));
  });
}

const menu = Menu.buildFromTemplate([
  { label: "&App", submenu: [{ label: "Open the log folder", click: () => void shell.openPath(LOGS) }, { type: "separator" }, { label: "Quit", accelerator: "Ctrl+Q", click: () => void quit() }] },
  { label: "&View", submenu: [{ role: "zoomIn" }, { role: "zoomOut" }, { role: "resetZoom" }, { type: "separator" }, { role: "togglefullscreen" }, { role: "reload" }, { role: "toggleDevTools" }] },
]);

/** Only the page of the engine in our own window, never a frame inside it, may use the bridge. */
function handle(channel: string, action: (argument: unknown) => unknown) {
  ipcMain.handle(channel, (event: IpcMainInvokeEvent, argument: unknown) => {
    const frame = event.senderFrame;
    if (!win || !engine || !frame || frame !== win.webContents.mainFrame || new URL(frame.url).origin !== engine.origin) throw new Error("Not allowed.");
    return action(argument);
  });
}

function openBridge() {
  handle("mas:pick-folders", async () => (await dialog.showOpenDialog(win!, { title: "Open folders", properties: ["openDirectory", "multiSelections"] })).filePaths);
  handle("mas:open-link", openLink);
  handle("mas:engine-status", async () => ({ state: (await work())?.state ?? "stopped" }));
  handle("mas:quit", () => void quit());
}

// ---- start --------------------------------------------------------------

async function start() {
  app.setAppUserModelId(APP_ID);
  Menu.setApplicationMenu(menu);
  lockSession(() => engine, () => win?.webContents ?? null);
  openTray();
  openBridge();
  const engineDir = findEngine();
  if (!engineDir) {
    await ask({ message: "The MAS engine was not found.", detail: INSTALLED ? "Files of MAS Desktop are missing. Run its installer again: your data stays."
      : "Follow the set-up steps in README.md, then start MAS Desktop again.", buttons: [{ id: "quit", label: "Quit" }] });
    return leave();
  }
  openWindow();
  if (!(await startEngine(engineDir))) return leave();
  await loadPage();
}

app.setPath("userData", path.join(DATA, "window"));
if (app.requestSingleInstanceLock() && !process.argv.includes(QUIT_FOR_UPDATE)) {
  app.on("web-contents-created", (_event, contents) => lockContents(contents, () => engine));
  app.on("second-instance", (_event, argv) => {
    show();
    if (quitting || argv.includes(QUIT_FOR_UPDATE)) void quit();
  });
  app.on("window-all-closed", () => undefined); // the tray icon keeps the app alive
  app.on("before-quit", (event) => { event.preventDefault(); void quit(); });
  void app.whenReady().then(start).catch((error: unknown) => {
    log("failed", { message: String(error) });
    dialog.showErrorBox("MAS Desktop could not start", String(error));
    app.exit(1);
  });
} else {
  app.exit(0);
}
