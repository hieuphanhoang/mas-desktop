// Requests that MAS sends to the lead by itself: the list on the page of a project, and the check before one is enabled.
import { useState } from "react";
import { Link } from "react-router-dom";
import { useDelivery, useProject, useScheduleActions, useSchedules } from "../api/queries";
import type { Schedule, ScheduleSetup } from "../api/types";
import { useAnchor } from "../lib/anchor";
import { connectionName, runCost } from "../lib/connections";
import { dropDraft, hasDraft, useDraft } from "../lib/draft";
import { reasonText } from "../lib/reasons";
import { DAYS, changedParts, rhythm, runText, when } from "../lib/schedules";
import { DeliveryState } from "../pages/AgentsPage";
import { NotesThatGo } from "./Notes";
import { Button, Empty, ErrorNote, Loading, Pill } from "./ui";

type Plan = Pick<Schedule, "text" | "repeats" | "weekday" | "local_time">;
const done = (answer: Promise<unknown>) => answer.then(() => true, () => false); // the page shows the error
/** Where the words, the day and the time of a form are kept while the Owner looks at another page. */
const drafts = (place: string) => [place, `${place}#day`, `${place}#time`] as const;

function ScheduleForm({ label, start, place, zone, busy, error, onSave, onCancel, children }: {
  label: string;
  start: Pick<Plan, "text" | "weekday" | "local_time">;
  place: string;
  /** The time zone of the project, once it is known. */
  zone: string | undefined;
  busy: boolean;
  error: unknown;
  /** Resolves to true when it was saved. */
  onSave: (plan: Plan) => Promise<boolean>;
  onCancel: () => void;
  children?: React.ReactNode;
}) {
  const [words, days, times] = drafts(place);
  const [text, setText] = useDraft(words, start.text);
  const [day, setDay] = useDraft(days, String(start.weekday ?? 0));
  const [time, setTime] = useDraft(times, start.local_time);
  const drop = () => dropDraft(...drafts(place));
  const save = async () => {
    const weekday = Number(day) || null;
    if (text.trim() && time && await onSave({ text, repeats: weekday ? "weekly" : "daily", weekday, local_time: time })) drop();
  };
  return (
    <form className="form" aria-label={label} onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <label className="field"><span>Request to the lead (written into a new thread each time, exactly as it is)</span>
        <textarea rows={4} maxLength={65536} required value={text} disabled={busy} onChange={(e) => setText(e.target.value)} />
      </label>
      <div className="row">
        <label className="field field--inline"><span>When</span>
          <select value={day} disabled={busy} onChange={(e) => setDay(e.target.value)}>
            <option value="0">Every day</option>
            {DAYS.map((name, i) => <option key={name} value={i + 1}>Every {name}</option>)}
          </select>
        </label>
        <label className="field field--inline"><span>At</span>
          <input type="time" required value={time} disabled={busy} onChange={(e) => setTime(e.target.value)} />
        </label>
        {zone && <span className="muted small">in the time zone of the project, {zone}</span>}
      </div>
      {children}
      <ErrorNote error={error} />
      <div className="row">
        <Button variant="primary" disabled={busy || !text.trim() || !time}>{label}</Button>
        <Button type="button" onClick={() => { drop(); onCancel(); }}>Cancel</Button>
      </div>
    </form>
  );
}

/** Everything that a run of this schedule will use. The Owner enables what is shown here, and nothing else. */
function Check({ s, setup, busy, error, onEnable, onRun, onClose }: {
  s: Schedule; setup: ScheduleSetup; busy: boolean; error: unknown; onEnable: () => void; onRun: () => void; onClose: () => void;
}) {
  const c = setup.connection;
  const team = useProject(s.project_id).data?.config.agents.length ?? 0;
  const held = s.changed.length > 0 && waits(s), once = held && s.state === "paused";
  const go = once ? "run it once or enable the schedule" : "enable it";
  return (
    <section className="panel form" aria-label="Check before you enable it">
      <dl className="facts">
        <dt>Next run</dt><dd>{when(s.next_run_at, s.time_zone)}</dd>
        <dt>Goes to</dt><dd>{setup.name ? `${setup.name}, the lead of this project` : "nobody"}</dd>
        {setup.model && <><dt>Model</dt><dd>{setup.model}{setup.effort && `, effort ${setup.effort}`} ({setup.harness})</dd></>}
        {c && <><dt>Connection</dt><dd>{connectionName(c)}. {runCost(c)}</dd></>}
      </dl>
      <NotesThatGo projectId={s.project_id} notes={setup.notes} />
      <div className="muted small">
        {team > 1 && "If the lead calls other members, they use their own models and connections. "}
        If the lead, the team, a role file, a model, a connection, the notes or the time zone changes later, MAS sends nothing until you check it again.
      </div>
      {held && <div className="note small">{s.last_run!.delivery!.agent_id === setup.agent_id ? `The request that waits goes on as soon as you ${go}.` : `The request that waits was for another lead. It is taken back when you ${go}.`}</div>}
      {setup.problem && <div className="note note--warn small">It cannot run now. {reasonText(setup.problem)}</div>}
      {!s.last_run && !setup.problem && <div className="note small">It has not run yet. You can run it once first, to see whether the answer is what you want.</div>}
      <ErrorNote error={error} />
      <div className="row">
        <Button type="button" variant="primary" disabled={busy || !!setup.problem} onClick={onEnable}>Enable</Button>
        {s.state === "paused" && <Button type="button" disabled={busy || !!setup.problem || (waits(s) && !once)} onClick={onRun}>Run once now</Button>}
        <Button type="button" onClick={onClose}>Close</Button>
      </div>
    </section>
  );
}

const waits = (s: Schedule) => s.last_run?.delivery?.state === "queued";

function LastRun({ s }: { s: Schedule }) {
  const run = s.last_run;
  const live = useDelivery(s.project_id, run?.delivery?.delivery_id);
  if (!run) return <div className="muted small">It has not run yet.</div>;
  const d = live.data ?? run.delivery, t = d?.thread_ref;
  return (
    <div className="small">
      <span className="muted">Last run: {runText(run, s.time_zone)}</span>
      {d && <> {t && <Link to={`/threads/${t.project_id}/${t.log_id}/${t.thread_id}`}>{t.thread_id}</Link>} <DeliveryState d={d} /> <span className="muted">{reasonText(d.reason)}</span></>}
    </div>
  );
}

function ScheduleItem({ s, setup }: { s: Schedule; setup: ScheduleSetup }) {
  const { change, remove, enable, pause, run } = useScheduleActions(s.project_id);
  const place = `schedule/${s.project_id}/${s.schedule_id}`;
  /** The schedule as it was when the Owner began to edit it. */
  const [editing, setEditing] = useState<Schedule | null>(() => (drafts(place).some(hasDraft) ? s : null));
  const [open, setOpen] = useState<"check" | "delete" | null>(null);
  const busy = [change, remove, enable, pause, run].some((m) => m.isPending);
  const show = (next: typeof open) => { for (const m of [enable, pause, run, remove]) m.reset(); setOpen(next); };
  if (editing) {
    return (
      <ScheduleForm label="Save changes" start={editing} place={place} zone={s.time_zone} busy={busy} error={change.error} onCancel={() => { change.reset(); setEditing(null); }}
        onSave={async (plan) => {
          const saved = await done(change.mutateAsync({ ...plan, schedule: s.schedule_id, updated_at: editing.updated_at }));
          if (saved) setEditing(null);
          return saved;
        }}>
        {s.state !== "paused" && <div className="note small">A change pauses it, so that you can check it before it is enabled again.</div>}
      </ScheduleForm>
    );
  }
  return (
    <>
      <div className="row">
        <Pill tone={s.state === "enabled" ? "ok" : s.state === "changed" ? "warn" : "off"}>{s.state === "changed" ? "waits for you" : s.state}</Pill>
        <strong>{rhythm(s)}</strong>
        {s.state === "enabled" && <span className="muted small">Next run: {when(s.next_run_at, s.time_zone)}</span>}
      </div>
      <div className="note-item__text">{s.text}</div>
      <LastRun s={s} />
      {s.state === "changed" && (
        <div className="note note--warn small" role="status">Nothing is sent, because {changedParts(s.changed)} changed since you enabled it.{waits(s) && " Its last request waits for you, too."}</div>
      )}
      {s.state === "paused" && s.changed.length > 0 && (
        <div className="note note--warn small" role="status">Its request waits for you, because {changedParts(s.changed)} changed since you started it.</div>
      )}
      {open !== "check" && (
        <div className="row small">
          {s.state !== "enabled" && <Button type="button" variant="primary" disabled={busy} onClick={() => show("check")}>Check and enable</Button>}
          {s.state === "enabled" && <Button type="button" disabled={busy || waits(s)} title={waits(s) ? "The request before it still waits" : undefined} onClick={() => run.mutate(s)}>Run now</Button>}
          {s.state !== "paused" && <Button type="button" disabled={busy} title={waits(s) ? "Its request that waits is taken back" : undefined} onClick={() => pause.mutate(s)}>Pause</Button>}
          {s.state === "paused" && s.changed.length > 0 && <Button type="button" disabled={busy} onClick={() => pause.mutate(s)}>Take it back</Button>}
          <button type="button" className="linklike" onClick={() => { change.reset(); show(null); setEditing(s); }}>Edit</button>
          <button type="button" className="linklike" onClick={() => show("delete")}>Delete</button>
        </div>
      )}
      {open === "check" && (
        <Check s={s} setup={setup} busy={busy} error={enable.error ?? run.error} onClose={() => show(null)}
          onRun={() => { enable.reset(); run.mutate(s); }}
          onEnable={() => { run.reset(); void done(enable.mutateAsync(s)).then((enabled) => { if (enabled) setOpen(null); }); }} />
      )}
      {open === "delete" && (
        <div className="row small">
          <span>Delete this schedule? The threads of its requests stay{waits(s) && ", but the request that waits is not started"}.</span>
          <Button type="button" variant="danger" disabled={busy} onClick={() => remove.mutate(s)}>Delete schedule</Button>
          <Button type="button" onClick={() => show(null)}>Keep it</Button>
        </div>
      )}
      {open !== "check" && <ErrorNote error={run.error ?? pause.error ?? remove.error} />}
    </>
  );
}

/** The scheduled requests of a project on its page. */
export function SchedulesPanel({ projectId }: { projectId: string }) {
  const q = useSchedules(projectId);
  const { add } = useScheduleActions(projectId);
  const place = `schedule/${projectId}`;
  const [adding, setAdding] = useState(() => drafts(place).some(hasDraft));
  useAnchor("schedules", !!q.data);
  if (!q.data) return q.error ? <ErrorNote error={q.error} /> : <Loading />;
  const { items, setup, time_zone: zone, max_schedules: most } = q.data;
  // What was scheduled for a team that is gone can still be paused and deleted.
  if (!setup.agent_id && !items.length) return <Empty>{reasonText(setup.problem)}</Empty>;
  return (
    <div className="form">
      <div className="muted small">
        MAS sends these requests to the lead by itself, but only while it runs. While one is enabled, closing the window leaves MAS Desktop in the tray; Quit ends it.
        A time that passes while MAS is closed or the computer sleeps is never made up for by itself: the Inbox shows it, and you decide.
      </div>
      {!items.length && !adding && <Empty>Nothing is scheduled.</Empty>}
      {items.length > 0 && (
        <ul className="note-list" aria-label="Scheduled requests">
          {items.map((s) => <li key={s.schedule_id} className="note-item"><ScheduleItem s={s} setup={setup} /></li>)}
        </ul>
      )}
      {adding ? (
        <ScheduleForm label="Save schedule" start={{ text: "", weekday: null, local_time: "09:00" }} place={place} zone={zone} busy={add.isPending} error={add.error}
          onCancel={() => { add.reset(); setAdding(false); }}
          onSave={async (plan) => {
            const saved = await done(add.mutateAsync(plan));
            if (saved) setAdding(false);
            return saved;
          }}>
          <div className="muted small">It starts paused. You check it, and can run it once, before you enable it.</div>
        </ScheduleForm>
      ) : (
        <div className="row">
          <Button type="button" disabled={items.length >= most} onClick={() => setAdding(true)}>Schedule a request</Button>
          {items.length >= most && <span className="muted small">A project holds at most {most}. Delete one first.</span>}
        </div>
      )}
    </div>
  );
}
