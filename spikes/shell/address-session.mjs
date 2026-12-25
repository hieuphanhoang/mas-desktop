// Phase 0 test "Address and session". Usage: node address-session.mjs
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { chromium } from "playwright-core";
import { HERE, PYTHON, api, fresh, projectConfig, start } from "./lib.mjs";

const run = promisify(execFile);
const work = fresh("address-session");
const root = path.join(work, "project").replaceAll("\\", "/");
const quit = async (app) => { void app.page.evaluate(() => window.masShell.quit()).catch(() => {}); await app.exited; };
const out = {};

// 1. Settings survive a restart: same port, same origin, same stored values.
let app = await start(work);
const origin = `http://127.0.0.1:${app.engine.port}`;
await app.page.evaluate(() => { localStorage.setItem("mas.theme", "light"); localStorage.setItem("spike.layout", "tree=312"); });
await quit(app);
app = await start(work);
const kept = await app.page.evaluate(() => ({ theme: localStorage.getItem("mas.theme"), shown: document.documentElement.dataset.theme, layout: localStorage.getItem("spike.layout"), origin: location.origin }));
out.settings = { ok: kept.origin === origin && kept.theme === "light" && kept.shown === "light" && kept.layout === "tree=312", ...kept };

// 2. Live updates reach the page, and the real MAS page works on them.
await api(app.page, "POST", "/projects", projectConfig("demo", root));
const live = await app.page.evaluate(async (config) => {
  const s = await (await fetch("/api/v1/session")).json();
  const record = await fetch("/api/v1/projects/demo");
  const got = new Promise((ok, no) => { const es = new EventSource("/api/v1/projects/demo/events?after=0"); const seen = []; es.addEventListener("project.changed", (e) => { seen.push(JSON.parse(e.data).payload.change); if (seen.includes("config_saved")) { es.close(); ok(seen); } }); setTimeout(() => no(new Error("no event")), 8000); });
  config.project.name = "Renamed";
  const t = performance.now();
  await fetch("/api/v1/projects/demo", { method: "PUT", headers: { "X-MAS-CSRF": s.csrf_token, "Idempotency-Key": crypto.randomUUID(), "If-Match": record.headers.get("ETag") }, body: JSON.stringify(config) });
  return { events: await got, after_ms: Math.round(performance.now() - t) };
}, projectConfig("demo", root));
await app.page.goto(origin + "/projects"); 
await app.page.getByText("Renamed").first().waitFor({ timeout: 8000 });
out.live = { ok: live.events.includes("config_saved"), ...live, mas_page_shows_project: true };

// 3. The page never sees the secret, and a frame inside the page cannot open a session.
// Finding: Electron reports a worker's parent frame, so a worker of the main frame counts as the main frame.
// The content policy of Phase 1 must therefore allow workers from the app's own files only (no blob:).
const inside = await app.page.evaluate(async () => {
  const r = await fetch("/api/v1/session"); const seen = JSON.stringify([...r.headers]) + (await r.text()) + document.cookie + JSON.stringify(Object.keys(window.masShell));
  const forged = await fetch("/api/v1/session", { headers: { "X-MAS-Owner-Secret": "f".repeat(64) } });
  const frame = document.createElement("iframe"); frame.src = "/api/v1/health"; document.body.append(frame); await new Promise((r) => (frame.onload = r));
  const child = await frame.contentWindow.fetch("/api/v1/session", { credentials: "omit" });
  const worker = await new Promise((ok) => { const w = new Worker(URL.createObjectURL(new Blob([`fetch("${location.origin}/api/v1/session",{credentials:"omit"}).then(r=>postMessage(r.status),e=>postMessage(String(e)))`]))); w.onmessage = (e) => ok(e.data); });
  return { seen, main: r.status, forged_header_replaced: forged.status, iframe: child.status, worker, node: typeof require, process: typeof process };
});
const secretLike = (t) => (t.match(/\b[0-9a-f]{64}\b/g) ?? []).length;
out.page = { ok: inside.main === 200 && inside.iframe === 401 && inside.node === "undefined" && !secretLike(inside.seen), main_frame: inside.main, iframe_without_cookie: inside.iframe, finding_worker_of_main_frame: inside.worker, node_in_page: inside.node, secret_like_values_seen: secretLike(inside.seen) };

// 4. Another local program: only /health answers.
const { stdout } = await run(PYTHON, [path.join(HERE, "intruder.py"), origin, path.join(work, "state"), `${app.engine.pid},${app.engine.launcher}`]);
const intruder = JSON.parse(stdout);
const passed = intruder.answers.filter((a) => a.status < 400);
out.intruder = { ok: passed.length === 1 && passed[0].request === "GET /api/v1/health" && Object.values(intruder.hex64).every((n) => n === 0), requests: intruder.answers.length, refused: intruder.answers.length - passed.length, answers: intruder.answers.map((a) => `${a.status} ${a.code ?? "ok"} ${a.request} [${a.with_.join(", ")}]`), secret_visible_in: intruder.hex64 };

// 5. A page from another local web server, opened in a normal browser, cannot use the engine either.
const evil = http.createServer((_q, r) => r.setHeader("content-type", "text/html").end("<h1>other site</h1>")).listen(0, "127.0.0.1");
await new Promise((r) => evil.once("listening", r));
const browser = await chromium.launch({ headless: true, channel: "msedge" });
const page = await browser.newPage();
await page.goto(`http://127.0.0.1:${evil.address().port}/`);
const cross = await page.evaluate(async (origin) => { const t = async (f) => { try { return (await f()).status; } catch (e) { return "blocked: " + e.name; } };
  return { read: await t(() => fetch(origin + "/api/v1/session", { credentials: "include" })), write: await t(() => fetch(origin + "/api/v1/projects", { method: "POST", credentials: "include", body: "{}" })) }; }, origin);
const direct = await page.goto(origin + "/api/v1/session"); const visit = { session_in_plain_browser: direct.status() };
await browser.close(); evil.close();
out.other_page = { ok: String(cross.read).startsWith("blocked") && String(cross.write).startsWith("blocked") && visit.session_in_plain_browser === 401, ...cross, ...visit };

// 6. The window refuses to leave the engine's address or open other windows.
const before = app.page.url();
await app.page.evaluate(() => { window.open("https://example.com"); location.href = "https://example.com/"; });
await new Promise((r) => setTimeout(r, 500));
const windows = app.browser.contexts()[0].pages().length;
const permission = await app.page.evaluate(() => new Promise((ok) => navigator.geolocation.getCurrentPosition(() => ok("granted"), (e) => ok("denied " + e.code))));
out.navigation = { ok: app.page.url() === before && windows === 1 && permission.startsWith("denied"), url_unchanged: app.page.url() === before, windows, geolocation: permission };
await quit(app);

console.log(JSON.stringify(out, null, 1));
fs.writeFileSync(new URL("address-session.result.json", import.meta.url), JSON.stringify(out, null, 1) + "\n");
process.exit(Object.values(out).every((r) => r.ok) ? 0 : 1);
