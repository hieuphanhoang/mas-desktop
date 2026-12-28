import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, idempotencyKey } from "../api/client";
import { useConnections, useSetAgentConnection } from "../api/queries";
import type { AgentView } from "../api/types";
import { connectionName, paidBy } from "../lib/connections";
import { Button, ErrorNote, Pill } from "./ui";

/** What pays for this agent, and the choice of another connection. A session never moves to another
 *  account, so the engine asks for a new one and the Owner decides. */
export function AgentConnection({ projectId, a }: { projectId: string; a: AgentView }) {
  const list = useConnections();
  const change = useSetAgentConnection(projectId, a.config.id);
  const [wanted, setWanted] = useState<string | null>(null);
  const now = a.connection;
  if (!now) return null; // entries that MAS does not start

  const fits = (list.data ?? []).filter((c) => c.agent_harnesses.some((h) => h === a.config.harness));
  const working = ["busy", "starting", "stopping", "unknown"].includes(a.status.state);
  const asks = change.error instanceof ApiError && change.error.code === "new_session_needed";
  const next = fits.find((c) => c.connection_id === wanted);
  const choose = (connection_id: string, start_new_session: boolean) => {
    setWanted(connection_id);
    change.mutate({ connection_id, start_new_session, key: idempotencyKey() }, { onSuccess: () => setWanted(null) });
  };
  const keep = () => { setWanted(null); change.reset(); };

  return (
    <div className="session" role="group" aria-label="Connection">
      <div className="row row--between">
        <span className="session__label">Connection</span>
        <Pill tone={now.kind === "api_key" ? "info" : "off"}>{paidBy(now)}</Pill>
      </div>
      {now.problem && <div className="note note--bad small">{now.problem}</div>}
      <label className="field">
        <span className="muted small">Pays for the work of {a.config.name}</span>
        <select value={(asks || change.isPending ? wanted : null) ?? now.connection_id} disabled={working || change.isPending || !list.data} onChange={(e) => choose(e.target.value, false)}>
          {!fits.some((c) => c.connection_id === now.connection_id) && <option value={now.connection_id} disabled>{connectionName(now)}</option>}
          {fits.map((c) => <option key={c.connection_id} value={c.connection_id}>{c.name}{c.kind === "api_key" ? " (API key, billed per use)" : ""}</option>)}
        </select>
      </label>
      {asks && next && (
        <div className="note note--warn small" role="alert">
          {a.config.name} has a session with {now.name}. With {next.name} it starts a new session and does not remember the old conversation.
          <div className="row conn__actions">
            <Button variant="primary" disabled={change.isPending} onClick={() => choose(next.connection_id, true)}>Start a new session</Button>
            <Button onClick={keep}>Keep {now.name}</Button>
          </div>
        </div>
      )}
      {!asks && <ErrorNote error={change.error} />}
      <ErrorNote error={list.error} />
      <div className="muted small">
        {working ? "You can change it when the agent is idle." : <>Sign-ins and API keys are on the <Link to="/connections">Connections page</Link>.</>}
      </div>
    </div>
  );
}
