import { useState } from "react";
import { Link } from "react-router-dom";
import { idempotencyKey } from "../api/client";
import { useAgentMcp, useMcpServers, useSetAgentMcp, type McpChoice, type McpServer } from "../api/mcp";
import type { AgentView } from "../api/types";
import { Effect } from "./mcp/parts";
import "./mcp/mcp.css";
import { Button, ErrorNote, Pill } from "./ui";

const same = (a: McpChoice[], b: McpChoice[]) => {
  const text = (items: McpChoice[]) => JSON.stringify(items.map((i) => [i.server_id, i.tools && [...i.tools].sort()]).sort());
  return text(a) === text(b);
};

/** The MCP servers and tools of one agent. Everything that is not chosen is refused, not asked about. */
export function AgentServers({ projectId, a }: { projectId: string; a: AgentView }) {
  const servers = useMcpServers();
  const saved = useAgentMcp(projectId, a.config.id);
  const save = useSetAgentMcp(projectId, a.config.id);
  const [draft, setDraft] = useState<McpChoice[] | null>(null);
  if (a.config.launch_mode === "manual") return null; // MAS does not start it

  const now: McpChoice[] = (saved.data ?? []).map(({ server_id, tools }) => ({ server_id, tools }));
  const chosen = draft ?? now;
  const changed = draft !== null && !same(draft, now);
  const set = (id: string, item: McpChoice | null) => { save.reset(); setDraft([...chosen.filter((c) => c.server_id !== id), ...(item ? [item] : [])]); };
  const empty = chosen.some((c) => c.tools?.length === 0);

  return (
    <div className="session mcp" role="group" aria-label="MCP servers">
      <div className="row row--between">
        <span className="session__label">MCP servers</span>
        <Pill tone={now.length ? "info" : "off"}>{now.length ? `${now.length} chosen` : "none"}</Pill>
      </div>
      <ErrorNote error={servers.error ?? saved.error} />
      {servers.data && saved.data && servers.data.map((s) => (
        <Choice key={s.server_id} s={s} item={chosen.find((c) => c.server_id === s.server_id)} was={now.some((c) => c.server_id === s.server_id)}
          problem={saved.data.find((c) => c.server_id === s.server_id)?.problem ?? null} onChange={(item) => set(s.server_id, item)} />
      ))}
      <ErrorNote error={save.error} />
      {changed && (
        <div className="row">
          <Button variant="primary" disabled={save.isPending || empty} onClick={() => save.mutate({ items: chosen, key: idempotencyKey() }, { onSuccess: () => setDraft(null) })}>Save</Button>
          <Button disabled={save.isPending} onClick={() => { save.reset(); setDraft(null); }}>Undo</Button>
          <span className="muted small">{empty ? "Choose at least one tool." : "It counts from the next run on."}</span>
        </div>
      )}
      <div className="muted small">
        {servers.data?.length === 0 ? "There are no servers yet. " : ""}Servers are added and approved on the <Link to="/mcp-servers">MCP servers page</Link>.
      </div>
    </div>
  );
}

function Choice({ s, item, was, problem, onChange }: { s: McpServer; item: McpChoice | undefined; was: boolean; problem: string | null; onChange: (item: McpChoice | null) => void }) {
  const ready = !!s.approved_at && !s.problem;
  const picked = item?.tools ?? null;
  const known = s.tools.map((t) => t.name);
  const gone = (picked ?? []).filter((name) => !known.includes(name));
  const toggle = (name: string) => picked && onChange({ server_id: s.server_id, tools: picked.includes(name) ? picked.filter((n) => n !== name) : [...picked, name] });
  return (
    <div className="mcp__choice">
      <label className="check">
        <input type="checkbox" checked={!!item} disabled={!item && !ready} onChange={(e) => onChange(e.target.checked ? { server_id: s.server_id, tools: null } : null)} />
        <span><strong>{s.name}</strong> {!s.approved_at ? <Pill tone="warn">not approved</Pill> : s.problem ? <Pill tone="bad">cannot start</Pill> : null}</span>
      </label>
      {was && item && problem && <div className="note note--bad small">{problem} The agent does not start until this is solved or the server is taken away.</div>}
      {item && (
        <div className="mcp__sub">
          <label className="check"><input type="radio" name={`tools-${s.server_id}`} checked={picked === null} onChange={() => onChange({ server_id: s.server_id, tools: null })} />
            <span>All tools, also those it adds later</span></label>
          <label className="check"><input type="radio" name={`tools-${s.server_id}`} checked={picked !== null} disabled={!known.length && !gone.length} onChange={() => onChange({ server_id: s.server_id, tools: s.tools.filter((t) => t.effect === "reads").map((t) => t.name) })} />
            <span>Only these tools{!known.length && !gone.length && <span className="muted"> (test the server first, so that MAS knows them)</span>}</span></label>
          {picked && (
            <div className="mcp__sub">
              {s.tools.map((t) => (
                <label key={t.name} className="check" title={t.description}>
                  <input type="checkbox" checked={picked.includes(t.name)} onChange={() => toggle(t.name)} /><span><code>{t.name}</code> <Effect tool={t} /></span>
                </label>
              ))}
              {gone.map((name) => (
                <label key={name} className="check"><input type="checkbox" checked onChange={() => toggle(name)} /><span><code>{name}</code> <span className="muted small">{known.length ? "not found by the last test" : "not seen yet, test the server"}</span></span></label>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
