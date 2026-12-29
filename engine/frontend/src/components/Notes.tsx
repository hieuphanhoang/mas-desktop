// Notes for the agents of a project: the list that the Owner keeps, the ones that go with a request, and the pin of a comment.
import { useState } from "react";
import { Link } from "react-router-dom";
import { idempotencyKey } from "../api/client";
import { useNoteActions, useNotes } from "../api/queries";
import { threadKey, type NoteKind, type ProjectNote, type ThreadRef } from "../api/types";
import { useAnchor } from "../lib/anchor";
import { dropDraft, hasDraft, useDraft } from "../lib/draft";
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
function NoteForm({ label, start, place, limit, busy, error, full, onSave, onCancel, children }: {
  label: string;
  start: { kind: NoteKind; text: string };
  /** Where the text is kept while the Owner looks at another page. */
  place: string;
  limit: number;
  busy: boolean;
  error: unknown;
  /** Set when the project has no place for one more note. */
  full?: string;
  /** Resolves to true when the note was saved. */
  onSave: (note: { kind: NoteKind; text: string }) => Promise<boolean>;
  onCancel: () => void;
  children?: React.ReactNode;
}) {
  const [text, setText] = useDraft(place, start.text);
  const [kind, setKind] = useDraft(`${place}#kind`, start.kind);
  const drop = () => dropDraft(place, `${place}#kind`);
  const length = size(text.trim()), tooLong = length > limit;
  const save = async () => {
    if (!tooLong && !full && await onSave({ kind: kind as NoteKind, text: text.trim() })) drop();
  };
  return (
    <form className="form" aria-label={label} onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <label className="field field--inline"><span>Kind</span>
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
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
        <Button type="button" onClick={() => { drop(); onCancel(); }}>Cancel</Button>
      </div>
    </form>
  );
}

const full = (count: number, most: number) => (count >= most ? `This project has ${count} of ${most} notes. Remove one first.` : undefined);
const saved = (answer: Promise<unknown>) => answer.then(() => true, () => false); // the form shows the error

/** What a change means for the next run; null when there is nothing to know. */
type News = "Changed. The next run gets the new words." | "Changed. Agents get this note when you switch it on." | "The next run does not get this note." | null;

function NoteItem({ projectId, n, limit, onNews }: { projectId: string; n: ProjectNote; limit: number; onNews: (news: News) => void }) {
  const { change, remove } = useNoteActions(projectId);
  const place = `note/${projectId}/${n.note_id}`;
  /** The note as it was when the Owner began to edit it. */
  const [editing, setEditing] = useState<ProjectNote | null>(() => (hasDraft(place) ? n : null));
  const [asked, setAsked] = useState(false);
  const put = (v: Pick<ProjectNote, "kind" | "text" | "active">, news: News) =>
    saved(change.mutateAsync({ note: n.note_id, kind: v.kind, text: v.text, active: v.active, updated_at: n.updated_at, key: idempotencyKey() }).then(() => onNews(news)));
  const active = change.isPending ? change.variables.active : n.active;
  if (editing) {
    return (
      <NoteForm label="Save note" start={editing} place={place} limit={limit} busy={change.isPending} error={change.error} onCancel={() => { change.reset(); setEditing(null); }}
        onSave={async (v) => {
          const done = await put({ ...v, active: n.active }, v.text === n.text && v.kind === n.kind ? null : n.active ? "Changed. The next run gets the new words." : "Changed. Agents get this note when you switch it on.");
          if (done) setEditing(null);
          return done;
        }}>
        {n.updated_at !== editing.updated_at && <div className="note note--warn small">This note was changed in the meantime. It now says: <span className="note-item__text">{n.text}</span></div>}
      </NoteForm>
    );
  }
  return (
    <>
      <Words n={n} />
      <div className="row small">
        <label className="check"><input type="checkbox" checked={active} disabled={change.isPending}
          onChange={(e) => void put({ ...n, active: e.target.checked }, e.target.checked ? null : "The next run does not get this note.")} /><span>Agents get it</span></label>
        <button type="button" className="linklike" onClick={() => { change.reset(); setAsked(false); setEditing(n); }}>Edit</button>
        <button type="button" className="linklike" onClick={() => { remove.reset(); setAsked(true); }}>Remove</button>
        {n.active && daysSince(n.updated_at) >= OLD && <Pill tone="warn">old: is it still right?</Pill>}
      </div>
      {asked && (
        <div className="row small">
          <span>Remove this note?</span>
          {/* The answer comes after this row is gone, so it is told through the promise. */}
          <Button type="button" variant="danger" disabled={remove.isPending} onClick={() => void saved(remove.mutateAsync({ note: n.note_id, key: idempotencyKey() }).then(() => onNews("The next run does not get this note.")))}>Remove note</Button>
          <Button type="button" onClick={() => setAsked(false)}>Keep it</Button>
        </div>
      )}
      <ErrorNote error={change.error ?? remove.error} />
    </>
  );
}

/** The notes of a project on its page. */
export function NotesPanel({ projectId }: { projectId: string }) {
  const q = useNotes(projectId);
  const { add } = useNoteActions(projectId);
  const place = `note/${projectId}`;
  const [adding, setAdding] = useState(() => hasDraft(place));
  const [news, setNews] = useState<News>(null);
  useAnchor("notes", !!q.data);
  if (!q.data) return q.error ? <ErrorNote error={q.error} /> : <Loading />;
  const { items, max_notes: most, max_characters: limit } = q.data;
  return (
    <div className="form">
      <div className="muted small">
        Every run of every agent in this project gets these notes beside your request. A wrong note is repeated in each run, so keep them few, short and up to date. Chats do not get them.
      </div>
      {!items.length && <Empty>No notes yet. Write one here, or pin a comment in <Link to={`/threads/${encodeURIComponent(projectId)}`}>Threads</Link>.</Empty>}
      {items.length > 0 && (
        <ul className="note-list" aria-label="Notes for agents">
          {items.map((n) => <li key={n.note_id} className={`note-item ${n.active ? "" : "note-item--off"}`}><NoteItem projectId={projectId} n={n} limit={limit} onNews={setNews} /></li>)}
        </ul>
      )}
      {news && (
        <div className="note small" role="status">
          {news} An agent that goes on with its session may still remember the old words from earlier. Every run tells it that only the notes on this list count.
        </div>
      )}
      {adding ? (
        <NoteForm label="Add note" start={{ kind: "note", text: "" }} place={place} limit={limit} busy={add.isPending} error={add.error} full={full(items.length, most)}
          onCancel={() => { add.reset(); setAdding(false); }}
          onSave={async (v) => {
            const done = await saved(add.mutateAsync(v));
            if (done) { setNews(null); setAdding(false); }
            return done;
          }} />
      ) : (
        <div className="row">
          <Button type="button" disabled={items.length >= most} onClick={() => setAdding(true)}>Write a note</Button>
          <span className="muted small">{items.length} of {most} notes, each up to {limit} characters</span>
        </div>
      )}
    </div>
  );
}

/** What an agent gets besides the words of a request. The Owner sees it before sending. */
export function RunNotes({ projectId, byHand }: { projectId: string; byHand?: string }) {
  const q = useNotes(projectId);
  if (!q.data) return q.error ? <ErrorNote error={q.error} /> : null;
  return <NotesThatGo projectId={projectId} notes={q.data.items.filter((n) => n.active)} byHand={byHand} />;
}

export function NotesThatGo({ projectId, notes, byHand }: { projectId: string; notes: ProjectNote[]; /** MAS does not start this agent. */ byHand?: string }) {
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

/** The words that the Owner marked in this comment, if any. A triple click marks a paragraph and ends in the next
 *  comment, so what is outside does not count. */
function marked(comment: Element | null | undefined): string {
  const s = window.getSelection();
  if (!comment || !s?.rangeCount || s.isCollapsed) return "";
  const range = s.getRangeAt(0).cloneRange(), all = document.createRange();
  if (!range.intersectsNode(comment)) return "";
  all.selectNodeContents(comment);
  if (range.compareBoundaryPoints(Range.START_TO_START, all) < 0) range.setStart(all.startContainer, all.startOffset);
  if (range.compareBoundaryPoints(Range.END_TO_END, all) > 0) range.setEnd(all.endContainer, all.endOffset);
  s.removeAllRanges();
  s.addRange(range);
  return s.toString().trim(); // with line breaks, unlike the text of the range
}

/** A comment that can be made a note. Only the words that the Owner saves are kept, with a link to the comment. */
export function PinComment({ r, comment, children }: { r: ThreadRef; comment: Comment; children: React.ReactNode }) {
  const q = useNotes(r.project_id);
  const { add } = useNoteActions(r.project_id);
  const place = `pin/${threadKey(r)}/${comment.n}`;
  /** What the form starts with; null while it is closed. */
  const [start, setStart] = useState<{ text: string; part: "marked" | "start" | null } | null>(() => (hasDraft(place) ? { text: "", part: null } : null));
  if (!q.data) return children;
  const { items, max_notes: most, max_characters: limit } = q.data;
  const same = items.filter(({ source: s }) => s && s.comment === comment.n && s.thread_ref.log_id === r.log_id && s.thread_ref.thread_id === r.thread_id);
  const open = (button: HTMLElement) => {
    add.reset();
    const words = marked(button.closest(".comment")?.querySelector(".md")), whole = comment.body.trim(), text = words || startOf(whole, limit);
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
          <NoteForm label="Pin note" start={{ kind: "decision", text: start.text }} place={place} limit={limit} busy={add.isPending} error={add.error} full={full(items.length, most)} onCancel={() => setStart(null)}
            onSave={async (v) => {
              const done = await saved(add.mutateAsync({ ...v, source: { log_id: r.log_id, thread_id: r.thread_id, comment: comment.n } }));
              if (done) setStart(null);
              return done;
            }}>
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
