import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ApiError, get, idempotencyKey } from "../api/client";
import {
  setAgentConnection, useAgentAction, useApplyProject, useCapabilities, useChooseLead, useConnections, useCreateProject, useInspectFolder, usePreviewProject, useSuggestRoster,
} from "../api/queries";
import type {
  AgentConfig, Capabilities, Connection, ExistingRoster, FolderInspection, FolderPreset, Preview, ProjectConfig, ProjectList, ProjectRecord, ProjectSummary, RosterSuggestion, SuggestRosterRequest, TemplateDraft,
} from "../api/types";
import { CodexNetworkGuard } from "../components/CodexNetworkGuard";
import { RunNotes } from "../components/Notes";
import { PreviewView } from "../components/PreviewView";
import { Recommend } from "../components/Recommend";
import { Ready, SavedTeams, TemplateFit } from "../components/SavedTeams";
import { ErrorNote, Pill, Sep } from "../components/ui";
import { billing, connectionName, misfit, usesConnection } from "../lib/connections";
import { LOCAL_ROOT_RE, ROOT_HELP, hasGlob, hints as computeHints, normalize, normalizeRoot, projectIdProblem, textToPathRefs, withHarness } from "../lib/projectConfig";
import {
  canLead, connectionOf, connectionsToSave, draftFromPreset, isPlain, joinProject, leadAgent, loadLaunch, needsNewPreview, newLaunch, outcome, sameFolder, saveLaunch, type Launch,
} from "../lib/quickTask";
import { reviews, teamAdvice, workOf, type Work } from "../lib/recommend";
import { place } from "../lib/templates";
import { byHand } from "../lib/wake";
import { DeliveryState } from "./AgentsPage";

const localTimezone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

/** Folder -> preset -> optional first task -> launch. Presets are deterministic; a model is asked only
 *  through the consent-gated SuggestPanel. */
export function QuickTaskPage() {
  const [launch, setLaunch] = useState<Launch | null>(loadLaunch);
  const current = useRef(launch);
  const [inspection, setInspection] = useState<FolderInspection | null>(null);
  const [suggestion, setSuggestion] = useState<RosterSuggestion | null>(null);
  const [presetId, setPresetId] = useState<string | null>(null);
  /** Counts preset choices, so the team form starts over even when the same preset id is chosen again. */
  const [pick, setPick] = useState(0);
  const [draft, setDraft] = useState<ProjectConfig | null>(launch?.config ?? null);
  const [task, setTask] = useState(launch?.task ?? "");
  const [leadId, setLeadId] = useState(launch?.leadId);
  /** The saved team in use, fitted to this folder. */
  const [saved, setSaved] = useState<TemplateDraft | null>(null);
  /** The connections that the Owner chose, by agent. */
  const [paying, setPaying] = useState(launch?.connections ?? {});
  const choices = useRef(0);
  const create = useCreateProject();
  const connections = useConnections();
  /** The project of this folder, if it is one already. */
  const [known, setKnown] = useState<Known | null>(null);
  const opened = known?.plain;
  const lookUp = async (root: string) => setKnown(await findProject(root));
  // Back from a launch after a reload.
  useEffect(() => { if (launch?.joins && !launch.projectId) void lookUp(launch.config.project.root); }, []);

  const put = (l: Launch | null) => { current.current = l; saveLaunch(l); setLaunch(l); };
  const update = (patch: Partial<Launch>) => { if (current.current) put({ ...current.current, ...patch }); };

  const register = async () => {
    const l = current.current;
    if (!l) return;
    try {
      const r = await create.mutateAsync({ config: l.config, key: l.registerKey, etag: l.joins ? l.etag : undefined });
      update({ projectId: r.config.project.id, etag: r.etag });
    } catch (e) {
      if (outcome(e) !== "unanswered") update({ registerKey: idempotencyKey() });
      if (e instanceof ApiError && e.code === "revision_conflict") void lookUp(l.config.project.root); // somebody changed the project meanwhile
    }
  };
  const forgetFolder = () => { setInspection(null); setSuggestion(null); setPresetId(null); setDraft(null); setSaved(null); setPaying({}); setKnown(null); };
  const restart = () => { put(null); create.reset(); forgetFolder(); setTask(""); };

  if (launch) {
    const changed = create.error instanceof ApiError && create.error.code === "revision_conflict";
    return (
      <section className="quick">
        <h1 className="h1">Quick Task <span className="muted">({launch.config.project.id})</span></h1>
        <p className="muted small"><code>{launch.config.project.root}</code><Sep />{launch.config.agents.map((a) => `${a.name} (${a.harness}, ${a.permission_profile})`).join(", ")}</p>
        <ol className="steps">
          <Step n={1} title="Register" state={launch.projectId ? "done" : create.isPending ? "working" : "waiting"}>
            {launch.projectId ? <span className="muted small">Registered as <Link to={`/projects/${launch.projectId}`}>{launch.projectId}</Link>.</span> : (
              <>
                <span className="muted small">{launch.joins ? "Gives the team to the project of this folder." : "Stores a draft in the service."} No project file is written.</span>
                <ErrorNote error={create.error} />
                {create.error instanceof ApiError && create.error.code === "project_exists" && (
                  <div className="note note--warn small">This id or folder is already registered. Open it from <Link to="/projects">Projects</Link>, or go back and change the id or folder.</div>
                )}
                {changed && <div className="note note--warn small">This project was changed in the meantime. Go back, check the team and start again.</div>}
                <div className="row">
                  {!changed && <button type="button" className="btn btn--primary" disabled={create.isPending} onClick={() => void register()}>{create.error ? "Retry registration" : "Register"}</button>}
                  <button type="button" className="btn" disabled={create.isPending} onClick={() => { create.reset(); put(null); }}>Back to edit</button>
                </div>
              </>
            )}
          </Step>
          {launch.projectId
            ? <RegisteredSteps key={launch.projectId} projectId={launch.projectId} launch={launch} update={update} onRestart={restart} />
            : <><Step n={2} title="Preview files" state="waiting" /><Step n={3} title="Apply" state="waiting" /><Step n={4} title="First task" state="waiting" /></>}
        </ol>
      </section>
    );
  }

  const choose = (p: { id: string; config: ProjectConfig }, from: FolderInspection, template: TemplateDraft | null = null) => {
    choices.current++;
    setPresetId(p.id);
    setSaved(template);
    setPaying({});
    setLeadId(template?.template.lead_agent_id ?? undefined);
    setPick((n) => n + 1);
    // From the current draft: a suggestion arrives long after the click that asked for it.
    setDraft((d) => {
      const team = draftFromPreset(p, d
        ? { id: d.project.id, name: d.project.name, timezone: d.project.timezone }
        : opened ? opened.config.project : { id: from.suggested_id, name: from.suggested_name, timezone: localTimezone() });
      return opened ? joinProject(team, opened.config) : team;
    });
  };
  const presets = [...(inspection?.presets ?? []), ...(suggestion ? [suggestion.preset] : [])];
  const pays = (a: AgentConfig) => connectionOf(a, paying, saved, connections.data);
  const start = () => {
    if (!draft) return;
    create.reset();
    const config = normalize(draft), joins = !!opened;
    put(newLaunch(config, task, { leadId: leadAgent(config, leadId)?.id, connections: connectionsToSave(config, (a) => pays(a).id, joins), joins, etag: opened?.etag }));
    void register();
  };

  return (
    <section className="quick">
      <div className="row row--between">
        <h1 className="h1">Quick Task</h1>
        <Link className="btn" to="/projects">Cancel</Link>
      </div>
      <p className="muted">Pick a folder and a team, then launch. The presets come from the folder's layout, the saved teams from your projects. No model is called unless you ask for a suggestion or send a task.</p>

      <h2 className="h2">1. Folder</h2>
      <InspectForm initialRoot={draft?.project.root ?? ""} onReset={forgetFolder} onResult={async (i) => { await lookUp(i.root); setInspection(i); }} />
      {inspection && <InspectionView i={inspection} known={known} />}

      {(inspection || draft) && (
        <>
          <h2 className="h2">2. Team</h2>
          {inspection && presets.length === 0 && <div className="note note--warn">No preset fits this folder. <Link to="/projects/new">Register the project</Link> and configure it by hand.</div>}
          {inspection && (
              <div className="presets" role="group" aria-label="Presets">
                {presets.map((p) => (
                  <button key={p.id} type="button" className={`preset ${presetId === p.id ? "preset--on" : ""}`} aria-pressed={presetId === p.id} onClick={() => choose(p, inspection)}>
                    <strong>{p.label}</strong>
                    <span className="muted small">{p.description === suggestion?.rationale ? "Drafted for your task. The rationale is below." : p.description}</span>
                    <span className="badges">{p.config.agents.map((a) => <span key={a.id} className="badge">{a.name}: {a.harness}</span>)}</span>
                  </button>
                ))}
                <SavedTeams key={inspection.root} root={inspection.root} chosen={saved && presetId}
                  onStart={() => { const mine = ++choices.current; return () => choices.current === mine; }}
                  onChosen={(d) => choose({ id: d.template.template_id, config: d.config }, inspection, d)} />
              </div>
            )}
          {inspection && (
            <SuggestPanel root={inspection.root} task={task} setTask={setTask}
              onResult={(s) => { setSuggestion(s); choose(s.preset, inspection); }} />
          )}
          {suggestion && <SuggestionView s={suggestion} />}
        </>
      )}
      {draft && (
        <Configure key={pick} draft={draft} setDraft={setDraft} entries={inspection?.top_level_entries ?? []} saved={saved} fixed={opened?.config.project.id}
          connections={connections.data} pays={pays} onPays={(id, connection) => setPaying({ ...paying, [id]: connection })} presets={presets}
          warnings={saved?.warnings ?? inspection?.presets.find((p) => p.id === presetId)?.warnings ?? []} task={task} setTask={setTask} leadId={leadId} setLeadId={setLeadId} onStart={start} />
      )}
    </section>
  );
}

// ---- stage 1: folder -----------------------------------------------------------------------

interface Known { project: ProjectSummary; /** Set when it is no more than an opened folder, so that it can get a team here. */ plain?: ProjectRecord & { etag: string } }

/** A folder that was opened in the Workspace is a project already. When MAS cannot look, the registration says it later. */
async function findProject(root: string): Promise<Known | null> {
  try {
    const project = (await get<ProjectList>("/projects?limit=100")).data.items.find((x) => sameFolder(x.root, root));
    if (!project) return null;
    const { data, etag } = await get<ProjectRecord>(`/projects/${encodeURIComponent(project.project_id)}`);
    return { project, plain: isPlain(data.config) ? { ...data, etag: etag ?? `"${data.revision}"` } : undefined };
  } catch { return null; }
}

function InspectForm({ initialRoot, onReset, onResult }: { initialRoot: string; onReset: () => void; onResult: (i: FolderInspection) => Promise<void> }) {
  const inspect = useInspectFolder();
  const [busy, setBusy] = useState(false);
  const [root, setRoot] = useState(initialRoot);
  const [key, setKey] = useState(() => idempotencyKey());
  const [invalid, setInvalid] = useState(false);
  const edit = (v: string) => { setRoot(v); setInvalid(false); setKey(idempotencyKey()); inspect.reset(); onReset(); };
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const path = normalizeRoot(root);
    if (!LOCAL_ROOT_RE.test(path)) { setInvalid(true); return; }
    onReset();
    setBusy(true); // until the folder is known in full: a team that is chosen earlier would miss the project's own settings
    try {
      await onResult(await inspect.mutateAsync({ root: path, key }));
      setKey(idempotencyKey()); // the next click asks for a new snapshot
    } catch (err) {
      if (outcome(err) !== "unanswered") setKey(idempotencyKey());
    } finally { setBusy(false); }
  };
  return (
    <form className="form" onSubmit={submit}>
      <label className="field"><span>Root folder</span>
        <input name="root-folder" value={root} onChange={(e) => edit(e.target.value)} disabled={busy} required placeholder="D:/projects/app or /home/me/app" />
      </label>
      {invalid && <div className="note note--bad small" role="alert">{ROOT_HELP}</div>}
      <ErrorNote error={inspect.error} />
      <div className="row">
        <button className="btn btn--primary" disabled={busy}>{busy ? "Inspecting..." : "Inspect folder"}</button>
        <span className="muted small">Reads the top level only. Nothing is registered or written.</span>
      </div>
    </form>
  );
}

function InspectionView({ i, known }: { i: FolderInspection; known: Known | null }) {
  return (
    <div className="panel form">
      <div><strong>{i.suggested_name}</strong> <code>{i.root}</code> {i.has_handoff && <Pill tone="info">has .handoff</Pill>}</div>
      {known && (known.plain
        ? <div className="note small" role="status">This folder is already the project <Link to={`/projects/${known.project.project_id}`}>{known.project.name}</Link>, which has no team yet. The team that you choose here is added to it.</div>
        : <div className="note note--warn small" role="status">This folder already belongs to the project <Link to={`/projects/${known.project.project_id}`}>{known.project.name}</Link>, which is set up. Change its team on its page.</div>)}
      {i.top_level_entries.length === 0
        ? <div className="muted small">The folder has no working entries yet.</div>
        : <div className="badges" role="group" aria-label="Top-level entries">{i.top_level_entries.map((e) => <span key={e} className={`badge ${hasGlob(e) ? "badge--warn" : ""}`}>{e}</span>)}</div>}
      {i.warnings.length > 0 && <ul className="note note--warn small" aria-label="Folder warnings">{i.warnings.map((w, n) => <li key={n}>{w}</li>)}</ul>}
      {i.existing_roster && <RosterBanner r={i.existing_roster} />}
    </div>
  );
}

function RosterBanner({ r }: { r: ExistingRoster }) {
  const columns = [...new Set(r.members.flatMap((m) => Object.keys(m)))];
  return (
    <div className="note small" role="status">
      <strong>Existing ROSTER.md found - partial draft.</strong> Its members are shown for reference and are not copied into the presets.
      Match names and ownership below; the preview will ask before MAS manages the file. Invocation mode: {r.invocation_mode ?? "not set"}.
      {r.members.length > 0 && (
        <details>
          <summary>{r.members.length} listed member(s)</summary>
          <div className="matrix-wrap">
            <table className="table">
              <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
              <tbody>{r.members.map((m, n) => <tr key={n}>{columns.map((c) => <td key={c}>{m[c] ?? ""}</td>)}</tr>)}</tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}

// ---- stage 2, optional: ask a model for the team ---------------------------------------------

const MAX_SUGGEST_TASK = 4000; // contract: SuggestRosterRequest.task

/** Sends nothing until the Owner has seen what leaves this computer and ticked the box. */
function SuggestPanel({ root, task, setTask, onResult }: { root: string; task: string; setTask: (t: string) => void; onResult: (s: RosterSuggestion) => void }) {
  const suggest = useSuggestRoster();
  const [model, setModel] = useState("");
  const [consent, setConsent] = useState(false);
  /** The request without a verdict yet: repeating exactly this one keeps its key, so it costs no second turn. */
  const attempt = useRef<{ sent: string; key: string } | null>(null);
  const text = task.trim();
  const override = model.trim();
  const tooLong = text.length > MAX_SUGGEST_TASK;
  const ask = () => {
    const body: SuggestRosterRequest = { root, task: text, consent, harness: "claude", ...(override ? { model: override } : {}) };
    const sent = JSON.stringify(body);
    if (attempt.current?.sent !== sent) attempt.current = { sent, key: idempotencyKey() };
    // These callbacks are dropped when the folder changes or the launch starts, so a late answer changes nothing.
    suggest.mutate({ body, key: attempt.current.key }, {
      onSuccess: (s) => { attempt.current = null; setConsent(false); onResult(s); }, // consent covers one turn
      onError: (e) => { if (outcome(e) !== "unanswered") attempt.current = null; },
    });
  };
  return (
    <details className="panel suggest">
      <summary><strong>Suggest with AI (1 turn)</strong> <span className="muted small">Optional. Drafts a team for your task; you review it before anything is registered.</span></summary>
      <div className="form">
        <label className="field"><span>Task description</span>
          <textarea name="suggest-task" rows={3} value={task} disabled={suggest.isPending} onChange={(e) => setTask(e.target.value)} placeholder="What should the team do?" />
        </label>
        <div className="muted small">This is the same text as the first task in step 3. Clear it there if the team should not get it.</div>
        {tooLong && <div className="note note--bad small">A suggestion takes at most {MAX_SUGGEST_TASK} characters; this task has {text.length}.</div>}
        <label className="field"><span>Suggestion model (optional)</span>
          <input name="suggest-model" value={model} disabled={suggest.isPending} onChange={(e) => setModel(e.target.value)} placeholder="Leave empty for the MAS default" />
        </label>
        <div className="note note--warn small" role="group" aria-label="What is sent">
          <div>One turn through <strong>Claude Code</strong> (<code>claude</code>), model <strong>{override || "MAS default for claude"}</strong>. It uses your quota.</div>
          <ul>
            <li><strong>Sent:</strong> the task description and up to 200 relative paths from <code>{root}</code>, at most two levels deep. File and folder names can be sensitive too.</li>
            <li><strong>Not sent:</strong> no file contents from this folder, and not its absolute path.</li>
            <li><strong>Left out of the list:</strong> <code>.git</code>, <code>.handoff</code>, <code>.agents</code>, <code>node_modules</code>, <code>.venv</code>, <code>__pycache__</code>, <code>dist</code>, <code>build</code>, links, and names with special characters.</li>
            <li>Built-in tools and MCP servers are disabled. Claude Code may add its own context, such as your global <code>CLAUDE.md</code>.</li>
          </ul>
          <label className="check">
            <input type="checkbox" name="suggest-consent" checked={consent} disabled={suggest.isPending} onChange={(e) => setConsent(e.target.checked)} />
            <span>I agree to send this data to Claude for one suggestion</span>
          </label>
        </div>
        <ErrorNote error={suggest.error} />
        {suggest.error instanceof ApiError && suggest.error.code === "adapter_disabled" && (
          <div className="muted small">Start MAS with <code>--real-adapters</code> to use suggestions. The presets work without it.</div>
        )}
        <div className="row">
          <button type="button" className="btn btn--primary" disabled={!consent || !text || tooLong || suggest.isPending} onClick={ask}>{suggest.isPending ? "Asking..." : "Suggest with AI"}</button>
          <span className="muted small">{suggest.isPending ? "This can take up to 30 seconds. The suggestion will replace the team below." : "Nothing is sent until you click."}</span>
        </div>
      </div>
    </details>
  );
}

/** Where the suggested preset came from and what was sent for it. Its warnings show here, not in the team form. */
function SuggestionView({ s }: { s: RosterSuggestion }) {
  const warnings = [...new Set([...s.warnings, ...s.preset.warnings])];
  const n = s.sent_paths.length;
  return (
    <div className="note small suggest" role="group" aria-label="AI suggestion">
      <div><strong>{s.preset.label}</strong> by <code>{s.provider}</code><Sep />model <code>{s.model}</code></div>
      <div><strong>Rationale:</strong> {s.rationale}</div>
      {warnings.length > 0 && <ul aria-label="Suggestion warnings">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      <details>
        <summary>{n} relative {n === 1 ? "path" : "paths"} {s.provider === "fake" ? "used locally" : "sent"}</summary>
        <ul className="suggest__paths" aria-label="Paths">{s.sent_paths.map((p) => <li key={p}><code>{p}</code></li>)}</ul>
      </details>
    </div>
  );
}

// ---- stages 2 and 3: team and first task -----------------------------------------------------

type Pays = ReturnType<typeof connectionOf>;

function Configure({ draft, setDraft, entries, saved, fixed, connections, pays, onPays, presets, warnings, task, setTask, leadId, setLeadId, onStart }: {
  draft: ProjectConfig;
  setDraft: (c: ProjectConfig) => void;
  entries: string[];
  saved: TemplateDraft | null;
  /** The ID of a project that exists already. It cannot change. */
  fixed: string | undefined;
  connections: Connection[] | undefined;
  pays: (a: AgentConfig) => Pays;
  onPays: (agent: string, connection: string) => void;
  presets: FolderPreset[];
  warnings: string[];
  task: string;
  setTask: (t: string) => void;
  leadId: string | undefined;
  setLeadId: (id: string) => void;
  onStart: () => void;
}) {
  const caps = useCapabilities();
  const hints = useMemo(() => computeHints(normalize(draft)), [draft]);
  const p = draft.project;
  const setProject = (patch: Partial<ProjectConfig["project"]>) => setDraft({ ...draft, project: { ...p, ...patch } });
  const setAgent = (a: AgentConfig) => setDraft({ ...draft, agents: draft.agents.map((x) => (x.id === a.id ? a : x)) });
  const main = draft.folders.find((f) => sameFolder(f.path, p.root))?.id ?? "root";
  const owned = new Set(draft.agents.flatMap((a) => a.owns.map((o) => (place(draft, o) ?? "").split("/")[0])));
  const free = entries.filter((e) => !owned.has(e) && !hasGlob(e));
  const blockers = [
    !fixed && projectIdProblem(p.id),
    !p.name.trim() && "Give the project a name.",
    !p.timezone.trim() && "Set a timezone.",
    draft.agents.some((a) => !a.name.trim() || !a.model.trim()) && "Every agent needs a name and a model.",
    draft.agents.some((a) => !a.role.trim()) && "Every agent needs a role.",
    ...draft.agents.filter((a) => !RUNNABLE.includes(a.harness)).map((a) => `Choose another type for ${a.name}. MAS cannot start ${a.harness} yet.`),
    ...draft.agents.filter(usesConnection).map((a) => {
      const { id, problem } = pays(a), c = connections?.find((x) => x.connection_id === id), wrong = c && misfit(c, a);
      return !id ? `Choose a connection for ${a.name}. ${problem}` : wrong && `${a.name}: ${wrong}.`;
    }),
    !draft.agents.some((a) => a.owns.length) && "No agent owns a path yet. Add at least one, for example src; it does not have to exist.",
  ].filter((x): x is string => !!x);
  const networked = draft.agents.filter((a) => a.harness === "codex" && a.permission_profile === "member");
  const lead = leadAgent(draft, leadId);
  const members = draft.agents.filter(canLead);
  const advice = teamAdvice(draft.agents, task, presets, !!saved);
  return (
    <>
      {saved && (
        <TemplateFit saved={saved} draft={draft} onAssign={(r) => setDraft({
          ...draft, agents: draft.agents.map((a) => (a.id === r.agent_id ? { ...a, owns: [...a.owns, { folder_id: main, path: r.path }] } : a)),
        })} />
      )}
      {warnings.length > 0 && <ul className="note note--warn small" aria-label="Preset warnings">{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
      <div className="grid2 agent-form">
        <label className="field"><span>Project id</span><input name="project-id" value={fixed ?? p.id} disabled={!!fixed} onChange={(e) => setProject({ id: e.target.value })} /></label>
        <label className="field"><span>Project name</span><input name="project-name" value={p.name} onChange={(e) => setProject({ name: e.target.value })} /></label>
        <label className="field"><span>Timezone</span><input name="project-timezone" value={p.timezone} onChange={(e) => setProject({ timezone: e.target.value })} /></label>
      </div>
      <div className="cards">
        {draft.agents.map((a) => (
          <AgentCard key={a.id} a={a} free={free} main={main} caps={caps.data} connections={connections} pays={pays(a)} onPays={(id) => onPays(a.id, id)}
            guess={reviews(a, draft.agents) ? "review" : workOf(task)} onChange={setAgent} />
        ))}
      </div>
      <p className="muted small">Protected from every agent: {draft.guard_policy.protected_paths.map((r) => r.path).join(", ")}.</p>
      {lead && members.length > 1 && (
        <label className="field field--inline"><span>Lead: gets your requests</span>
          <select name="lead" value={lead.id} onChange={(e) => setLeadId(e.target.value)}>{members.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>
        </label>
      )}

      <h2 className="h2">3. First task (optional)</h2>
      <label className="field"><span>Message to {lead?.name ?? "the lead agent"}</span>
        <textarea name="first-task" rows={5} maxLength={65536} value={task} onChange={(e) => setTask(e.target.value)} placeholder="Leave empty to set up the team only. You confirm before it is sent." />
      </label>
      {advice && <p className="note small" role="status">{advice}</p>}

      <h2 className="h2">4. Launch</h2>
      {hints.length > 0 && (
        <div className="note note--warn small">The service will likely reject this:
          <ul>{hints.map((h, i) => <li key={i}><strong>{h.where}:</strong> {h.message}</li>)}</ul>
        </div>
      )}
      {blockers.length > 0 && <ul className="note note--bad small" aria-label="Before you launch">{blockers.map((b) => <li key={b}>{b}</li>)}</ul>}
      {networked.length > 0 && <div className="note note--bad small">Outbound network access to any host is on for: {networked.map((a) => a.name).join(", ")}.</div>}
      <div className="row">
        <button type="button" className="btn btn--primary" disabled={blockers.length > 0} onClick={onStart}>Register and preview</button>
        <span className="muted small">You review every file before it is written.</span>
      </div>
    </>
  );
}

const RUNNABLE: AgentConfig["harness"][] = ["claude", "codex", "agy", "opencode", "relay"];

function AgentCard({ a, free, main, caps, connections, pays, onPays, guess, onChange }: {
  a: AgentConfig;
  free: string[];
  /** The id of the project folder, where the free entries are. */
  main: string;
  caps: Capabilities | undefined;
  connections: Connection[] | undefined;
  pays: Pays;
  onPays: (connection: string) => void;
  /** What its part of the first task looks like. */
  guess: Work | null;
  onChange: (a: AgentConfig) => void;
}) {
  const refsOf = (text: string) => {
    const refs = textToPathRefs(text, a.cwd_folder_id);
    return refs.filter((r, i) => refs.findIndex((x) => x.folder_id === r.folder_id && x.path === r.path) === i);
  };
  const lines = (refs: AgentConfig["owns"]) => refs.map((o) => (o.folder_id === a.cwd_folder_id ? o.path : `${o.folder_id}:${o.path}`)).join("\n");
  const [typed, setTyped] = useState(() => lines(a.owns));
  // A path can also come from the list of the saved team above.
  const owns = lines(refsOf(typed)) === lines(a.owns) ? typed : lines(a.owns);
  const editOwns = (text: string) => { setTyped(text); onChange({ ...a, owns: refsOf(text) }); };
  const adapter = caps?.adapters.find((x) => x.harness === a.harness);
  const profiles = caps?.permission_profiles.filter((x) => x.harness === a.harness) ?? [];
  const profile = profiles.find((x) => x.id === a.permission_profile);
  const globs = a.owns.filter((o) => hasGlob(o.path));
  return (
    <fieldset className="card" aria-label={`Agent ${a.id}`}>
      <div className="grid2">
        <label className="field"><span>Name</span><input name={`${a.id}-name`} value={a.name} maxLength={80} onChange={(e) => onChange({ ...a, name: e.target.value })} /></label>
        <label className="field"><span>Harness</span>
          <select name={`${a.id}-harness`} value={a.harness} onChange={(e) => onChange(withHarness(a, e.target.value as AgentConfig["harness"]))}>
            {[...(RUNNABLE.includes(a.harness) ? [] : [a.harness]), ...RUNNABLE].map((h) => <option key={h} value={h}>{h}{h === "relay" ? " (you paste briefs)" : ""}</option>)}
          </select>
        </label>
      </div>
      {usesConnection(a) && <PaidBy a={a} connections={connections} pays={pays} onPays={onPays} />}
      <div className="grid2">
        <label className="field"><span>Model</span><input name={`${a.id}-model`} value={a.model} onChange={(e) => onChange({ ...a, model: e.target.value })} placeholder={a.harness === "opencode" ? "provider/model" : ""} /></label>
        {a.harness !== "relay" && <label className="field"><span>Effort</span><input name={`${a.id}-effort`} value={a.effort ?? ""} onChange={(e) => onChange({ ...a, effort: e.target.value || undefined })} placeholder="default" /></label>}
      </div>
      {usesConnection(a) && connections && (
        <Recommend guess={guess} connections={connections} agent={a} now={{ connection: pays.id, model: a.model, effort: a.effort ?? null }}
          onUse={({ connection, model, effort }) => { if (connection !== pays.id) onPays(connection); onChange({ ...a, model, effort: effort ?? undefined }); }} />
      )}
      <details open={!a.role.trim() || undefined}>
        <summary className="small">Role: {a.role.trim().length > 140 ? `${a.role.trim().slice(0, 140)}...` : a.role.trim() || "missing"}</summary>
        <label className="field"><span>What {a.name || "this agent"} does</span><textarea name={`${a.id}-role`} rows={3} maxLength={2000} value={a.role} onChange={(e) => onChange({ ...a, role: e.target.value })} /></label>
      </details>
      {adapter && adapter.availability !== "available" && adapter.availability !== "manual" && <div className="note note--warn small">{a.harness} is {adapter.availability}: {adapter.reason}</div>}
      <label className="field"><span>Owns (one path per line)</span><textarea name={`${a.id}-owns`} rows={4} value={owns} onChange={(e) => editOwns(e.target.value)} placeholder="src" /></label>
      {a.owns.length === 0 && <div className="muted small">No owned paths: {a.name || "this agent"} can read the project but not edit it.</div>}
      {globs.length > 0 && <div className="note note--warn small">Glob characters in {globs.map((o) => o.path).join(", ")} may widen the harness's edit rules.</div>}
      {free.length > 0 && (
        <div className="badges" role="group" aria-label={`Unassigned entries for ${a.name}`}>
          {free.map((e) => <button key={e} type="button" className="badge badge--add" onClick={() => editOwns([owns.trimEnd(), a.cwd_folder_id === main ? e : `${main}:${e}`].filter(Boolean).join("\n"))}>+ {e}</button>)}
        </div>
      )}
      {a.harness === "codex" ? <CodexNetworkGuard a={a} onChange={onChange} /> : a.harness !== "relay" && (
        <label className="field"><span>Permission profile</span>
          <select name={`${a.id}-permission-profile`} value={a.permission_profile} onChange={(e) => onChange({ ...a, permission_profile: e.target.value })}>
            <option value="member">member: edits owned paths, uses the log and mas call</option>
            <option value="default">default: restricted, may be unable to edit or reply</option>
          </select>
        </label>
      )}
      <details className="muted small">
        <summary>Workflow guard, not an OS sandbox</summary>
        {profile && <p>{profile.description}</p>}
        {adapter && adapter.guard_coverage.limitations.length > 0 && <ul>{adapter.guard_coverage.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>}
        {!adapter && <p>Limits for {a.harness} could not be read from the service.</p>}
      </details>
    </fieldset>
  );
}

/** What pays for an agent, and whether it is ready. An API key is never chosen by itself. */
function PaidBy({ a, connections, pays, onPays }: { a: AgentConfig; connections: Connection[] | undefined; pays: Pays; onPays: (connection: string) => void }) {
  const fits = (connections ?? []).filter((c) => c.agent_harnesses.some((h) => h === a.harness));
  const now = fits.find((c) => c.connection_id === pays.id);
  return (
    <div className="field">
      <label className="field"><span>Connection</span>
        <select name={`${a.id}-connection`} value={pays.id ?? ""} onChange={(e) => onPays(e.target.value)}>
          {!pays.id && <option value="" disabled>Choose a connection</option>}
          {pays.id && !now && <option value={pays.id}>{pays.id}</option>}
          {fits.map((c) => <option key={c.connection_id} value={c.connection_id}>{connectionName(c)}</option>)}
        </select>
      </label>
      {pays.problem && <div className="note note--bad small">{pays.problem}</div>}
      {now && <span className="muted small">{billing(now)}, <Ready id={now.connection_id} /></span>}
    </div>
  );
}

// ---- stage 4: launch -------------------------------------------------------------------------

type StepState = "waiting" | "working" | "attention" | "done";
const STEP_TONE = { waiting: "off", working: "warn", attention: "bad", done: "ok" } as const;

function Step({ n, title, state, children }: { n: number; title: string; state: StepState; children?: ReactNode }) {
  return (
    <li className="step" aria-label={`Step ${n}: ${title}`}>
      <div className="row"><strong>{n}. {title}</strong><Pill tone={STEP_TONE[state]}>{state}</Pill></div>
      {children && <div className="form">{children}</div>}
    </li>
  );
}

/** Steps 2-4. Each key stays the same until the service has given a verdict on that request. */
function RegisteredSteps({ projectId, launch, update, onRestart }: { projectId: string; launch: Launch; update: (p: Partial<Launch>) => void; onRestart: () => void }) {
  const chooseLead = useChooseLead(projectId);
  const previewReq = usePreviewProject(projectId);
  const applyReq = useApplyProject(projectId);
  const message = useAgentAction(projectId).message;
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [failure, setFailure] = useState<{ step: 2 | 3 | 4; error: unknown } | null>(null);
  const errorOf = (step: 2 | 3 | 4) => (failure?.step === step ? failure.error : null);

  const runPreview = async (adopt: boolean) => {
    const key = adopt === launch.adopt ? launch.previewKey : idempotencyKey(); // another body needs another key
    setFailure(null);
    setPreview(null);
    setPreviewing(true);
    update({ adopt, previewKey: key });
    try {
      // The Owner saw this name before the start, so another order of the team must not change it later.
      // A project that existed before may remember the lead of an earlier team.
      if (launch.leadId && !launch.leadSaved && (launch.joins || launch.config.agents.filter(canLead).length > 1)) {
        await chooseLead.mutateAsync({ agent_id: launch.leadId, key: idempotencyKey() });
        update({ leadSaved: true });
      }
      if (!launch.connectionsSaved) {
        // It may also hold a session of an agent with the same ID; this team starts anew.
        for (const [agent, connection_id] of Object.entries(launch.connections ?? {}))
          await setAgentConnection(projectId, agent, { connection_id, start_new_session: true, key: idempotencyKey() });
        update({ connectionsSaved: true });
      }
      let etag = launch.etag;
      if (!etag) {
        const r = await get<ProjectRecord>(`/projects/${encodeURIComponent(projectId)}`);
        etag = r.etag ?? `"${r.data.revision}"`;
        update({ etag });
      }
      setPreview(await previewReq.mutateAsync({ etag, key, adoptRoster: adopt }));
      update({ previewKey: idempotencyKey() });
    } catch (error) {
      if (outcome(error) !== "unanswered") update({ previewKey: idempotencyKey() });
      if (error instanceof ApiError && error.code === "revision_conflict") update({ etag: undefined });
      setFailure({ step: 2, error });
    } finally { setPreviewing(false); }
  };

  // Previewing writes nothing, so it follows registration directly. A submitted apply is reconciled instead.
  const started = useRef(false);
  useEffect(() => {
    if (started.current || launch.applied || launch.applyId) return;
    started.current = true;
    void runPreview(launch.adopt);
  }, []);

  const runApply = async () => {
    const id = launch.applyId ?? preview?.preview_id;
    if (!id || !launch.etag) return;
    setFailure(null);
    update({ applyId: id });
    try {
      await applyReq.mutateAsync({ previewId: id, etag: launch.etag, key: launch.applyKey });
      update({ applied: true, applyId: undefined });
    } catch (error) {
      if (outcome(error) !== "unanswered") update({ applyKey: idempotencyKey() });
      if (needsNewPreview(error)) { update({ applyId: undefined }); setPreview(null); }
      if (error instanceof ApiError && error.code === "revision_conflict") update({ etag: undefined });
      setFailure({ step: 3, error });
    }
  };

  const lead = leadAgent(launch.config, launch.leadId);
  const send = async () => {
    if (!lead || launch.uncertain || launch.delivery) return;
    setFailure(null);
    update({ sending: true });
    try {
      const delivery = await message.mutateAsync({ agent: lead.id, body: { text: launch.task, log_id: lead.log_ids[0] }, key: launch.messageKey });
      update({ delivery, sending: false });
    } catch (error) {
      const o = outcome(error);
      if (o === "uncertain") update({ uncertain: true, sending: false });
      if (o === "rejected") update({ sending: false, messageKey: idempotencyKey() });
      setFailure({ step: 4, error });
    }
  };

  const applying = applyReq.isPending;
  const reconcile = !!launch.applyId && !applying;
  const d = launch.delivery;
  const busy = previewing || applying || message.isPending;
  return (
    <>
      <Step n={2} title="Preview files" state={launch.applied || launch.applyId ? "done" : previewing ? "working" : errorOf(2) || (preview && !preview.can_apply) ? "attention" : preview ? "done" : "waiting"}>
        {!launch.applied && (
          <>
            <ErrorNote error={errorOf(2)} />
            {preview && (
              <PreviewView pv={preview} adopted={launch.adopt} busy={busy || reconcile} onAdopt={() => void runPreview(true)}>
                {!preview.can_apply && <span className="muted small">Resolve the conflicts, then preview again.</span>}
              </PreviewView>
            )}
            {!launch.applyId && <div className="row"><button type="button" className="btn" disabled={busy} onClick={() => void runPreview(launch.adopt)}>{previewing ? "Previewing..." : "Preview again"}</button></div>}
          </>
        )}
      </Step>

      <Step n={3} title="Apply" state={launch.applied ? "done" : applying ? "working" : reconcile || errorOf(3) ? "attention" : "waiting"}>
        {launch.applied ? <span className="muted small">Files written. No agent has been started.</span> : (
          <>
            <ErrorNote error={errorOf(3)} />
            {reconcile ? (
              <>
                <div className="note note--warn small">The apply was submitted but not confirmed; some files may already be written. Reconciling finishes the same preview (<code>{launch.applyId}</code>) without writing anything twice.</div>
                <div className="row"><button type="button" className="btn btn--primary" onClick={() => void runApply()}>Retry / Reconcile Apply</button></div>
              </>
            ) : (
              <div className="row"><button type="button" className="btn btn--primary" disabled={!preview?.can_apply || !launch.etag || busy} onClick={() => void runApply()}>Apply these files</button></div>
            )}
          </>
        )}
      </Step>

      <Step n={4} title="First task" state={d ? "done" : launch.uncertain ? "attention" : message.isPending ? "working" : errorOf(4) || launch.sending ? "attention" : "waiting"}>
        {d ? (
          <div className="note note--ok">
            <div className="row">Written to the log for {lead?.name}. Delivery receipt: <DeliveryState d={d} /></div>
            {d.reason && <div className="muted small">{d.reason}</div>}
            {d.thread_ref && <Link to={`/threads/${d.thread_ref.project_id}/${d.thread_ref.log_id}/${d.thread_ref.thread_id}`}>Open {d.thread_ref.thread_id}</Link>}
          </div>
        ) : launch.uncertain ? (
          <>
            <ErrorNote error={errorOf(4)} />
            <div className="note note--bad">
              The service cannot tell whether your message was written, so it will not be sent again. Look in{" "}
              <Link to={`/threads/${projectId}`}>the project's threads</Link> first. If the thread is there, use Call on{" "}
              <Link to={`/agents/${projectId}`}>the agents page</Link> to point {lead?.name} at it.
            </div>
          </>
        ) : lead ? (
          <>
            <label className="field"><span>Message to {lead.name}</span>
              <textarea name="first-task" rows={4} maxLength={65536} value={launch.task} disabled={launch.sending} onChange={(e) => update({ task: e.target.value })} />
            </label>
            <RunNotes projectId={projectId} byHand={byHand(lead)} />
            <ErrorNote error={errorOf(4)} />
            {launch.sending && !message.isPending && <div className="note note--warn small">No answer arrived for this message. Checking repeats the identical request, which the service answers without writing it twice.</div>}
            <div className="row">
              <button type="button" className="btn btn--primary" disabled={!launch.applied || message.isPending || !launch.task.trim()} onClick={() => void send()}>
                {launch.sending && !message.isPending ? "Check delivery" : `Send to ${lead.name}`}
              </button>
              <span className="muted small">{lead.harness === "relay" ? "You relay this message by hand." : `Starts a ${lead.harness} turn, which uses your quota.`}</span>
            </div>
          </>
        ) : <span className="muted small">No member belongs to a log, so there is nobody to message.</span>}
      </Step>
      <li className="row">
        <Link className="btn" to={`/agents/${projectId}`}>Open agents</Link>
        <Link className="btn" to={`/projects/${projectId}`}>Open project</Link>
        <button type="button" className="btn" disabled={busy} onClick={onRestart}>Start another Quick Task</button>
        {!launch.applied && <span className="muted small">The registered draft stays under Projects.</span>}
      </li>
    </>
  );
}
