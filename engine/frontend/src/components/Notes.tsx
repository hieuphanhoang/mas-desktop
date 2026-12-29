// Notes for the agents of a project: the list that the Owner keeps, the ones that go with a request, and the pin of a comment.
import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { idempotencyKey } from "../api/client";
import { useNoteActions, useNotes } from "../api/queries";
import type { NoteKind, ProjectNote, ThreadRef } from "../api/types";
import { KINDS, OLD, age, daysSince, size, sourceLink, startOf } from "../lib/notes";
import type { Comment } from "../lib/threadSummary";
import { Button, Empty, ErrorNote, Loading, Pill, Sep, fmtTime } from "./ui";

const page = (projectId: string) => `/projects/${encodeURIComponent(projectId)}#notes`;

/** A note as it is shown everywhere: what it is, its words, how old they are and where they are from. */
function Words({ n }: { n: ProjectNote }) {
  const changed = n.updated_at !== n.created_at;
  return (
    <>
      <div className="note-item__text"><Pill tone={n.active ? "info" : "off"}>{KINDS[n.kind]}</Pill> {n.text}</div>
      <div className="muted small">
        <span title={fmtTime(n.updated_at)}>{changed ? "Changed" : n.source ? "Pinned" : "Written"} {age(n.updated_at)}</span>
        {n.source && <><Sep />from <Link to={sourceLink(n.source)}>{n.source.thread_ref.thread_id}</Link>, comment {n.source.comment} by {n.source.name}</>}
      </div>
    </>
  );
}

/** The fields of a note. `onSave` gets words that fit. */
function NoteForm({ label, start, limit, busy, error, full, onSave, onCancel, children }: {
  label: string;
  start: { kind: NoteKind; text: string };
  limit: number;
  busy: boolean;
  error: unknown;
  /** Set when the project has no place for one more note. */
  full?: string;
  onSave: (note: { kind: NoteKind; text: string }) => void;
  onCancel?: () => void;
  children?: React.ReactNode;
}) {
  const [kind, setKind] = useState(start.kind);
  const [text, setText] = useState(start.text);
  const length = size(text.trim()), tooLong = length > limit;
  return (
    <form className="form" aria-label={label} onSubmit={(e) => { e.preventDefault(); if (!tooLong && !full) onSave({ kind, text: text.trim() }); }}>
      <label className="field field--inline"><span>Kind</span>
        <select value={kind} onChange={(e) => setKind(e.target.value as NoteKind)}>
          {(Object.keys(KINDS) as NoteKind[]).map((k) => <option key={k} value={k}>{KINDS[k]}</option>)}
        </select>
      </label>
      <label className="field"><span>What the agents should know</span>
        <textarea rows={4} value={text} required disabled={busy} onChange={(e) => setText(e.target.value)} />
      </label>
      <div className={`small ${tooLong ? "note note--bad" : "muted"}`}>{length} of {limit} characters{tooLong && ". Shorten it: every run gets these words."}</div>
      {children}
      {full && <div className="note note--warn small">{full}</div>}
      <ErrorNote error={error} />
      <div className="row">
        <Button variant="primary" disabled={busy || !length || tooLong || !!full}>{label}</Button>
        {onCancel && <Button type="button" onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  );
}

const full = (count: number, most: number) => (count >= most ? `This project has ${count} of ${most} notes. Remove one first.` : undefined);

/** The notes of a project on its page. */
export function NotesPanel({ projectId }: { projectId: string }) {
  const q = useNotes(projectId);
  const { add, change, remove } = useNoteActions(projectId);
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<{ id: string; what: "edit" | "remove" } | null>(null);
  const [gone, setGone] = useState<"changed" | "removed" | null>(null);
  const { hash } = useLocation();
  const ready = !!q.data;
  useEffect(() => { if (ready && hash === "#notes") document.getElementById("notes")?.scrollIntoView?.(); }, [ready, hash]);
  if (!q.data) return q.error ? <ErrorNote error={q.error} /> : <Loading />;
  const { items, max_notes: most, max_characters: limit } = q.data;
  const start = (next: typeof open) => { add.reset(); change.reset(); remove.reset(); setAdding(false); setOpen(next); };
  const forget = (what: "changed" | "removed") => ({ onSuccess: () => { setOpen(null); setGone(what); } });
  const active = (n: ProjectNote) => (change.isPending && change.variables.note === n.note_id ? change.variables.active : n.active);
  return (
    <div className="form">
      <div className="muted small">
        Every run of every agent in this project gets these notes beside your request. A wrong note is repeated in each run, so keep them few, short and up to date. Chats do not get them.
      </div>
      {!items.length && <Empty>No notes yet. Write one here, or pin a comment in <Link to={`/threads/${encodeURIComponent(projectId)}`}>Threads</Link>.</Empty>}
      {items.length > 0 && (
        <ul className="note-list" aria-label="Notes for agents">
          {items.map((n) => (
            <li key={n.note_id} className={`note-item ${n.active ? "" : "note-item--off"}`}>
              {open?.id === n.note_id && open.what === "edit" ? (
                <NoteForm label="Save note" start={n} limit={limit} busy={change.isPending} error={change.error} onCancel={() => start(null)}
                  onSave={(v) => change.mutate({ note: n.note_id, ...v, active: n.active, key: idempotencyKey() }, v.text === n.text && v.kind === n.kind ? { onSuccess: () => setOpen(null) } : forget("changed"))} />
              ) : (
                <>
                  <Words n={n} />
                  <div className="row small">
                    <label className="check"><input type="checkbox" checked={active(n)} disabled={change.isPending}
                      onChange={(e) => { start(null); change.mutate({ note: n.note_id, kind: n.kind, text: n.text, active: e.target.checked, key: idempotencyKey() }, e.target.checked ? undefined : forget("removed")); }} /><span>Agents get it</span></label>
                    <button type="button" className="linklike" onClick={() => start({ id: n.note_id, what: "edit" })}>Edit</button>
                    <button type="button" className="linklike" onClick={() => start({ id: n.note_id, what: "remove" })}>Remove</button>
                    {n.active && daysSince(n.updated_at) >= OLD && <Pill tone="warn">old: is it still right?</Pill>}
                  </div>
                  {open?.id === n.note_id && open.what === "remove" && (
                    <div className="row small">
                      <span>Remove this note?</span>
                      <Button type="button" variant="danger" disabled={remove.isPending} onClick={() => remove.mutate({ note: n.note_id, key: idempotencyKey() }, forget("removed"))}>Remove note</Button>
                      <Button type="button" onClick={() => start(null)}>Keep it</Button>
                    </div>
                  )}
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {!open && <ErrorNote error={change.error} />}
      <ErrorNote error={remove.error} />
      {gone && (
        <div className="note small" role="status">
          {gone === "changed" ? "Changed. The next run gets the new words." : "The next run does not get this note."} An agent that goes on with its session may still remember the old words from
          earlier. Every run tells it that only the notes on this list count.
        </div>
      )}
      {adding ? (
        <NoteForm label="Add note" start={{ kind: "note", text: "" }} limit={limit} busy={add.isPending} error={add.error} full={full(items.length, most)}
          onCancel={() => setAdding(false)} onSave={(v) => add.mutate({ ...v, key: idempotencyKey() }, { onSuccess: () => setAdding(false) })} />
      ) : (
        <div className="row">
          <Button type="button" disabled={items.length >= most} onClick={() => { start(null); setAdding(true); }}>Write a note</Button>
          <span className="muted small">{items.length} of {most} notes, each up to {limit} characters</span>
        </div>
      )}
    </div>
  );
}

/** What an agent gets besides the words of a request. The Owner sees it before sending. */
export function RunNotes({ projectId, byHand }: { projectId: string; /** MAS does not start this agent. */ byHand?: string }) {
  const q = useNotes(projectId);
  if (!q.data) return q.error ? <ErrorNote error={q.error} /> : null;
  const notes = q.data.items.filter((n) => n.active);
  if (!notes.length) return <div className="muted small">No project notes go with it. <Link to={page(projectId)}>Notes of this project</Link></div>;
  return (
    <section className="run-notes" aria-label="Project notes that go with it">
      <div className="small">
        <strong>{notes.length === 1 ? "1 project note goes" : `${notes.length} project notes go`} with it</strong>, apart from your words. <Link to={page(projectId)}>Change them</Link>
      </div>
      {byHand && <div className="note note--warn small">MAS does not start {byHand}, so pass these notes on by hand, too.</div>}
      <ul className="note-list">{notes.map((n) => <li key={n.note_id} className="note-item"><Words n={n} /></li>)}</ul>
    </section>
  );
}

/** The words that the Owner marked in this element, if any. */
function marked(element: Element | null | undefined): string {
  const s = window.getSelection();
  return s && !s.isCollapsed && element?.contains(s.anchorNode) && element.contains(s.focusNode) ? s.toString().trim() : "";
}

/** A comment that can be made a note. Only the words that the Owner saves are kept, with a link to the comment. */
export function PinComment({ r, comment, children }: { r: ThreadRef; comment: Comment; children: React.ReactNode }) {
  const q = useNotes(r.project_id);
  const { add } = useNoteActions(r.project_id);
  /** What the form starts with; null while it is closed. */
  const [start, setStart] = useState<{ text: string; part: "marked" | "start" | null } | null>(null);
  if (!q.data) return children;
  const { items, max_notes: most, max_characters: limit } = q.data;
  const same = items.filter(({ source: s }) => s && s.comment === comment.n && s.thread_ref.log_id === r.log_id && s.thread_ref.thread_id === r.thread_id);
  const open = (button: HTMLElement) => {
    add.reset();
    const words = marked(button.closest(".comment")), whole = comment.body.trim(), text = words || startOf(whole, limit);
    setStart({ text, part: words ? "marked" : text === whole ? null : "start" });
  };
  return (
    <>
      {!start && (
        <div className="row small comment__pin">
          {same.length > 0 && <Link to={page(r.project_id)}>Pinned as {same.map((n) => KINDS[n.kind].toLowerCase()).join(", ")}</Link>}
          <Button type="button" variant="ghost" aria-label={`Pin comment ${comment.n} by ${comment.name}`} title="Make it a note that every agent of this project gets" onClick={(e) => open(e.currentTarget)}>Pin</Button>
        </div>
      )}
      {children}
      {start && (
        <div className="panel comment__note">
          <NoteForm label="Pin note" start={{ kind: "decision", text: start.text }} limit={limit} busy={add.isPending} error={add.error} full={full(items.length, most)} onCancel={() => setStart(null)}
            onSave={(v) => add.mutate({ ...v, source: { log_id: r.log_id, thread_id: r.thread_id, comment: comment.n }, key: idempotencyKey() }, { onSuccess: () => setStart(null) })}>
            <div className="muted small">
              {start.part === "start" && "The comment is longer, so this is only its start. To take other words, cancel, mark them in the comment and press Pin again. "}
              Every run of every agent in this project gets these words from now on. The comment itself stays as it is.
            </div>
          </NoteForm>
        </div>
      )}
    </>
  );
}
