// The lead of a project: who gets the Owner's requests, and the box that writes to it.
import { Link } from "react-router-dom";
import { idempotencyKey, type ApiError } from "../api/client";
import { useAgentAction, useAgents, useChooseLead, useDelivery, useLead, useProject } from "../api/queries";
import { canLead, outcome } from "../lib/quickTask";
import { reasonText } from "../lib/reasons";
import { byHand, wakeBlock } from "../lib/wake";
import { useDraft } from "../lib/draft";
import type { AgentView, Delivery } from "../api/types";
import { DeliveryState } from "../pages/AgentsPage";
import { RunNotes } from "./Notes";
import { Button, Empty, ErrorNote, Loading } from "./ui";

/** Choose who gets the Owner's requests. A change counts at once and touches no file of the project. */
export function LeadPanel({ projectId }: { projectId: string }) {
  const project = useProject(projectId);
  const lead = useLead(projectId);
  const choose = useChooseLead(projectId);
  const members = (project.data?.config.agents ?? []).filter(canLead);
  if (project.isLoading || lead.isLoading) return <Loading />;
  if (!lead.data) return <ErrorNote error={lead.error} />;
  if (!members.length) return <Empty>No member has a log, so nobody can get your requests yet.</Empty>;
  const l = lead.data;
  return (
    <div className="form">
      {l.problem && <div className="note note--warn small" role="alert">{l.problem}</div>}
      <label className="field field--inline"><span>Lead</span>
        <select name="lead" value={l.problem ? "gone" : l.chosen ? l.agent_id ?? "" : ""} disabled={choose.isPending}
          onChange={(e) => choose.mutate({ agent_id: e.target.value || null, key: idempotencyKey() })}>
          {l.problem && <option value="gone" disabled>choose a new lead</option>}
          <option value="">the first member with a log ({members[0].name})</option>
          {members.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </label>
      <div className="muted small">
        The lead gets your requests and settles technical questions. Approvals stay with you.
        {!l.chosen && members.length > 1 && " Without a choice, another order of the team can change who gets them."}
      </div>
      <ErrorNote error={choose.error} />
    </div>
  );
}

/** What happens to a request after sending, seen from the state of the agent now. */
function waits(a: AgentView): string | null {
  if (byHand(a.config)) return "You pass this request on by hand.";
  if (a.status.queue_paused) return `The queue of ${a.config.name} is paused. Your request waits until you resume it.`;
  if (a.status.active_run_id || a.status.queue_length > 0) return `${a.config.name} is working. Your request waits until the work before it is done.`;
  return null;
}

/** A request that was just sent, followed until it ends. */
export function Sent({ d: first }: { d: Delivery }) {
  const d = useDelivery(first.project_id, first.delivery_id).data ?? first;
  return (
    <div className="note note--ok small" role="status">
      <div className="row">
        {d.thread_ref && <Link to={`/threads/${d.thread_ref.project_id}/${d.thread_ref.log_id}/${d.thread_ref.thread_id}`}>{d.thread_ref.thread_id}</Link>}
        <DeliveryState d={d} />
        <span>{d.state === "queued" ? "It starts when the work before it is done." : reasonText(d.reason)}</span>
      </div>
    </div>
  );
}

/** Writes to the lead. The Owner sees who gets it before sending, and the words stay exactly as they are. */
export function LeadRequest({ projectId, start = "" }: { projectId: string; start?: string }) {
  const lead = useLead(projectId);
  const agents = useAgents(projectId);
  const project = useProject(projectId);
  const message = useAgentAction(projectId).message;
  // Both are kept while the Owner looks at the notes or a thread. With its key, a request that got no answer is never written twice.
  const place = `lead/${projectId}/${start}`;
  const [text, setText] = useDraft(place, start);
  const [key, setKey] = useDraft(`${place}/key`);
  const a = agents.data?.items.find((x) => x.config.id === lead.data?.agent_id);
  // No answer from the engine: only the identical request with the same key is safe.
  const doubt = message.isError ? outcome(message.error) : null;

  if (lead.isLoading || agents.isLoading || project.isLoading) return <Loading />;
  if (lead.error ?? agents.error ?? project.error) return <ErrorNote error={lead.error ?? agents.error ?? project.error} />;
  if (lead.data?.problem) return <LeadPanel projectId={projectId} />;
  if (!a) return <Empty>No member of this project has a log, so there is nobody to write to.</Empty>;

  const block = wakeBlock(a, project.data);
  const later = waits(a);
  const send = (e: React.FormEvent) => {
    e.preventDefault();
    if (block || doubt === "uncertain" || !text.trim()) return;
    const mine = key || idempotencyKey();
    setKey(mine);
    message.mutateAsync({ agent: a.config.id, body: { text, log_id: a.config.log_ids[0] }, key: mine }).then(
      () => { setText(""); setKey(""); },
      // Written but not queued is a verdict, too: the same key would only repeat it after the Owner has looked.
      (error) => { if (outcome(error) === "rejected" || (error as ApiError).code === "not_queued") setKey(""); },
    );
  };
  return (
    <form className="form" onSubmit={send} aria-label="Request to the lead">
      <div>To: <strong>{a.config.name}</strong> <span className="muted">(lead of {project.data?.config.project.name ?? projectId}{lead.data?.chosen ? "" : ", first member with a log"})</span></div>
      <label className="field"><span>Your request (written into a new thread exactly as it is)</span>
        <textarea name="lead-request" rows={5} maxLength={65536} required value={text} disabled={message.isPending || doubt === "unanswered" || doubt === "uncertain"} onChange={(e) => { setText(e.target.value); setKey(""); }} />
      </label>
      <RunNotes projectId={projectId} byHand={byHand(a.config)} />
      {block ? <div className="note note--warn small">{a.config.name} cannot get a request now: {block}.</div> : later && <div className="note small">{later}</div>}
      <ErrorNote error={message.error} />
      {doubt === "unanswered" && <div className="note note--warn small">No answer arrived. Checking repeats the identical request, which is never written twice.</div>}
      {doubt === "uncertain" && (
        <div className="note note--bad small">Your request may be in a thread already, so MAS does not send it again. Look in <Link to={`/threads/${projectId}`}>the threads</Link> first.</div>
      )}
      <div className="row">
        <Button variant="primary" disabled={!!block || message.isPending || doubt === "uncertain" || !text.trim()}>{doubt === "unanswered" ? "Check delivery" : `Send to ${a.config.name}`}</Button>
        {!block && !later && a.config.launch_mode === "managed" && <span className="muted small">Starts a {a.config.harness} turn, which uses your quota.</span>}
      </div>
      {message.data && <Sent d={message.data} />}
    </form>
  );
}
