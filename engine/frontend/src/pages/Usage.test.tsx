import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConnectionsPage } from "./ConnectionsPage";
import { Wrap, connections, fail, hostCapabilities, mockFetch, session, usageItem as item } from "../test/mockApi";
import { resetSession } from "../api/client";
import type { UsageReport } from "../api/types";

beforeEach(() => resetSession());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function show(today: Partial<UsageReport>, week: Partial<UsageReport> = {}, path = "/connections?show=usage") {
  const calls = mockFetch({
    "GET /api/v1/session": session,
    "GET /api/v1/capabilities": () => hostCapabilities(),
    "GET /api/v1/connections": () => connections(),
    "GET /api/v1/usage": (url) => {
      const period = url.searchParams.get("period") as UsageReport["period"];
      return { period, since: "2026-12-29T00:00:00Z", items: [], quotas: [], ...(period === "week" ? week : today) };
    },
  });
  render(<Wrap path={path} route="/connections"><ConnectionsPage /></Wrap>);
  return calls;
}
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
/** The cells of each row, with their name first. */
const table = async (name: string) =>
  within(await screen.findByRole("table", { name })).getAllByRole("row").slice(1)
    .map((row) => [within(row).getByRole("rowheader").textContent, ...within(row).getAllByRole("cell").map((c) => c.textContent)]);

const silentRun = item({ runs: 1, chat_turns: 0, complete: 0, input_tokens: null, cached_input_tokens: null, cached_reported: 0, output_tokens: null });

test("release check: a chat with tokens and a run without are both counted, the total is partial and the charge unavailable", async () => {
  show({ items: [item({ input_tokens: 1200, cached_input_tokens: null, cached_reported: 0, output_tokens: 90 }), { ...silentRun, model: "sonnet" }] });
  expect(await table("Usage by project")).toEqual([["P", "1", "1", "1,200partial", "Unavailable", "90partial", "Unavailable"]]);
  expect(screen.getByText(/1 of 2 runs and chat turns has no complete count/)).toBeInTheDocument();
  press("Model");
  expect(await table("Usage by model")).toEqual([
    ["opus", "0", "1", "1,200", "Unavailable", "90", "Unavailable"],
    ["sonnet", "1", "0", "Unavailable", "Unavailable", "Unavailable", "Unavailable"],
    ["Total", "1", "1", "1,200partial", "Unavailable", "90partial", "Unavailable"],
  ]);
});

test("the last seven days are a report of their own", async () => {
  const calls = show({}, { items: [item({ chat_turns: 3, complete: 3, input_tokens: 1234567 })] });
  expect(await screen.findByText("No agent ran and nobody asked in a chat today.")).toBeInTheDocument();
  press("Last 7 days");
  expect((await table("Usage by project"))[0].slice(0, 4)).toEqual(["P", "0", "3", "1,234,567"]);
  expect(screen.queryByText(/no complete count/)).toBeNull();
  expect(calls.filter((c) => c.url.pathname === "/api/v1/usage").map((c) => c.url.searchParams.get("period"))).toEqual(["today", "week"]);
  press("Connection");
  expect((await table("Usage by connection"))[0][0]).toBe("Claude subscription");
});

test("work that still runs is not called a missing count, and older runs are explained", async () => {
  show({ items: [{ ...silentRun, running: 1 }, item()] });
  await table("Usage by project");
  expect(screen.getByText(/1 of them still works/)).toBeInTheDocument();
  expect(screen.queryByText(/no complete count/)).toBeNull();
  expect(screen.queryByText(/before MAS 0.2.0/)).toBeNull();
  cleanup();
  show({ items: [{ ...silentRun, model: null }] });
  await table("Usage by project");
  expect(screen.getByText(/before MAS 0.2.0/)).toBeInTheDocument();
});

test("a charge is shown only when the provider named it", async () => {
  const connection = { connection_id: "work", name: "Router", kind: "api_key" as const };
  show({ items: [item({ connection, charges: [{ amount: 0.0125, unit: "credits" }], charged: 1 }), item({ connection, model: "other" }), item({ model: "sonnet" })] });
  await table("Usage by project");
  press("Model");
  expect((await table("Usage by model")).map((r) => r[6])).toEqual(["0.0125 credits", "Unavailable", "Unavailable", "0.0125 creditspartial"]);
});

test("the remaining quota comes from the CLI, and is unavailable for the others", async () => {
  show({ quotas: [{
    connection: { connection_id: "claude", name: "Claude subscription", kind: "sign_in" }, seen_at: "2026-12-29T10:00:00Z",
    windows: [{ name: "five_hour", used_percent: 52.4, resets_at: "2026-12-29T15:00:00Z" }, { name: "seven_day", used_percent: 5, resets_at: null }],
  }] });
  const claude = within(await screen.findByRole("region", { name: "Claude subscription" }));
  expect(claude.getAllByRole("meter").map((m) => [m.getAttribute("aria-label"), m.getAttribute("aria-valuenow")])).toEqual([["5-hour limit, left", "47"], ["Weekly limit, left", "95"]]);
  expect(claude.getByText(/47 % left/)).toHaveTextContent("starts again");
  expect(claude.getByText(/95 % left/)).not.toHaveTextContent("starts again");
  expect(screen.getByText(/Unavailable:/).closest("p")).toHaveTextContent("Unavailable: ChatGPT subscription (Codex), Google subscription (agy), Logins stored in opencode.");
});

test("the page opens with the accounts, and an error of the report is shown", async () => {
  const calls = show({}, {}, "/connections");
  expect(await screen.findByRole("article", { name: "Claude subscription" })).toBeInTheDocument();
  expect(calls.some((c) => c.url.pathname === "/api/v1/usage")).toBe(false);
  press("Usage");
  expect(await screen.findByText(/nobody asked in a chat today/)).toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Claude subscription" })).toBeNull();
  press("Accounts and keys");
  expect(await screen.findByRole("article", { name: "Claude subscription" })).toBeInTheDocument();
  cleanup();
  mockFetch({ "GET /api/v1/session": session, "GET /api/v1/capabilities": () => hostCapabilities(), "GET /api/v1/connections": () => connections(), "GET /api/v1/usage": () => fail(500, "internal_error", "Broken") });
  render(<Wrap path="/connections?show=usage" route="/connections"><ConnectionsPage /></Wrap>);
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Broken"));
});
