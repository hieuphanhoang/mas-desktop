import { mockFetch, session } from "../test/mockApi";
import { cursorGreater, subscribe, type EventEnvelope } from "./events";

test("cursors compare numerically, not lexically", () => {
  expect(cursorGreater("10", "9")).toBe(true);
  expect(cursorGreater("9", "10")).toBe(false);
  expect(cursorGreater("12345678901234567890", "12345678901234567889")).toBe(true);
  expect(cursorGreater("5", "5")).toBe(false);
});

describe("subscribe", () => {
  class Source {
    static all: Source[] = [];
    readyState = 0;
    onopen = () => {};
    onerror = () => {};
    onmessage = (_: { data: string }) => {};
    constructor(public url: string) { Source.all.push(this); }
    addEventListener() {}
    close() { this.readyState = 2; }
    event(id: string) { this.onmessage({ data: JSON.stringify({ event_id: id, type: "run.started", payload: {} }) }); }
    /** What a browser does when the answer is not 200: no retry of its own. */
    refuse() { this.readyState = 2; this.onerror(); }
  }

  beforeEach(() => {
    Source.all = [];
    vi.stubGlobal("EventSource", Source);
    vi.useFakeTimers();
  });
  afterEach(() => { vi.useRealTimers(); });

  test("a refused stream gets a new session and goes on after the last event", async () => {
    const calls = mockFetch({ "GET /api/v1/session": session });
    const seen: string[] = [];
    const states: string[] = [];
    const sub = subscribe({ projectId: "p", after: "4", onReset: () => {}, onEvent: (e: EventEnvelope) => seen.push(e.event_id), onStateChange: (s) => states.push(s) });
    const [first] = Source.all;
    first.onopen();
    first.event("5");
    first.event("5");
    first.onerror(); // a dropped connection: the browser reconnects by itself
    await vi.advanceTimersByTimeAsync(20_000);
    expect(Source.all).toHaveLength(1);

    first.refuse();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(calls.map((c) => c.url.pathname)).toEqual(["/api/v1/session"]);
    expect(Source.all[1].url).toContain("after=5");
    Source.all[1].refuse(); // refused again: waits longer
    await vi.advanceTimersByTimeAsync(1_900);
    expect(Source.all).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(200);
    Source.all[2].onopen();
    Source.all[2].event("6");
    expect(seen).toEqual(["5", "6"]);
    expect(states.at(-1)).toBe("open");

    Source.all[2].refuse();
    sub.close();
    await vi.advanceTimersByTimeAsync(20_000);
    expect(Source.all).toHaveLength(3);
    expect(states.at(-1)).toBe("closed");
  });
});
