// A thread at a glance. Everything here is quoted from the thread, with a link to the comment it is from;
// only the Owner's own decision is kept by MAS.
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { idempotencyKey } from "../api/client";
import { useAccept, useAcceptance, useProject } from "../api/queries";
import type { ThreadRef } from "../api/types";
import { summarize, type Change, type Comment, type Quote, type Review } from "../lib/threadSummary";
import { addFolder, openTab } from "../lib/workspace";
import { Button, ErrorNote, Pill, Sep, fmtTime } from "./ui";

const MOST = 12;
type Show = (comment: number) => void;

/** Who wrote it and when, with a link to the comment. */
function From({ q, onShow }: { q: Quote; onShow: Show }) {
  return <span className="muted small"><strong>{q.name}</strong>, {q.time}<Sep /><button type="button" className="linklike" aria-label={`Show comment ${q.n} by ${q.name}`} onClick={() => onShow(q.n)}>show</button></span>;
}
const Said = ({ q, onShow }: { q: Quote; onShow: Show }) => <div><div className="quote">{q.text}</div><From q={q} onShow={onShow} /></div>;

function Target({ c, onOpen }: { c: Change; onOpen: (file: NonNullable<Change["file"]>) => void }) {
  if (c.href) return <a href={c.href} target="_blank" rel="noreferrer">{c.text}</a>;
  if (c.file) return <button type="button" className="codechip" title="Open this file in the Workspace, as it is now" onClick={() => onOpen(c.file!)}><code>{c.text}</code></button>;
  return <code>{c.text}</code>;
}

export function ThreadSummaryPanel({ r, comments, hidden, to, revision, onShow }: {
  r: ThreadRef; comments: Comment[]; hidden: number; to: string | null; revision: string; onShow: Show;
}) {
  const project = useProject(r.project_id);
  const config = project.data?.config;
  const s = useMemo(() => summarize(comments, to, config), [comments, to, config]);
  const [all, setAll] = useState(false);
  const nav = useNavigate();
  if (!s || project.isPending) return null; // without the team nobody's verdict can be judged

  const open = ({ folder_id, path }: NonNullable<Change["file"]>) => {
    const folder = config?.folders.find((f) => f.id === folder_id);
    if (!folder) return;
    addFolder({ project_id: r.project_id, folder_id, root: folder.path });
    openTab({ project_id: r.project_id, folder_id, path });
    nav("/workspace");
  };
  const shown = all ? s.changes : s.changes.slice(0, MOST);

  return (
    <section className="panel" aria-label="Summary">
      <h2 className="h2">Summary</h2>
      {hidden > 0 && <div className="muted small">{hidden === 1 ? "One signed comment is" : `${hidden} signed comments are`} inside a code block of another comment and not counted here.</div>}
      <dl className="facts facts--wide">
        <dt>Request</dt><dd><Said q={s.request} onShow={onShow} /></dd>
        <dt>Latest reply</dt><dd>{s.reply ? <Said q={s.reply} onShow={onShow} /> : <span className="muted">No reply yet.</span>}</dd>
        <dt>Linked changes</dt>
        <dd>
          {!shown.length && <span className="muted">No file, commit or pull request was named.</span>}
          {shown.map((c, i) => <div key={i}><Target c={c} onOpen={open} /> <From q={c} onShow={onShow} /></div>)}
          {s.changes.length > shown.length && <Button type="button" onClick={() => setAll(true)}>Show {s.changes.length - shown.length} more</Button>}
          {shown.length > 0 && <div className="muted small">Named by the agents. MAS does not check who changed them.</div>}
        </dd>
        <dt>Tests</dt>
        <dd>
          {!s.evidence.length && <strong>No test evidence</strong>}
          {s.evidence.map((c, i) => (
            <div key={i}>{c.file || c.href ? <>Linked: <Target c={c} onOpen={open} /></> : <>Pasted output: <code>{c.text}</code></>} <From q={c} onShow={onShow} /></div>
          ))}
          {s.evidenceLater && <div className="muted small">{s.evidenceLater} wrote again after this output.</div>}
          {s.claims.map((c, i) => <div key={i}>Reported by {c.name}: <q>{c.text}</q> <From q={c} onShow={onShow} /></div>)}
        </dd>
        <dt>Review</dt>
        <dd>
          {!s.reviews.length && <strong>Not reviewed</strong>}
          {s.reviews.map((v) => <Verdict key={v.n} v={v} onShow={onShow} />)}
        </dd>
        <dt>Your decision</dt>
        <dd>
          {s.owner && <div>You wrote: <q>{s.owner.text}</q> <From q={s.owner} onShow={onShow} /></div>}
          <Decision r={r} revision={revision} answered={!!s.reply} />
        </dd>
      </dl>
    </section>
  );
}

function Verdict({ v, onShow }: { v: Review; onShow: Show }) {
  return (
    <div>
      {v.problem && <strong>No independent review</strong>}
      <div>
        {!v.problem && v.result && <><Pill tone={v.result === "approved" ? "ok" : "warn"}>{v.result === "approved" ? "approved" : "changes requested"}</Pill> </>}
        {v.problem && `Reported by ${v.name}: `}<q>{v.text}</q> <From q={v} onShow={onShow} />
      </div>
      {v.problem === "own" && <div className="muted small">{v.name} also reported work of their own in this thread, so this does not count as a review.</div>}
      {v.problem === "stranger" && <div className="muted small">MAS does not find {v.name} in the team of this project, so it cannot tell who gave this verdict.</div>}
      {v.problem === "unknown" && <div className="muted small">No other member reported this work, so MAS cannot tell whether {v.name} wrote it.</div>}
      {v.later && <div className="muted small">{v.later} wrote again after this verdict.</div>}
    </div>
  );
}

/** The Owner's own word. No reply, verdict or status of an agent sets it. */
function Decision({ r, revision, answered }: { r: ThreadRef; revision: string; answered: boolean }) {
  const q = useAcceptance(r, revision);
  const accept = useAccept(r);
  const set = (accepted: boolean) => accept.mutate({ revision, accepted, key: idempotencyKey() });
  if (!q.data) return <ErrorNote error={q.error} />;
  const { accepted_at, current } = q.data;
  return (
    <>
      <div className="row">
        {current ? <span>You accepted this result on {fmtTime(accepted_at)}.</span>
          : accepted_at ? <span>You accepted an earlier state on {fmtTime(accepted_at)}. Somebody wrote in the thread since.</span>
          : <strong>Not accepted by you</strong>}
        {current ? <Button type="button" disabled={accept.isPending} onClick={() => set(false)}>Take back</Button>
          : answered && <Button type="button" disabled={accept.isPending} title="Only MAS keeps this. It writes nothing into the thread and starts no agent." onClick={() => set(true)}>Accept the result</Button>}
      </div>
      <ErrorNote error={accept.error} />
    </>
  );
}
