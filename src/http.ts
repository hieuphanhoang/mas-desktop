// Small requests from the main process to an engine on this computer.
import http from "node:http";

export interface Answer { status: number; headers: http.IncomingHttpHeaders; body: unknown }

export function call(origin: string, method: string, path: string, headers: Record<string, string> = {}, body?: unknown, timeout = 3_000): Promise<Answer> {
  const data = body === undefined ? undefined : JSON.stringify(body);
  return new Promise((resolve, reject) => {
    const request = http.request(origin + path, {
      method, timeout, agent: false,
      headers: { ...headers, ...(data === undefined ? {} : { "Content-Type": "application/json", "Content-Length": String(Buffer.byteLength(data)) }) },
    }, (response) => {
      const chunks: Buffer[] = [];
      response.on("data", (chunk: Buffer) => chunks.push(chunk));
      response.on("error", reject);
      response.on("end", () => {
        let parsed: unknown = null;
        try { parsed = JSON.parse(Buffer.concat(chunks).toString("utf8")); } catch { /* not JSON */ }
        resolve({ status: response.statusCode ?? 0, headers: response.headers, body: parsed });
      });
    });
    request.on("timeout", () => request.destroy(new Error("The engine did not answer in time.")));
    request.on("error", reject);
    request.end(data);
  });
}
