// MCP servers (contract 0.10.0): the Owner's list, their import and the choice of each agent.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "../generated/api";
import { get, post, put, request } from "./client";

type S = components["schemas"];
export type McpServer = S["McpServer"];
export type McpTool = S["McpTool"];
export type McpTest = S["McpTest"];
export type SaveMcpServerRequest = S["SaveMcpServerRequest"];
export type McpImportSource = S["McpImportSource"];
export type McpImportItem = S["McpImportItem"];
export type AgentMcpServer = S["AgentMcpServer"];
export type McpChoice = { server_id: string; tools: string[] | null };

const enc = encodeURIComponent;
const server = (id: string) => `/mcp-servers/${enc(id)}`;
const agent = (projectId: string, agentId: string) => `/projects/${enc(projectId)}/agents/${enc(agentId)}/mcp-servers`;
const LIST = ["mcp-servers"] as const;
const agentKey = (projectId: string, agentId: string) => ["mcp-choice", projectId, agentId] as const;

export const useMcpServers = () =>
  useQuery({ queryKey: LIST, queryFn: async () => (await get<{ items: McpServer[] }>("/mcp-servers")).data.items });

/** Reads the settings of Claude and Codex. Mount it only when the Owner asked for that; nothing is kept. */
export const useMcpImports = () =>
  useQuery({ queryKey: ["mcp-imports"], queryFn: async () => (await get<{ items: McpImportSource[] }>("/mcp-servers/import")).data.items, staleTime: 0, gcTime: 0 });

export const useAgentMcp = (projectId: string, agentId: string) =>
  useQuery({ queryKey: agentKey(projectId, agentId), queryFn: async () => (await get<{ items: AgentMcpServer[] }>(agent(projectId, agentId))).data.items });

function useChanged() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: LIST });
    void qc.invalidateQueries({ queryKey: ["mcp-choice"] });
  };
}

/** Adds a server, or replaces the definition of `id`. gcTime 0: a sent secret does not stay in memory. */
export function useSaveMcpServer(id?: string) {
  const changed = useChanged();
  return useMutation({
    gcTime: 0,
    mutationFn: async (v: { body: SaveMcpServerRequest; key: string }) =>
      (await (id ? put<McpServer>(server(id), v.body, { idempotencyKey: v.key }) : post<McpServer>("/mcp-servers", v.body, { idempotencyKey: v.key }))).data,
    onSuccess: changed,
  });
}

export function useDeleteMcpServer(id: string) {
  const changed = useChanged();
  // The client's list of methods has no DELETE yet, but passes any on.
  return useMutation({ mutationFn: async (key: string) => (await request(server(id), { method: "DELETE" as "POST", idempotencyKey: key })).data, onSettled: changed });
}

/** digest names what the Owner saw. The engine refuses if it is something else by now. */
export function useApproveMcpServer(id: string) {
  const changed = useChanged();
  return useMutation({
    mutationFn: async (v: { digest: string; key: string }) => (await post<McpServer>(`${server(id)}/approve`, { digest: v.digest }, { idempotencyKey: v.key })).data,
    onSettled: changed,
  });
}

export function useTestMcpServer(id: string) {
  const changed = useChanged();
  return useMutation({ mutationFn: async (key: string) => (await post<McpServer>(`${server(id)}/test`, undefined, { idempotencyKey: key })).data, onSettled: changed });
}

export function useImportMcpServers() {
  const changed = useChanged();
  return useMutation({
    mutationFn: async (v: { items: { import_id: string; secret: string[] }[]; key: string }) =>
      (await post<{ items: McpServer[] }>("/mcp-servers/import", { items: v.items }, { idempotencyKey: v.key })).data.items,
    onSuccess: changed,
  });
}

export function useSetAgentMcp(projectId: string, agentId: string) {
  const changed = useChanged();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { items: McpChoice[]; key: string }) => (await put<{ items: AgentMcpServer[] }>(agent(projectId, agentId), { items: v.items }, { idempotencyKey: v.key })).data.items,
    onSuccess: (items) => { qc.setQueryData(agentKey(projectId, agentId), items); changed(); },
  });
}
