import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { AgentMcpServer, McpServer } from "../api/mcp";
import type { AgentView } from "../api/types";
import { Wrap, mockFetch } from "../test/mockApi";
import { AgentServers } from "./AgentServers";

const server = (id: string, over: Partial<McpServer> = {}): McpServer => ({
  server_id: id, name: id, kind: "local", command: "npx", program: "npx", arguments: [], folder: null, address: null, values: [], digest: "a".repeat(64),
  approved_at: "2026-12-27T10:00:00Z", problem: null, warnings: [], last_test: null, agents: [],
  tools: [{ name: "look", title: null, description: "", effect: "reads" }, { name: "wipe", title: null, description: "", effect: "changes" }], ...over,
});
const open = (servers: McpServer[], chosen: AgentMcpServer[] = [], launch_mode = "managed") => {
  const calls = mockFetch({
    "GET /api/v1/session": () => ({ csrf_token: "t", expires_at: "2999-01-01T00:00:00Z" }),
    "GET /api/v1/mcp-servers": () => ({ items: servers }),
    "GET /api/v1/projects/p/agents/ann/mcp-servers": () => ({ items: chosen }),
    "PUT /api/v1/projects/p/agents/ann/mcp-servers": (_, init) => {
      chosen = (JSON.parse(String(init?.body)) as { items: AgentMcpServer[] }).items.map((i) => ({ ...i, name: i.server_id, problem: null }));
      return { items: chosen };
    },
  });
  const a = { config: { id: "ann", name: "Ann", harness: "claude", launch_mode } } as unknown as AgentView;
  render(<Wrap path="/" route="/"><AgentServers projectId="p" a={a} /></Wrap>);
  return calls;
};

test("the Owner chooses a server and only some of its tools", async () => {
  const calls = open([server("notes"), server("new", { approved_at: null })]);
  expect(await screen.findByRole("checkbox", { name: /new/ })).toBeDisabled();
  fireEvent.click(screen.getByRole("checkbox", { name: "notes" }));
  expect(screen.getByRole("radio", { name: /All tools/ })).toBeChecked();
  fireEvent.click(screen.getByRole("radio", { name: /Only these tools/ }));
  expect(screen.getByRole("checkbox", { name: /look/ })).toBeChecked(); // the ones that only read
  expect(screen.getByRole("checkbox", { name: /wipe/ })).not.toBeChecked();
  fireEvent.click(screen.getByRole("checkbox", { name: /look/ }));
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  fireEvent.click(screen.getByRole("checkbox", { name: /wipe/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Save" })).toBeNull());
  expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ items: [{ server_id: "notes", tools: ["wipe"] }] });
  expect(screen.getByText("1 chosen")).toBeInTheDocument();
});

test("a chosen server that needs approval again blocks the agent, and can be taken away", async () => {
  const calls = open([server("notes", { approved_at: null, tools: [] })], [{ server_id: "notes", name: "notes", tools: ["gone"], problem: "It was changed and needs your approval again." }]);
  expect(await screen.findByText(/needs your approval again/)).toHaveTextContent("does not start until this is solved");
  expect(screen.getByRole("checkbox", { name: /gone/ })).toBeChecked();
  fireEvent.click(screen.getByRole("checkbox", { name: /notes/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ items: [] }));
});

test("an agent that MAS does not start has no servers", () => {
  open([server("notes")], [], "manual");
  expect(screen.queryByText("MCP servers")).toBeNull();
});
