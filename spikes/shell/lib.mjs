// Shared helpers of the two shell spikes.
import { execFile, spawn } from "node:child_process";
import { promisify } from "node:util";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const run = promisify(execFile);
export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ELECTRON = path.join(HERE, "../../node_modules/electron/dist/electron.exe");
export const PYTHON = path.join(HERE, "engine/backend/.venv/Scripts/python.exe");
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const alive = (pid) => { try { process.kill(pid, 0); return true; } catch { return false; } };
export const procs = async (...args) => { const { stdout } = await run(PYTHON, [path.join(HERE, "procs.py"), ...args.map(String)]); return stdout ? JSON.parse(stdout) : null; };

export async function until(what, check, ms = 20_000) {
  const t = Date.now();
  for (;;) {
    const v = await check();
    if (v) return { value: v, ms: Date.now() - t };
    if (Date.now() - t > ms) throw new Error("timeout: " + what);
    await sleep(50);
  }
}
const freePort = () => new Promise((ok) => { const s = net.createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });

export function fresh(name) {
  const work = path.join(HERE, "work", name);
  fs.rmSync(work, { recursive: true, force: true });
  fs.mkdirSync(path.join(work, "project"), { recursive: true });
  return work;
}

/** Starts the spike app as an ordinary process and attaches to its page through the debugging port. */
export async function start(work, { env = {}, expectWindow = true } = {}) {
  const debug = await freePort();
  const logFile = path.join(work, "shell.jsonl");
  const from = fs.existsSync(logFile) ? fs.readFileSync(logFile, "utf8").length : 0;
  const events = () => (fs.existsSync(logFile) ? fs.readFileSync(logFile, "utf8").slice(from).split("\n").filter(Boolean).map((l) => JSON.parse(l)) : []);
  const child = spawn(ELECTRON, [`--remote-debugging-port=${debug}`, path.join(HERE, "main.cjs")], { env: { ...process.env, SPIKE_WORK: work, SPIKE_HIDDEN: "1", ...env }, stdio: "ignore" });
  const exited = new Promise((r) => child.once("exit", (code) => r(code)));
  const app = { child, exited, events, last: (e) => events().filter((x) => x.event === e).at(-1) };
  if (!expectWindow) return app;
  await until("window loaded", () => app.last("window-loaded"), 40_000);
  app.browser = await chromium.connectOverCDP(`http://127.0.0.1:${debug}`);
  app.page = app.browser.contexts()[0].pages()[0];
  app.engine = app.last("engine-ready");
  return app;
}

/** Calls the engine from inside the page, the way the MAS UI does. */
export const api = (page, method, url, body) => page.evaluate(async ([method, url, body]) => {
  const s = await (await fetch("/api/v1/session")).json();
  const r = await fetch("/api/v1" + url, { method, headers: { "X-MAS-CSRF": s.csrf_token, "Idempotency-Key": crypto.randomUUID(), "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  return { status: r.status, body: await r.json() };
}, [method, url, body]);

export const projectConfig = (id, root) => ({ schema_version: 1, project: { id, name: id, root, timezone: "UTC", archived: false }, folders: [{ id: "root", path: root }], logs: [], levels: [], agents: [],
  call_policy: { mode: "independent", allowed_edges: [], subagents: "disabled", max_parallel: 2, max_chain_depth: 8, max_calls_per_chain: 32, run_timeout_seconds: 3600, paid_model_fallback: false },
  guard_policy: { mode: "guarded", protected_paths: [], merge_by: "owner", pushes: "owner", review_before_merge: true, leases_enabled: false },
  rituals: [], retention: { output_days: 7, event_days: 7, capture_output: true, copy_provider_transcripts: false }, adapter_options: { claude: {}, codex: {}, opencode: {}, gemini: {} } });
