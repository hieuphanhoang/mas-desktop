// Thin HTTP client over the slice-1 contract (docs/contract/openapi.yaml).
// Rules implemented here, so pages never repeat them:
//  - same-origin cookie session; CSRF token sent on every mutation (X-MAS-CSRF);
//  - every mutation carries an Idempotency-Key (stable per logical action, see idempotencyKey);
//  - PUT/preview/apply carry If-Match from the last ETag seen for that resource;
//  - all errors are the contract's Error shape, surfaced as ApiError.

export interface ApiErrorBody {
  code: string;
  message: string;
  details: { location: string; code: string; message: string }[];
  request_id: string;
  retryable: boolean;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly body: ApiErrorBody | null,
  ) {
    super(body?.message ?? `HTTP ${status}`);
  }
  get code() {
    return this.body?.code ?? `http_${this.status}`;
  }
}

export const API_BASE = "/api/v1";

let csrfToken: string | null = null;
let pending: Promise<string> | null = null;
let startToken = takeStartToken();
let refused = false;
const listeners = new Set<() => void>();
let database: string | null = null;
const databaseListeners = new Set<(id: string) => void>();

/** `mas web` opens /#start=<token>. The token works once, so it leaves the address and the history. */
function takeStartToken(): string | null {
  const found = /^#start=([0-9a-f]{32,128})$/.exec(window.location.hash);
  if (!found) return null;
  window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
  return found[1];
}

/** True while the engine gives this page no Owner session, for example after `mas web` was restarted. */
export const sessionRefused = () => refused;

export function onSessionChange(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Calls back once it is known which database the engine works with. The same project id can mean another folder
 *  in another database, so what this browser remembers counts only for the one it was made with. */
export function onDatabase(listener: (id: string) => void) {
  databaseListeners.add(listener);
  if (database) listener(database);
}

/** GET /session returns {csrf_token, expires_at, database_id} and sets the cookie. It needs a valid cookie, the start
 *  token of the address, or the secret that MAS Desktop adds outside the page.
 *  Concurrent first requests share one bootstrap instead of each fetching a session. */
export async function ensureSession(): Promise<string> {
  if (csrfToken) return csrfToken;
  if (!pending) {
    pending = (async () => {
      const headers: Record<string, string> = startToken ? { "X-MAS-Start-Token": startToken } : {};
      const res = await fetch(`${API_BASE}/session`, { credentials: "same-origin", headers });
      if (res.ok || res.status === 401) startToken = null;
      if (refused !== (res.status === 401)) {
        refused = !refused;
        listeners.forEach((listener) => listener());
      }
      if (!res.ok) throw new ApiError(res.status, await safeJson(res));
      const data = (await res.json()) as { csrf_token: string; database_id?: string };
      if (data.database_id && data.database_id !== database) {
        // The files on this page are from the other database: a save could reach another folder.
        if (database) throw new ApiError(409, { code: "other_database", message: "MAS now works with other data than this page. Copy the text that is not saved yet, then load the page again (Ctrl+R).", details: [], request_id: "", retryable: false });
        database = data.database_id;
        databaseListeners.forEach((listener) => listener(data.database_id!));
      }
      csrfToken = data.csrf_token;
      return csrfToken;
    })().finally(() => { pending = null; });
  }
  return pending;
}

export function resetSession() {
  csrfToken = null;
}

async function safeJson(res: Response): Promise<ApiErrorBody | null> {
  try {
    return (await res.json()) as ApiErrorBody;
  } catch {
    return null;
  }
}

/** A stable key per logical action: the caller passes something unique to the action (form submit id). */
export function idempotencyKey(seed?: string): string {
  if (seed) return seed.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 128);
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  ifMatch?: string;
  idempotencyKey?: string;
  signal?: AbortSignal;
}

export interface Envelope<T> {
  data: T;
  etag: string | null;
  status: number;
}

export async function request<T>(path: string, opts: RequestOptions = {}, retried = false): Promise<Envelope<T>> {
  const method = opts.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  // Every protected route needs the local session cookie, reads included: bootstrap it once.
  const token = await ensureSession();
  if (method !== "GET") {
    headers["X-MAS-CSRF"] = token;
    headers["Idempotency-Key"] = opts.idempotencyKey ?? idempotencyKey();
    if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  }
  if (opts.ifMatch) headers["If-Match"] = opts.ifMatch;
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    signal: opts.signal,
  });
  if (res.status === 401) {
    resetSession();
    // An expired session is re-bootstrapped once; a mutation keeps its idempotency key so a retry is safe.
    if (!retried) return request<T>(path, { ...opts, idempotencyKey: headers["Idempotency-Key"] ?? opts.idempotencyKey }, true);
  }
  if (!res.ok) throw new ApiError(res.status, await safeJson(res));
  const etag = res.headers.get("ETag");
  const data = res.status === 204 ? (undefined as T) : ((await res.json()) as T);
  return { data, etag, status: res.status };
}

export const get = <T>(path: string, signal?: AbortSignal) => request<T>(path, { signal });
export const post = <T>(path: string, body?: unknown, o: Omit<RequestOptions, "method" | "body"> = {}) =>
  request<T>(path, { ...o, method: "POST", body });
export const put = <T>(path: string, body: unknown, o: Omit<RequestOptions, "method" | "body"> = {}) =>
  request<T>(path, { ...o, method: "PUT", body });
export const del = <T>(path: string, o: Omit<RequestOptions, "method" | "body"> = {}) =>
  request<T>(path, { ...o, method: "DELETE" });
