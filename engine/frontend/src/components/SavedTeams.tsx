// Saved teams in Quick Task: the choice, and what is different when one is used for another folder.
import { Fragment, useState } from "react";
import { idempotencyKey } from "../api/client";
import { useConnectionStatus, useDeleteTemplate, useTemplateDraft, useTemplates } from "../api/queries";
import type { ProjectConfig, TeamTemplate, TemplateDraft } from "../api/types";
import { connectionName } from "../lib/connections";
import { isAssigned, USE, whyNot, type Assignment } from "../lib/templates";
import { Button, ErrorNote, Pill, fmtTime } from "./ui";

export function SavedTeams({ root, chosen, onStart, onChosen }: {
  root: string;
  chosen: string | null;
  /** Called on the click. Its answer says whether this is still the last choice when the draft arrives. */
  onStart: () => () => boolean;
  onChosen: (d: TemplateDraft) => void;
}) {
  const list = useTemplates();
  const fit = useTemplateDraft();
  const [removing, setRemoving] = useState<string | null>(null);
  const teams = list.data ?? [];
  const pick = (t: TeamTemplate) => {
    const last = onStart();
    fit.mutate({ id: t.template_id, root, key: idempotencyKey() }, { onSuccess: (d) => { if (last()) onChosen(d); } });
  };
  return (
    <div className="presets__saved" role="group" aria-label="Saved teams">
      {teams.map((t) => (
        <div key={t.template_id} className="saved">
          <button type="button" className={`preset ${chosen === t.template_id ? "preset--on" : ""}`} aria-pressed={chosen === t.template_id} disabled={fit.isPending} onClick={() => pick(t)}>
            <strong>{t.name}</strong>
            <span className="muted small">{fit.isPending && fit.variables?.id === t.template_id ? "Looking at the folder..." : `Your team, saved from ${t.saved_from} on ${fmtTime(t.updated_at)}.`}</span>
            <span className="badges">{t.agents.map((a) => <span key={a.id} className="badge">{a.name}: {a.harness}</span>)}</span>
          </button>
          {removing === t.template_id
            ? <Remove t={t} onDone={() => setRemoving(null)} />
            : <button type="button" className="linklike small" aria-label={`Delete ${t.name}`} onClick={() => setRemoving(t.template_id)}>delete</button>}
        </div>
      ))}
      {list.data && !teams.length && <p className="muted small">To use a team again, edit its project and choose Save as template. It then shows up here.</p>}
      {(list.error || fit.error) && <div><ErrorNote error={list.error ?? fit.error} /></div>}
    </div>
  );
}

function Remove({ t, onDone }: { t: TeamTemplate; onDone: () => void }) {
  const remove = useDeleteTemplate();
  return (
    <div className="note note--bad small" role="group" aria-label={`Delete the saved team ${t.name}`}>
      Delete this saved team? Projects that were set up with it keep their team.
      <ErrorNote error={remove.error} />
      <div className="row conn__actions">
        <Button type="button" variant="danger" disabled={remove.isPending} onClick={() => remove.mutate({ id: t.template_id, key: idempotencyKey() })}>Delete now</Button>
        <Button type="button" onClick={onDone}>Keep it</Button>
      </div>
    </div>
  );
}

/** Whether the CLI or the key of a connection can be used now. */
export function Ready({ id }: { id: string }) {
  const s = useConnectionStatus(id).data;
  return !s ? <>available</> : s.state === "ready" ? <>ready</> : <strong>not ready: {s.detail}</strong>;
}

/** What the saved team wants in this folder: every assignment and connection, and what is missing. */
export function TemplateFit({ saved, draft, onAssign }: { saved: TemplateDraft; draft: ProjectConfig; onAssign: (r: Assignment) => void }) {
  const name = (id: string) => draft.agents.find((a) => a.id === id)?.name ?? id;
  const open = saved.folders.filter((r) => r.problem && !isAssigned(draft, r)).length;
  const { root } = draft.project;
  return (
    <section className="panel form" aria-label="The saved team in this folder">
      <div className="row"><strong>{saved.template.name}</strong><span className="muted small">in <code>{root}</code></span>
        {open > 0 ? <Pill tone="warn">{open === 1 ? "1 assignment is not here" : `${open} assignments are not here`}</Pill> : <Pill tone="ok">every folder is here</Pill>}</div>
      <div className="table-scroll">
        <table className="table">
          <thead><tr><th>Agent</th><th>Saved team</th><th>This folder</th></tr></thead>
          <tbody>
            {saved.template.agents.map((a) => (
              <Fragment key={a.id}>
                {saved.folders.filter((r) => r.agent_id === a.id).map((r) => (
                  <tr key={`${r.use} ${r.path}`}>
                    <td>{name(a.id)}</td>
                    <td>{USE[r.use]} {r.path === "." ? "the project folder" : <code>{r.path}</code>}</td>
                    <td>
                      {!r.problem ? <code>{r.path === "." ? root : `${root.replace(/\/$/, "")}/${r.path}`}</code>
                        : isAssigned(draft, r) ? <>Assigned. {name(a.id)} may create it.</>
                        : <><strong>{whyNot(r, name(a.id))}</strong>{r.use === "edits" && r.problem === "missing" && <> <button type="button" className="linklike" aria-label={`Assign ${r.path} to ${name(a.id)} anyway`} onClick={() => onAssign(r)}>Assign anyway</button></>}</>}
                    </td>
                  </tr>
                ))}
                {saved.connections.filter((c) => c.agent_id === a.id).map((c) => (
                  <tr key="connection">
                    <td>{name(a.id)}</td>
                    <td>is paid by {connectionName(c.connection)}</td>
                    <td>{c.problem ? <strong>{c.problem} Choose another one below.</strong> : <Ready id={c.connection.connection_id} />}</td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Permissions start again as in every new team. Keys, sessions and conversations of the old project stay there.</p>
    </section>
  );
}
