import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { onlineManager } from "@tanstack/react-query";
import { resetSession } from "../api/client";
import { fail, mockFetch, session } from "../test/mockApi";
import { App } from "./App";

test("renders the shell with navigation", () => {
  render(<App />);
  expect(screen.getByText("MAS")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Agents" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Projects" })).toBeInTheDocument();
});

test("a page without a session says what to do and goes on once one is open", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  resetSession();
  let known = false;
  mockFetch({
    "GET /api/v1/session": () => (known ? session() : fail(401, "owner_session_required")),
    "GET /api/v1/projects": () => ({ items: [{ project_id: "p", name: "Firmware", root: "D:/p", revision: "r", scaffold_state: "applied", agent_count: 0, active_run_count: 0 }], next_cursor: null }),
    "GET /api/v1/inbox": () => ({ items: [], next_cursor: null, sources: [] }),
  });
  render(<App />);
  expect(await screen.findByText(/MAS does not know this page/)).toBeInTheDocument();
  known = true; // mas web opened the session in another tab
  await act(() => vi.advanceTimersByTimeAsync(3_000));
  await waitFor(() => expect(screen.queryByText(/MAS does not know this page/)).not.toBeInTheDocument());
  expect(await screen.findByText("Firmware")).toBeInTheDocument();
  vi.useRealTimers();
});

test("the Workspace comes first in the navigation; the start page is still Projects", () => {
  window.history.replaceState(null, "", "/");
  render(<App />);
  expect(window.location.pathname).toBe("/projects");
  const [first] = within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link");
  expect(first).toHaveTextContent("Workspace");
  fireEvent.click(first);
  expect(window.location.pathname).toBe("/workspace");
  expect(screen.getByText("Open a folder to read and edit its files.")).toBeInTheDocument();
});

test("the navigation has its order, and the old addresses of the Harnesses page lead to Connections", () => {
  for (const old of ["/harnesses", "/capabilities"]) {
    window.history.replaceState(null, "", old);
    const { unmount } = render(<App />);
    expect(window.location.pathname).toBe("/connections");
    expect(screen.getByRole("heading", { name: "Connections" })).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link").map((l) => l.textContent))
      .toEqual(["Workspace", "Projects", "Agents", "Threads", "Inbox", "Connections", "MCP servers"]);
    unmount();
  }
  window.history.replaceState(null, "", "/");
});

test("the pages reach their service when the computer has no network", async () => {
  vi.resetModules(); // nothing is known from an earlier test
  const { App } = await import("./App");
  onlineManager.setOnline(false);
  mockFetch({
    "GET /api/v1/session": () => session(),
    "GET /api/v1/projects": () => ({ items: [{ project_id: "p", name: "Train firmware", root: "D:/p", revision: "r", scaffold_state: "applied", agent_count: 0, active_run_count: 0 }], next_cursor: null }),
    "GET /api/v1/inbox": () => ({ items: [], next_cursor: null, sources: [] }),
  });
  window.history.replaceState(null, "", "/projects");
  render(<App />);
  expect(await screen.findByText("Train firmware")).toBeInTheDocument();
  onlineManager.setOnline(true);
});
