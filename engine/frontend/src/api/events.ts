// SSE subscriber for GET /projects/{p}/events (events.schema.json).
// Bootstrap: caller fetches a snapshot, reads its event_cursor, then subscribes with ?after=.
// Reconnect: the browser resends Last-Event-ID automatically; we dedupe by event_id. It gives up when the
// server refuses the stream (a restarted engine knows no old session): then we open a new session and stream.
// stream.reset_required: close, tell the caller to refetch, and resubscribe from the new cursor.

import { ensureSession, resetSession } from "./client";

const CLOSED = 2; // EventSource.CLOSED
const RETRY_FIRST_MS = 1_000;
const RETRY_MAX_MS = 15_000;

export interface EventEnvelope<P = unknown> {
  schema_version: 1;
  event_id: string;
  project_id: string;
  type: string;
  occurred_at: string;
  entity_id: string;
  revision: string;
  correlation_id: string;
  payload: P;
}

export interface Subscription {
  close(): void;
}

export interface SubscribeOptions {
  projectId: string;
  after: string;
  onEvent: (e: EventEnvelope) => void;
  /** Called when the server says the cursor is unusable; the caller refetches and resubscribes. */
  onReset: (reason: string) => void;
  onStateChange?: (state: "connecting" | "open" | "closed") => void;
}

/** Cursors are decimal strings; compare as BigInt, never lexically (contract note). */
export function cursorGreater(a: string, b: string): boolean {
  return BigInt(a) > BigInt(b);
}

export function subscribe(opts: SubscribeOptions): Subscription {
  let last = opts.after;
  let es: EventSource;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let delay = RETRY_FIRST_MS;
  let closed = false;

  const connect = () => {
    es = new EventSource(`/api/v1/projects/${encodeURIComponent(opts.projectId)}/events?after=${encodeURIComponent(last)}`, { withCredentials: true });
    opts.onStateChange?.("connecting");
    es.onopen = () => {
      delay = RETRY_FIRST_MS;
      opts.onStateChange?.("open");
    };
    // The server sets `event:` to the type, so each type needs a listener; `message` catches untyped frames.
    for (const t of EVENT_TYPES) es.addEventListener(t, handle as EventListener);
    es.onmessage = handle;
    es.onerror = () => {
      opts.onStateChange?.("connecting");
      if (es.readyState !== CLOSED) return;
      retry = setTimeout(async () => {
        resetSession();
        await ensureSession().catch(() => undefined); // still refused or away: the next try asks again
        if (!closed) connect();
      }, delay);
      delay = Math.min(delay * 2, RETRY_MAX_MS);
    };
  };

  const handle = (raw: MessageEvent) => {
    let env: EventEnvelope;
    try {
      env = JSON.parse(raw.data as string) as EventEnvelope;
    } catch {
      return;
    }
    if (env.type === "stream.reset_required") {
      const reason = (env.payload as { reason?: string })?.reason ?? "unknown";
      close();
      opts.onReset(reason);
      return;
    }
    if (!cursorGreater(env.event_id, last)) return; // duplicate or replayed
    last = env.event_id;
    opts.onEvent(env);
  };

  const close = () => {
    closed = true;
    clearTimeout(retry);
    es.close();
    opts.onStateChange?.("closed");
  };

  connect();
  return { close };
}

export const EVENT_TYPES = [
  "project.changed",
  "agent.status_changed",
  "delivery.queued",
  "delivery.state_changed",
  "run.started",
  "run.finished",
  "thread.changed",
  "inbox.changed",
  "stream.reset_required",
] as const;
