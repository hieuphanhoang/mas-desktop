// An engine that this app did not start (mas web, mas serve) but that holds the chosen data folder.
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { call } from "./http";
import type { Work } from "./engine";

const PROBE = "X-MAS-Instance-Probe";

export class OtherEngine {
  private constructor(readonly origin: string, private readonly token: string) {}

  /** Only an engine that proves it wrote the folder's instance.json. */
  static async find(stateDir: string): Promise<OtherEngine | null> {
    try {
      const record = JSON.parse(fs.readFileSync(path.join(stateDir, "instance.json"), "utf8")) as { host: unknown; port: unknown; token: unknown };
      if ((record.host !== "127.0.0.1" && record.host !== "::1") || !Number.isInteger(record.port) || typeof record.token !== "string" || !record.token) return null;
      const origin = `http://${record.host === "::1" ? "[::1]" : record.host}:${record.port as number}`;
      const health = await call(origin, "GET", "/api/v1/health", { [PROBE]: record.token }, undefined, 2_000);
      return health.status === 200 && health.headers["x-mas-instance-match"] === "true" ? new OtherEngine(origin, record.token) : null;
    } catch {
      return null;
    }
  }

  /** null: it does not answer such questions (an older version, or another MAS Desktop). */
  async work(): Promise<Work | null> {
    const answer = await call(this.origin, "GET", "/api/v1/service", { [PROBE]: this.token });
    return answer.status === 200 ? (answer.body as Work) : null;
  }

  async finish(): Promise<void> {
    const answer = await call(this.origin, "POST", "/api/v1/service/stop", { [PROBE]: this.token, "Idempotency-Key": randomUUID() }, { runs: "finish" });
    if (answer.status >= 400) throw new Error(`The other MAS refused to stop (${answer.status}).`);
  }

  /** An address that opens this engine in the browser, once. */
  async startAddress(): Promise<string | null> {
    const answer = await call(this.origin, "POST", "/api/v1/service/start-token", { [PROBE]: this.token });
    return answer.status === 201 ? `${this.origin}/#start=${(answer.body as { start_token: string }).start_token}` : null;
  }
}
