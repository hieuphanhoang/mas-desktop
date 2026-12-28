import { fail, mockFetch, reply, session } from "../test/mockApi";

// The start token is read when the module loads, so each test loads it again.
async function load(address: string) {
  window.history.replaceState(null, "", address);
  vi.resetModules();
  return import("./client");
}

const TOKEN = "a1".repeat(24);

test("sends the start token once and takes it out of the address", async () => {
  const calls = mockFetch({ "GET /api/v1/session": session });
  const { ensureSession, resetSession } = await load(`/projects?x=1#start=${TOKEN}`);
  expect(window.location.href).toMatch(/\/projects\?x=1$/);
  await ensureSession();
  resetSession();
  await ensureSession();
  expect(calls.map((c) => c.headers.get("X-MAS-Start-Token"))).toEqual([TOKEN, null]);
});

test("keeps the start token while the engine does not answer", async () => {
  let up = false;
  const calls = mockFetch({ "GET /api/v1/session": () => (up ? session() : Promise.reject(new TypeError("Failed to fetch"))) });
  const { ensureSession } = await load(`/#start=${TOKEN}`);
  await expect(ensureSession()).rejects.toThrow("Failed to fetch");
  up = true;
  await ensureSession();
  expect(calls[1].headers.get("X-MAS-Start-Token")).toBe(TOKEN);
});

test("other fragments stay, and a refusal is told to the page until a session opens", async () => {
  let known = false;
  mockFetch({ "GET /api/v1/session": () => (known ? session() : fail(401, "owner_session_required")) });
  const { ensureSession, onSessionChange, sessionRefused } = await load("/threads#start=<script>");
  expect(window.location.hash).not.toBe("");
  const changes: boolean[] = [];
  onSessionChange(() => changes.push(sessionRefused()));
  await expect(ensureSession()).rejects.toMatchObject({ code: "owner_session_required" });
  await expect(ensureSession()).rejects.toMatchObject({ status: 401 });
  known = true;
  await ensureSession();
  expect(changes).toEqual([true, false]);
});

test("a request refused once opens a new session and keeps its idempotency key", async () => {
  let refuse = true;
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "POST /api/v1/projects": () => (refuse ? ((refuse = false), fail(401, "unauthorized")) : reply(201, { ok: true })),
  });
  const { post } = await load("/");
  await post("/projects", {});
  const [first, second] = calls.filter((c) => c.method === "POST").map((c) => c.headers.get("Idempotency-Key"));
  expect(first).toBeTruthy();
  expect(second).toBe(first);
  expect(calls.filter((c) => c.url.pathname.endsWith("/session"))).toHaveLength(2);
});

test("a page never goes on with another database", async () => {
  let database_id = "one";
  const calls = mockFetch({ "GET /api/v1/session": () => ({ ...session(), database_id }), "PUT /api/v1/x": () => ({}) });
  const { ensureSession, onDatabase, put, resetSession } = await load("/");
  const seen: string[] = [];
  onDatabase((id) => seen.push(id));
  await ensureSession();
  onDatabase((id) => seen.push(id));
  resetSession();
  await ensureSession();
  database_id = "two";
  resetSession();
  await expect(put("/x", {})).rejects.toMatchObject({ code: "other_database" });
  await expect(put("/x", {})).rejects.toMatchObject({ code: "other_database" });
  expect(seen).toEqual(["one", "one"]);
  expect(calls.filter((c) => c.method === "PUT")).toEqual([]);
});
