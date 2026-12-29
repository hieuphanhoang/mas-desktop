// Work that stopped: one entry in the Inbox list, and what the Owner can do about it.
import { Link } from "react-router-dom";
import { idempotencyKey } from "../api/client";
import { useAgentAction, useDismissAttention } from "../api/queries";
import type { AttentionItem } from "../api/types";
import { agentLink, attentionText, attentionTitle } from "../lib/attention";
import { LeadPanel, LeadRequest } from "./Lead";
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

export function AttentionPane({ e, onDismissed }: { e: AttentionItem; onDismissed: () => void }) {
  const dismiss = useDismissAttention();
  const resume = useAgentAction(e.project_id).resumeQueue;
  const t = e.thread_ref;
  return (
    <article className="attention" aria-label={attentionTitle(e)}>
      <h1 className="h1">{attentionTitle(e)}</h1>
      <p>{attentionText(e)}</p>
      <dl className="facts">
        <dt>Project</dt><dd><Link to={`/projects/${e.project_id}`}>{e.project_name}</Link></dd>
        {e.agent_id && <><dt>Agent</dt><dd><Link to={agentLink(e)}>{e.agent_name}</Link></dd></>}
        {t && <><dt>Thread</dt><dd><Link to={`/threads/${t.project_id}/${t.log_id}/${t.thread_id}`}>{t.thread_id}</Link>{e.thread_title && ` ${e.thread_title}`}</dd></>}
        {e.delivery_id && <><dt>Last run</dt><dd>{e.run_id ? <Link to={agentLink(e, true)}>Open the run</Link> : "it never started"}</dd></>}
        {e.since && <><dt>Since</dt><dd>{fmtTime(e.since)}</dd></>}
      </dl>
      <div className="row">
        {e.kind === "queue_paused" && <Button variant="primary" disabled={resume.isPending} onClick={() => resume.mutate({ agent: e.agent_id!, key: idempotencyKey() })}>Resume queue</Button>}
        {e.kind === "queue_paused" && e.reason && <Link className="btn" to="/connections">Open Connections</Link>}
        {e.kind === "run_unknown" && <Link className="btn btn--primary" to={agentLink(e)}>Open {e.agent_name}</Link>}
        {e.kind === "log_unavailable" && <Link className="btn btn--primary" to={`/projects/${e.project_id}`}>Open project</Link>}
        <Button disabled={dismiss.isPending} title="Hides this entry. It solves nothing; a new problem gets a new entry."
          onClick={() => dismiss.mutate({ id: e.attention_id, key: idempotencyKey() }, { onSuccess: onDismissed })}>Dismiss</Button>
      </div>
      <ErrorNote error={resume.error ?? dismiss.error} />
      {e.kind === "lead_missing" && <LeadPanel projectId={e.project_id} />}
      {(e.kind === "missing_reply" || e.kind === "run_failed") && (
        <section className="panel">
          <h2 className="h2">Follow up with the lead</h2>
          <LeadRequest projectId={e.project_id} start={t ? `About ${t.thread_id} (${e.agent_name}): ` : `About ${e.agent_name}: `} />
        </section>
      )}
    </article>
  );
}
