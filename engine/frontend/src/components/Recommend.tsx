import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useModels } from "../api/chats";
import { useConnectionStatuses } from "../api/queries";
import type { AgentConfig, Connection } from "../api/types";
import { billing } from "../lib/connections";
import { WORK, findConnection, findModel, type Work } from "../lib/recommend";
import { Button } from "./ui";

interface Props {
  /** The kind of work by the words of the request, or null when they do not say it. */
  guess: Work | null;
  connections: Connection[];
  /** What is chosen now. */
  now: { connection: string | null; model: string; effort: string | null };
  /** The agent that the model is for. Without one it is for a chat, which only reads. */
  agent?: AgentConfig;
  /** What else the Owner should know about the connection in use. */
  note?: string | null;
  /** Stands above the kind of work, for example the question. */
  children?: ReactNode;
  onUse: (choice: { connection: string; model: string; effort: string | null }) => void;
}

/** Suggests a model beside the place where one is chosen. MAS works it out on this computer, and nothing changes until
 *  the Owner takes it. */
export function Recommend(props: Props) {
  const [open, setOpen] = useState(false);
  if (!open) return <div><Button type="button" onClick={() => setOpen(true)}>Recommend</Button></div>;
  return <Answer {...props} onClose={() => setOpen(false)} />;
}

function Answer({ guess, connections, now, agent, note, children, onUse, onClose }: Props & { onClose: () => void }) {
  const [chosen, choose] = useState<Work | null>(null);
  const work = chosen ?? guess ?? (agent ? "change" : "question"), { writes, why } = WORK[work];

  // The others are only asked when the connection in use is not ready: each of them has to start its program for that.
  const present = connections.find((c) => c.connection_id === now.connection), mine = useConnectionStatuses(present ? [present.connection_id] : []);
  const stays = !!present && !!findConnection([{ connection: present, status: mine[0]?.data }], now.connection, agent).connection;
  const asking = mine.some((q) => q.isPending), others = asking || stays ? [] : connections.filter((c) => c !== present), theirs = useConnectionStatuses(others.map((c) => c.connection_id));
  const found = findConnection(connections.map((c) => ({ connection: c, status: c === present ? mine[0]?.data : theirs[others.indexOf(c)]?.data })), now.connection, agent);
  const c = found.connection, waiting = asking || theirs.some((q) => q.isPending);
  // The list of an API key comes from the provider, so it is only used when it is there already.
  const models = useModels(c && !waiting ? c.connection_id : "", c?.kind === "sign_in");
  const best = c && findModel(models.data ?? [], c, work, c === present ? now : { model: "", effort: null });
  const same = best && c === present && best.model === now.model && best.effort === now.effort;

  const answer = () => {
    if (!agent && writes) return <p>A chat reads files but does not change them. For changes ask an agent: use <Link to="/projects/quick">Quick Task</Link>, or write to the lead of a project.</p>;
    if (waiting) return <p role="status">Checking your connections...</p>;
    if (!c) {
      return (
        <div role="status">
          <p><strong>No connection fits.</strong> Nothing was started or sent.</p>
          <ul>{[...found.reasons, ...found.others].map((line) => <li key={line}>{line}</li>)}</ul>
          <p>Choose another one here, or sign in under <Link to="/connections">Connections</Link>.</p>
        </div>
      );
    }
    if (models.isLoading) return <p role="status">Reading the list of models...</p>;
    if (!best) return <p role="status">{c.name} does not say which of its models fits what. Choose one yourself.</p>;
    const reasons = [why, ...found.reasons, best.why, agent && !writes && agent.owns.length > 0 && `${agent.name} may still change what it owns. An agent that owns no path cannot.`, c === present && note];
    return (
      <div role="status">
        <p><strong>{best.label}</strong>{best.effort && <>, effort <strong>{best.effort}</strong></>}<br /><span className="muted">{c.name}: {billing(c)}</span></p>
        <p>{reasons.filter(Boolean).join(" ")}</p>
        {same && <p>You have chosen this already.</p>}
      </div>
    );
  };
  return (
    <div className="note small recommend" role="group" aria-label={`Recommendation${agent ? ` for ${agent.name}` : ""}`}>
      {children}
      <label className="field field--inline"><span>Kind of work</span>
        <select value={work} onChange={(e) => choose(e.target.value as Work)}>
          {(Object.keys(WORK) as Work[]).map((w) => <option key={w} value={w}>{WORK[w].label}</option>)}
        </select>
      </label>
      {answer()}
      <div className="row">
        {best && !waiting && !same && (agent || !writes) && <Button type="button" variant="primary" onClick={() => { onUse({ connection: c.connection_id, model: best.model, effort: best.effort }); onClose(); }}>Use it</Button>}
        <Button type="button" onClick={onClose}>Close</Button>
        <span className="muted">Worked out on this computer. No model was asked.</span>
      </div>
    </div>
  );
}
