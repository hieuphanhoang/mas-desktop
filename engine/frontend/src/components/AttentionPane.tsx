// Work that stopped: one entry in the Inbox list, and what the Owner can do about it.
import { useState } from "react";
import { Link } from "react-router-dom";
import { idempotencyKey } from "../api/client";
import { useAgentAction, useDismissAttention, useProject, useScheduleActions } from "../api/queries";
import type { AttentionItem } from "../api/types";
import { agentLink, attentionText, attentionTitle } from "../lib/attention";
import { LeadPanel, LeadRequest, Sent } from "./Lead";
import { Button, ErrorNote, Sep, fmtTime } from "./ui";

export function AttentionRow({ e }: { e: AttentionItem }) {
  return (
    <>
      <div><strong>{attentionTitle(e)}</strong></div>
      <div className="muted small">
        {e.project_name}{e.thread_ref && <><Sep /><code>{e.thread_ref.thread_id}</code></>}{e.since && <><Sep />since {fmtTime(e.since)}</>}
      </div>
    </>
  );
}

/** `now` is the entry as it is now, or undefined when there is none any more. The pane stays open even then, so that a
 *  follow-up which is being written, or was sent without an answer, is not lost. */
export function AttentionPane({ opened, now, onDismissed }: { opened: AttentionItem; now: AttentionItem | undefined; onDismissed: () => void }) {
  const [e, setLast] = useState(now ?? opened);
  const [follow, setFollow] = useState(false);
  if (now && now !== e) setLast(now);
  if (!follow && (e.kind === "missing_reply" || e.kind === "run_failed")) setFollow(true);
  const dismiss = useDismissAttention();
  const resume = useAgentAction(e.project_id).resumeQueue;
  const { run } = useScheduleActions(e.project_id);
  const schedule = `/projects/${encodeURIComponent(e.project_id)}#schedules`;
  const project = useProject(e.project_id);
  const removed = !!e.agent_id && !!project.data && !project.data.config.agents.some((a) => a.id === e.agent_id);
  const t = e.thread_ref;
  return (
    <article className="attention" aria-label={attentionTitle(e)}>
      <h1 className="h1">{attentionTitle(e)}</h1>
      {now ? <p>{attentionText(e)}</p> : <p className="note note--ok" role="status">No longer open: the problem is solved, or the work goes on.</p>}
      <dl className="facts">
        <dt>Project</dt><dd><Link to={`/projects/${e.project_id}`}>{e.project_name}</Link></dd>
        {e.agent_id && <><dt>Agent</dt><dd>{removed ? `${e.agent_name} (no longer in this team)` : <Link to={agentLink(e)}>{e.agent_name}</Link>}</dd></>}
        {t && <><dt>Thread</dt><dd><Link to={`/threads/${t.project_id}/${t.log_id}/${t.thread_id}`}>{t.thread_id}</Link>{e.thread_title && ` ${e.thread_title}`}</dd></>}
        {e.delivery_id && !(removed && e.run_id) && <><dt>Last run</dt><dd>{e.run_id ? <Link to={agentLink(e, true)}>Open the run</Link> : "it never started"}</dd></>}
        {e.since && <><dt>Since</dt><dd>{fmtTime(e.since)}</dd></>}
      </dl>
      {now && <div className="row">
        {e.kind === "queue_paused" && <Button variant="primary" disabled={resume.isPending} onClick={() => resume.mutate({ agent: e.agent_id!, key: idempotencyKey() })}>Resume queue</Button>}
        {e.kind === "queue_paused" && e.reason && <Link className="btn" to="/connections">Open Connections</Link>}
        {e.kind === "run_unknown" && <Link className="btn btn--primary" to={agentLink(e)}>Open {e.agent_name}</Link>}
        {e.kind === "run_missed" && <Button variant="primary" disabled={run.isPending} onClick={() => run.mutate(e.schedule!)}>Run it now</Button>}
        {e.kind === "run_missed" && <Link className="btn" to={schedule}>Open the schedule</Link>}
        {e.kind === "schedule_changed" && <Link className="btn btn--primary" to={schedule}>Check it</Link>}
        {e.kind === "log_unavailable" && <Link className="btn btn--primary" to={`/projects/${e.project_id}`}>Open project</Link>}
        <Button disabled={dismiss.isPending} title="Hides this entry. It solves nothing; a new problem gets a new entry."
          onClick={() => dismiss.mutate({ id: e.attention_id, key: idempotencyKey() }, { onSuccess: onDismissed })}>Dismiss</Button>
      </div>}
      <ErrorNote error={resume.error ?? run.error ?? dismiss.error} />
      {run.data?.last_run?.delivery && <Sent d={run.data.last_run.delivery} />}
      {e.kind === "lead_missing" && <LeadPanel projectId={e.project_id} />}
      {follow && (
        <section className="panel">
          <h2 className="h2">Follow up with the lead</h2>
          <LeadRequest projectId={e.project_id} start={t ? `About ${t.thread_id} (${e.agent_name}): ` : `About ${e.agent_name}: `} />
        </section>
      )}
    </article>
  );
}
