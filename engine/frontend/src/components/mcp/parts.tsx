import type { McpServer, McpTool } from "../../api/mcp";
import { Pill } from "../ui";

const EFFECTS: Record<McpTool["effect"], [string, "ok" | "info" | "warn"]> = {
  reads: ["only reads", "ok"], adds: ["changes, deletes nothing", "info"], changes: ["may change or delete", "warn"],
};

export function Effect({ tool }: { tool: McpTool }) {
  const [label, tone] = EFFECTS[tool.effect];
  return <Pill tone={tone}>{label}</Pill>;
}

export type Shown = Pick<McpServer, "kind" | "command" | "arguments" | "folder" | "address"> & { program?: string | null };

/** The exact program and its arguments, one per line, or the address. */
export function Exact({ server }: { server: Shown }) {
  const lines = server.kind === "remote" ? [server.address ?? "no address"] : [server.program ?? server.command ?? "no program", ...server.arguments];
  return <ol className="mcp__exact" aria-label={server.kind === "remote" ? "Address" : "Program and arguments"}>{lines.map((line, i) => <li key={i}>{line === "" ? <span className="muted">(empty)</span> : line}</li>)}</ol>;
}

export function secretText(hint: string | null) {
  return hint === null ? "secret, no value yet" : hint ? `secret, ends with ${hint}` : "secret, stored";
}
