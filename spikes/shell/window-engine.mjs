// Phase 0 test "Window + engine". Usage: node window-engine.mjs [case ...]
import fs from "node:fs";
import path from "node:path";
import { alive, api, fresh, procs, projectConfig, sleep, start, until } from "./lib.mjs";

const terminals = [];
/** Opens what a real session has open: an Owner terminal, an agent process and a live event stream. */
async function busy(app, work) {
  const root = path.join(work, "project").replaceAll("\\", "/");
  const made = await api(app.page, "POST", "/projects", projectConfig("demo", root));
  if (made.status !== 201) throw new Error("register: " + JSON.stringify(made));
  const terminal = (await api(app.page, "POST", "/spike/terminal")).body.pid;
  const run = (await api(app.page, "POST", "/spike/run")).body.pid;
  terminals.push(terminal);
  await app.page.evaluate(() => new Promise((ok, no) => { const es = (window.__es = new EventSource("/api/v1/projects/demo/events?after=0")); es.onopen = ok; es.onerror = no; }));
  return { terminal, run };
}
/** Nothing of this test may still run, except the terminal the Owner opened. */
async function clean(work, pids, terminal, ms = 20_000) {
  const gone = await until("engine processes to end", () => pids.every((p) => !alive(p)), ms);
  // Electron's own helper processes end a moment after a killed main process, so allow them 10 s.
  let left; const t = Date.now();
  do left = await procs("find", work.replaceAll("\\", "/")); while (left.length && Date.now() - t < 10_000);
  return { gone_after_ms: gone.ms, left, terminal_survives: alive(terminal) };
}
const enginePids = (app) => [app.engine.launcher, app.engine.pid];

const cases = {
  async "start and quit"(work) {
    const app = await start(work);
    const { terminal, run } = await busy(app, work);
    const pids = [...enginePids(app), run];
    const t = Date.now();
    void app.page.evaluate(() => window.masShell.quit()).catch(() => {});
    const code = await app.exited;
    const quit_ms = Date.now() - t;
    const r = await clean(work, [...pids, app.child.pid], terminal);
    const ended = app.last("engine-exit");
    return { ok: code === 0 && ended.code === 0 && !app.last("engine-kill") && !r.left.length && r.terminal_survives && !fs.existsSync(path.join(work, "state/instance.json")),
      quit_ms, shell_code: code, engine_code: ended.code, ...r };
  },
  async "shell crashes"(work) {
    const app = await start(work);
    const { terminal, run } = await busy(app, work);
    process.kill(app.child.pid);                       // TerminateProcess: no quit handler runs
    const r = await clean(work, [...enginePids(app), run], terminal);
    const again = await start(work);                   // same data folder: the lock must be free
    const projects = await api(again.page, "GET", "/projects");
    void again.page.evaluate(() => window.masShell.quit()).catch(() => {});
    await again.exited;
    return { ok: !r.left.length && r.terminal_survives && projects.body.items.length === 1, restart: "ready", projects_after_restart: projects.body.items.length, ...r };
  },
  async "engine crashes"(work) {
    const app = await start(work);
    const { terminal, run } = await busy(app, work);
    process.kill(app.engine.pid);
    const noticed = await until("shell notices", () => app.last("engine-exit"));
    const runGone = await until("agent process to end", () => !alive(run));
    const restarted = await app.page.evaluate(() => window.masShell.restartEngine());
    const second = app.last("engine-ready");
    const after = await api(app.page, "GET", "/projects");
    const survives = alive(terminal);
    void app.page.evaluate(() => window.masShell.quit()).catch(() => {});
    await app.exited;
    const r = await clean(work, [...enginePids(app), second.launcher, second.pid], terminal);
    return { ok: restarted && after.status === 200 && second.port === app.engine.port && survives && r.terminal_survives && !r.left.length,
      noticed_ms: noticed.ms, agent_process_gone_ms: runGone.ms, same_port: second.port === app.engine.port, ...r };
  },
  async "engine launcher killed"(work) {
    const app = await start(work);
    const { terminal, run } = await busy(app, work);
    process.kill(app.engine.launcher);
    const gone = await until("python to end with its launcher", () => !alive(app.engine.pid) && !alive(run));
    void app.page.evaluate(() => window.masShell.quit()).catch(() => {});
    await app.exited;
    const r = await clean(work, enginePids(app), terminal);
    return { ok: !r.left.length && r.terminal_survives, python_and_agent_gone_ms: gone.ms, launcher: app.engine.launcher, python: app.engine.pid, ...r };
  },
  async "engine hangs at quit"(work) {
    const app = await start(work);
    const { terminal, run } = await busy(app, work);
    await procs("suspend", app.engine.pid);
    void app.page.evaluate(() => window.masShell.quit()).catch(() => {});
    await app.exited;
    const r = await clean(work, [...enginePids(app), run], terminal);
    return { ok: !!app.last("engine-kill") && !r.left.length && r.terminal_survives, killed_by_shell: !!app.last("engine-kill"), ...r };
  },
  async "both crash together"(work) {
    const app = await start(work);
    const { terminal, run } = await busy(app, work);
    process.kill(app.engine.pid);
    process.kill(app.child.pid);
    const r = await clean(work, [...enginePids(app), run, app.child.pid], terminal);
    return { ok: !r.left.length && r.terminal_survives, ...r };
  },
  async "second instance"(work) {
    const app = await start(work);
    const other = await start(work, { expectWindow: false });
    const code = await other.exited;
    const engines = (await procs("find", work.replaceAll("\\", "/"))).filter((p) => p[2].startsWith("python"));
    const still = (await api(app.page, "GET", "/projects")).status;
    void app.page.evaluate(() => window.masShell.quit()).catch(() => {});
    await app.exited;
    const left = await procs("find", work.replaceAll("\\", "/"));
    return { ok: code === 0 && engines.length === 2 && still === 200 && !left.length, second_exit_code: code, engine_processes: engines.map((p) => p[2]), left };
  },
};

const wanted = process.argv.slice(2);
const names = Object.keys(cases).filter((n) => !wanted.length || wanted.includes(n));
const results = Object.fromEntries(await Promise.all(names.map(async (name) => {
  const work = fresh(name.replaceAll(" ", "-"));
  try { return [name, await cases[name](work)]; } catch (e) { return [name, { ok: false, error: String(e.message ?? e), shell_log: fs.existsSync(path.join(work, "shell.jsonl")) ? fs.readFileSync(path.join(work, "shell.jsonl"), "utf8").split("\n").slice(-6) : [] }]; }
})));
for (const pid of terminals) if (alive(pid)) process.kill(pid);   // the terminals this test opened
await sleep(300);
console.log(JSON.stringify(results, null, 1));
fs.writeFileSync(new URL("window-engine.result.json", import.meta.url), JSON.stringify(results, null, 1) + "\n");
process.exit(Object.values(results).every((r) => r.ok) ? 0 : 1);
