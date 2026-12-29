// The MAS engine as a child process of this app (docs/contract/README.md of MAS, "Desktop link").
import { spawn, type ChildProcess } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { call } from "./http";
import { python } from "./paths";

const START_MS = 60_000;
/** The engine itself gives up after 15 s when the pipe closes. */
const STOP_MS = 20_000;
const LOG_LIMIT = 5 * 1024 * 1024;

export interface Worker { project_id: string; project_name: string; agent_id: string; agent_name: string }
export interface Work {
  state: "running" | "stopping";
  started_by: "desktop" | "command";
  runs: (Worker & { delivery_id: string; started_at: string })[];
  /** Chat answers being written. An older engine does not have them. */
  answers?: { project_name: string; chat_title: string; started_at: string }[];
  queued_count: number;
  terminals: Worker[];
  /** The next request that MAS sends by itself, or null. An older engine sends none. */
  next_run?: { project_name: string; title: string; planned_at: string } | null;
}

export type Failure = "state_locked" | "port_unavailable" | "cannot_start";
export type Start = { ok: true } | { ok: false; code: Failure; message: string };

const later = <T>(ms: number, value: T) => new Promise<T>((resolve) => { setTimeout(() => resolve(value), ms).unref(); });

/** Below the range Windows hands out by itself, so the port is likely to be free next time too. */
export async function choosePort(): Promise<number> {
  for (;;) {
    const port = 20_000 + Math.floor(Math.random() * 20_000);
    const free = await new Promise<boolean>((resolve) => {
      const probe = net.createServer().once("error", () => resolve(false));
      probe.listen({ port, host: "127.0.0.1", exclusive: true }, () => probe.close(() => resolve(true)));
    });
    if (free) return port;
  }
}

function openLog(file: string): number {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  try {
    if (fs.statSync(file).size > LOG_LIMIT) fs.renameSync(file, file.replace(/\.log$/, ".old.log"));
  } catch { /* no log yet */ }
  return fs.openSync(file, "a");
}

export class Engine {
  /** Opens an Owner session. It leaves this process only over the private pipe and in session requests. */
  readonly secret = randomBytes(32).toString("hex");
  readonly origin: string;
  /** The exit code, once the process is gone. */
  readonly exited: Promise<number | null>;
  private readonly child: ChildProcess;
  private readonly first: Promise<Start>;
  private session: { cookie: string; csrf: string } | null = null;

  constructor(engineDir: string, port: number, stateDir: string, mode: string[], logFile: string) {
    this.origin = `http://127.0.0.1:${port}`;
    const log = openLog(logFile);
    // -I: neither the working folder nor PYTHON* variables can bring in other code.
    this.child = spawn(python(engineDir), ["-I", "-X", "utf8", "-m", "mas_backend", "serve", "--shell",
      "--port", String(port), "--state-dir", stateDir, ...mode], { cwd: path.dirname(logFile), stdio: ["pipe", "pipe", log], windowsHide: true });
    fs.closeSync(log);
    this.exited = new Promise((resolve) => {
      this.child.once("exit", (code) => resolve(code));
      this.child.once("error", () => resolve(null));
    });
    this.first = this.listen();
    this.child.stdin!.on("error", () => undefined); // the engine is gone; "exit" tells
    this.child.stdin!.write(JSON.stringify({ secret: this.secret }) + "\n");
  }

  private listen(): Promise<Start> {
    const said = new Promise<Start>((resolve) => {
      let text = "";
      this.child.stdout!.setEncoding("utf8").on("data", (chunk: string) => {
        text += chunk;
        for (let end = text.indexOf("\n"); end >= 0; end = text.indexOf("\n")) {
          let line: { event?: string; code?: Failure; message?: string } = {};
          try { line = JSON.parse(text.slice(0, end)); } catch { /* not for us */ }
          text = text.slice(end + 1);
          if (line.event === "ready") resolve({ ok: true });
          if (line.event === "failed") resolve({ ok: false, code: line.code ?? "cannot_start", message: line.message ?? "" });
        }
      });
      this.child.once("error", (error) => resolve({ ok: false, code: "cannot_start", message: error.message }));
      void this.exited.then((code) => resolve({ ok: false, code: "cannot_start", message: `The engine ended during its start (code ${code}).` }));
    });
    const slow: Start = { ok: false, code: "cannot_start", message: "The engine did not get ready within a minute." };
    return Promise.race([said, later(START_MS, slow)]);
  }

  async start(): Promise<Start> {
    const result = await this.first;
    if (!result.ok) {
      this.child.kill();
      await this.exited;
    }
    return result;
  }

  private async owner(method: string, route: string, body?: unknown): Promise<unknown> {
    for (let retry = false; ; retry = true) {
      if (!this.session) {
        const opened = await call(this.origin, "GET", "/api/v1/session", { "X-MAS-Owner-Secret": this.secret });
        const cookie = opened.headers["set-cookie"]?.[0]?.split(";")[0];
        if (opened.status !== 200 || !cookie) throw new Error(`The engine refused the app's session (${opened.status}).`);
        this.session = { cookie, csrf: (opened.body as { csrf_token: string }).csrf_token };
      }
      const answer = await call(this.origin, method, "/api/v1" + route,
        { Cookie: this.session.cookie, "X-MAS-CSRF": this.session.csrf, "Idempotency-Key": randomUUID() }, body);
      if (answer.status === 401 && !retry) { this.session = null; continue; }
      if (answer.status >= 400) throw new Error((answer.body as { message?: string } | null)?.message ?? `The engine answered ${answer.status}.`);
      return answer.body;
    }
  }

  work(): Promise<Work> {
    return this.owner("GET", "/service") as Promise<Work>;
  }

  /** finish: nothing new starts, and the engine ends after its runs. */
  async finish(): Promise<Work> {
    return (await this.owner("POST", "/service/stop", { runs: "finish" })) as Work;
  }

  /** Cancels what runs and ends the engine; after the limit, by force. */
  async stop(limit = STOP_MS): Promise<void> {
    this.child.stdin!.end(); // the engine takes this as "the window is gone"
    const code = await Promise.race([this.exited, later(limit, "late" as const)]);
    if (code === "late") {
      this.child.kill();
      await this.exited;
    }
  }
}
