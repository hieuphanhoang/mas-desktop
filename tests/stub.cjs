// Loaded into the app's main process by the running-app tests (electron -r). It keeps the window off
// the screen and answers the native dialogs, which no test tool can click, from a file.
const { BrowserWindow, dialog, shell, Tray } = require("electron");
const fs = require("node:fs");
const path = require("node:path");

const DIR = process.env.MAS_DESKTOP_DATA;
const read = (name) => { try { return JSON.parse(fs.readFileSync(path.join(DIR, name), "utf8")); } catch { return null; } };
const note = (event, data = {}) => fs.appendFileSync(path.join(DIR, "stub.jsonl"), JSON.stringify({ event, ...data }) + "\n");

/** answers.json: [[text the question contains, label of the button], ...]. No match: leave it open. */
const answer = (options) => {
  const rule = (read("answers.json") ?? []).find(([text]) => `${options.message}\n${options.detail ?? ""}`.includes(text));
  return rule ? options.buttons.findIndex((label) => label === rule[1]) : -1;
};
const box = (args) => {
  const options = args.at(-1);
  note("dialog", { message: options.message, detail: options.detail, buttons: options.buttons, defaultId: options.defaultId, cancelId: options.cancelId });
  return options;
};
dialog.showMessageBox = (...args) => new Promise((resolve) => {
  const options = box(args);
  const poll = setInterval(() => {
    const response = answer(options);
    if (response < 0 && !options.signal?.aborted) return;
    clearInterval(poll);
    resolve({ response: response < 0 ? options.cancelId : response, checkboxChecked: false });
  }, 50);
});
dialog.showMessageBoxSync = (...args) => { const options = box(args); return Math.max(answer(options), 0) || (answer(options) < 0 ? options.cancelId : 0); };
dialog.showOpenDialog = async () => ({ canceled: false, filePaths: read("folders.json") ?? [] });
dialog.showErrorBox = (title, content) => note("error-box", { title, content });
shell.openExternal = async (url) => note("open-external", { url });
shell.openPath = async (target) => { note("open-path", { target }); return ""; };

const visible = new WeakMap();
const set = (value) => function () { visible.set(this, value); note(value ? "shown" : "hidden"); };
BrowserWindow.prototype.show = set(true);
BrowserWindow.prototype.maximize = set(true);
BrowserWindow.prototype.hide = set(false);
BrowserWindow.prototype.isVisible = function () { return visible.get(this) ?? false; };
BrowserWindow.prototype.focus = () => {};
/** The first loads of the page fail, as when Windows has no network buffers left. */
let failing = Number(process.env.STUB_FAILED_LOADS ?? 0);
const { loadURL } = BrowserWindow.prototype;
BrowserWindow.prototype.loadURL = function (...args) { return failing-- > 0 ? Promise.reject(new Error("ERR_NO_BUFFER_SPACE (-176)")) : loadURL.apply(this, args); };
Tray.prototype.displayBalloon = (options) => note("balloon", options);

/** What a person does with the mouse: written into command.json by the test. */
let done = 0;
setInterval(() => {
  const command = read("command.json");
  if (!command || command.id <= done) return;
  done = command.id;
  if (command.name === "close") BrowserWindow.getAllWindows()[0]?.close();
}, 50).unref();
note("started", { pid: process.pid });
