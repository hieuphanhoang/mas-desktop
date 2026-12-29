// Quick Task launch state. It is kept in this tab's sessionStorage and saved before each request, so a
// reload or a lost response resumes with the same Idempotency-Key instead of repeating a side effect.
import { ApiError, idempotencyKey } from "../api/client";
import type { AgentConfig, Connection, Delivery, FolderPreset, ProjectConfig, TemplateDraft } from "../api/types";
import { usesConnection } from "./connections";

export interface Launch {
  config: ProjectConfig;
  task: string;
  /** The agent that the Owner saw as the lead; saved in the engine once the project is registered. */
  leadId?: string;
  leadSaved?: boolean;
  /** What pays for each agent, where it is not simply the sign-in of its CLI. Saved like the lead. */
  connections?: Record<string, string>;
  connectionsSaved?: boolean;
  /** The folder is already a project, one without a team. It gets this team instead of a second registration. */
  joins?: boolean;
  registerKey: string;
  previewKey: string;
  applyKey: string;
  messageKey: string;
  /** Set once registered. */
  projectId?: string;
  /** Current revision; missing after a revision conflict, until it is read again. */
  etag?: string;
  /** The Owner asked MAS to adopt ROSTER.md. */
  adopt: boolean;
  /** Preview whose apply was submitted and not yet confirmed: only this one can be reconciled. */
  applyId?: string;
  applied: boolean;
  /** The message was submitted and its outcome is not known yet: text and key are frozen. */
  sending: boolean;
  /** The message is in a thread, or the service cannot tell whether it is: never submit it again. */
  uncertain: boolean;
  delivery?: Delivery;
}

export function newLaunch(config: ProjectConfig, task: string, more: Pick<Launch, "leadId" | "connections" | "joins" | "etag"> = {}): Launch {
  return {
    config, task, ...more, adopt: false, applied: false, sending: false, uncertain: false,
    registerKey: idempotencyKey(), previewKey: idempotencyKey(), applyKey: idempotencyKey(), messageKey: idempotencyKey(),
  };
}

const STORE = "mas.quickTask.v1";

export function saveLaunch(l: Launch | null) {
  try {
    if (l) sessionStorage.setItem(STORE, JSON.stringify(l));
    else sessionStorage.removeItem(STORE);
  } catch { /* storage blocked: the launch still works, it just cannot survive a reload */ }
}

/** Nothing is left to resume: the task was delivered, or the files are applied and no task was entered. */
const finished = (l: Launch) => !!l.delivery || (l.applied && !l.task.trim() && !l.sending && !l.uncertain);

/** An unfinished launch of this tab. A finished one is cleared, so the page starts fresh. */
export function loadLaunch(): Launch | null {
  try {
    const l = JSON.parse(sessionStorage.getItem(STORE) ?? "null") as Launch | null;
    if (!l || !finished(l)) return l;
  } catch { return null; }
  saveLaunch(null);
  return null;
}

/**
 * What a failed mutation tells us:
 *  - "unanswered": no verdict from the service (network, proxy, still in progress): repeat with the SAME key;
 *  - "uncertain":  the text is in a thread, or the service itself cannot tell: never send it again without a look;
 *  - "rejected":   a recorded refusal; the same key would only replay it, so the next try needs a new key.
 */
export function outcome(e: unknown): "unanswered" | "uncertain" | "rejected" {
  if (!(e instanceof ApiError) || !e.body) return "unanswered";
  if (["uncertain", "not_queued", "internal_error"].includes(e.code)) return "uncertain";
  if (e.code === "operation_in_progress" || e.body.retryable) return "unanswered";
  return "rejected";
}

/** Apply refusals that make the preview useless; anything else reconciles the same preview_id. */
const STALE_PREVIEW = new Set(["preview_expired", "file_conflict", "apply_conflict", "revision_conflict", "not_found"]);
export const needsNewPreview = (e: unknown) => e instanceof ApiError && STALE_PREVIEW.has(e.code);

/** An editable draft from a preset: Codex always starts without network, .git and .agents are protected. Only those of
 *  the project folder: in another folder of a saved team they could overlap what an agent may edit. */
export function draftFromPreset(preset: Pick<FolderPreset, "config">, project: Pick<ProjectConfig["project"], "id" | "name" | "timezone">): ProjectConfig {
  const c = preset.config;
  const kept = c.guard_policy.protected_paths;
  const missing = c.folders.filter((f) => sameFolder(f.path, c.project.root))
    .flatMap((f) => [".git", ".agents"].map((path) => ({ folder_id: f.id, path })))
    .filter((r) => !kept.some((k) => k.folder_id === r.folder_id && k.path === r.path));
  return {
    ...c,
    project: { ...c.project, ...project },
    agents: c.agents.map((a) => (a.harness === "codex" ? { ...a, permission_profile: "default" } : a)),
    guard_policy: { ...c.guard_policy, protected_paths: [...kept, ...missing] },
  };
}

/** A project as the Workspace makes it for an opened folder. Whatever else it had, a team would replace. */
export const isPlain = (c: ProjectConfig) =>
  !c.agents.length && !c.logs.length && !c.levels.length && !c.rituals.length && c.folders.length === 1 && c.folders[0].id === "root";
/** The team for such a project. Its own settings stay: name, limits, guard mode, protected paths and how long things are kept. */
export const joinProject = (team: ProjectConfig, known: ProjectConfig): ProjectConfig => ({
  ...team,
  project: { ...known.project, name: team.project.name, timezone: team.project.timezone },
  // Windows ignores the case of a path; the project keeps its own spelling.
  folders: team.folders.map((f) => ({ ...f, path: known.project.root + f.path.slice(team.project.root.length) })),
  call_policy: { ...known.call_policy, mode: team.call_policy.mode, allowed_edges: team.call_policy.allowed_edges },
  guard_policy: {
    ...known.guard_policy,
    protected_paths: [...known.guard_policy.protected_paths, ...team.guard_policy.protected_paths.filter((r) => !known.guard_policy.protected_paths.some((k) => k.folder_id === r.folder_id && k.path === r.path))],
  },
  retention: known.retention, adapter_options: known.adapter_options,
});

/** Windows takes D:/App and d:/app for the same folder. */
export const sameFolder = (a: string, b: string) => {
  const [x, y] = [a, b].map((s) => s.replace(/\/+$/, ""));
  return x === y || (/^[a-z]:/i.test(x) && x.toLowerCase() === y.toLowerCase());
};

/** What pays for an agent of the draft: the Owner's choice, then what a saved team prefers, then the sign-in of its CLI.
 *  Null while the preferred one cannot be used and nothing else was chosen: MAS never takes another one by itself. */
export function connectionOf(a: AgentConfig, chosen: Record<string, string>, saved: TemplateDraft | null, list: Connection[] | undefined): { id: string | null; problem: string | null } {
  const fits = (id: string) => !list || list.some((c) => c.connection_id === id && c.agent_harnesses.some((h) => h === a.harness));
  if (chosen[a.id] && fits(chosen[a.id])) return { id: chosen[a.id], problem: null };
  const wish = saved?.template.agents.find((x) => x.id === a.id)?.harness === a.harness ? saved.connections.find((c) => c.agent_id === a.id) : undefined;
  if (wish?.problem) return { id: null, problem: wish.problem };
  return { id: wish?.connection.connection_id ?? a.harness, problem: null };
}

/** The choices to save. Without one an agent uses its CLI's own sign-in, unless the project remembers something else. */
export const connectionsToSave = (c: ProjectConfig, of: (a: AgentConfig) => string | null, joins: boolean) =>
  Object.fromEntries(c.agents.filter(usesConnection).flatMap((a): [string, string][] => { const id = of(a); return id && (joins || id !== a.harness) ? [[a.id, id]] : []; }));

/** A request is written into a log, so only a member that has one can get it. */
export const canLead = (a: Pick<AgentConfig, "log_duty" | "log_ids">) => a.log_duty === "member" && a.log_ids.length > 0;

/** The first task goes to the agent the Owner chose, or to the first member with a log when none was chosen. */
export const leadAgent = (c: ProjectConfig, chosen?: string) =>
  c.agents.find((a) => a.id === chosen && canLead(a)) ?? c.agents.find(canLead);
