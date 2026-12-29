import { useMutation, useQueries, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useRef } from "react";
import { outcome } from "../lib/quickTask";
import { API_BASE, del, get, idempotencyKey, post, put } from "./client";
import type {
  AgentList,
  AgentStatus,
  AgentView,
  AttentionList,
  CallList,
  CallRequest,
  Capabilities,
  Connection,
  ConnectionList,
  ConnectionStatus,
  ConnectionTest,
  CreateConnectionRequest,
  Delivery,
  DiffTarget,
  FileContent,
  FileDocument,
  FileList,
  FileRef,
  FileRev,
  FileStates,
  FolderInspection,
  FolderRef,
  FoundFiles,
  IndexSection,
  Inbox,
  InspectFolderRequest,
  LogIndex,
  LogList,
  MessageRequest,
  NewSchedule,
  NoteKind,
  OpenedFolder,
  OpenedSignIn,
  Preview,
  PreviewRequest,
  ProjectConfig,
  ProjectLead,
  ProjectList,
  ProjectNote,
  ProjectNoteList,
  ProjectRecord,
  ReplyReceipt,
  ReplyRequest,
  RosterSuggestion,
  RunOutput,
  SaveDocumentRequest,
  SavedDocument,
  Schedule,
  ScheduleList,
  SuggestRosterRequest,
  TeamTemplate,
  TemplateDraft,
  TextEncoding,
  ThreadAcceptance,
  ThreadDocument,
  ThreadRef,
  UpdateConnectionRequest,
  UsagePeriod,
  UsageReport,
  VcsCommits,
  VcsDiff,
  VcsStatus,
} from "./types";
import { WINDOW_MS, collectRecent } from "../lib/activity";

const enc = encodeURIComponent;
const p = (id: string) => `/projects/${enc(id)}`;

export const keys = {
  capabilities: ["capabilities"] as const,
  connections: ["connections"] as const,
  connectionStatus: (id: string) => ["connection-status", id] as const,
  usage: (period: UsagePeriod) => ["usage", period] as const,
  projects: ["projects"] as const,
  templates: ["templates"] as const,
  project: (id: string) => ["project", id] as const,
  agents: (id: string) => ["agents", id] as const,
  calls: (id: string, agent?: string) => ["calls", id, agent ?? ""] as const,
  recentCalls: (id: string) => ["calls", id, "", "recent"] as const,
  logs: (id: string) => ["logs", id] as const,
  index: (id: string, log: string, section: IndexSection) => ["index", id, log, section] as const,
  thread: (r: ThreadRef) => ["thread", r.project_id, r.log_id, r.thread_id] as const,
  inbox: ["inbox"] as const,
  attention: ["attention"] as const,
  lead: (id: string) => ["lead", id] as const,
  notes: (id: string) => ["notes", id] as const,
  schedules: (id: string) => ["schedules", id] as const,
  acceptance: (r: ThreadRef) => ["acceptance", r.project_id, r.log_id, r.thread_id] as const,
  output: (id: string, run: string, offset: string) => ["output", id, run, offset] as const,
  /** Prefix of every Git and file read of one folder: invalidate it to refresh a review. */
  vcs: (id: string, folder: string) => ["vcs", id, folder] as const,
  /** Prefix of every directory level in the Workspace tree: invalidate it to refresh the tree. */
  levels: ["files", "list"] as const,
};

export const useCapabilities = () =>
  useQuery({ queryKey: keys.capabilities, queryFn: async () => (await get<Capabilities>("/capabilities")).data, staleTime: 60_000 });

export const useConnections = () =>
  useQuery({ queryKey: keys.connections, queryFn: async () => (await get<ConnectionList>("/connections")).data.items });

const connection = (id: string) => `/connections/${enc(id)}`;

/** For a sign-in the engine asks the CLI itself, which takes a second or two. */
const statusOf = (id: string) =>
  ({ queryKey: keys.connectionStatus(id), queryFn: async () => (await get<ConnectionStatus>(`${connection(id)}/status`)).data, staleTime: 60_000 });
export const useConnectionStatus = (id: string) => useQuery(statusOf(id));
export const useConnectionStatuses = (ids: string[]) => useQueries({ queries: ids.map(statusOf) });

/** What runs and answers used. It grows while agents work, so an open page asks again. */
export const useUsage = (period: UsagePeriod) =>
  useQuery({ queryKey: keys.usage(period), queryFn: async () => (await get<UsageReport>(`/usage?period=${period}`)).data, refetchInterval: 15_000 });

export const useProjects = () =>
  useQuery({ queryKey: keys.projects, queryFn: async () => (await get<ProjectList>("/projects?limit=100")).data });

export const useProject = (id: string | undefined) =>
  useQuery({
    queryKey: keys.project(id ?? ""),
    enabled: !!id,
    queryFn: async () => {
      const r = await get<ProjectRecord>(p(id!));
      return { ...r.data, etag: r.etag ?? `"${r.data.revision}"` };
    },
  });

export const useAgents = (id: string | undefined) =>
  useQuery({ queryKey: keys.agents(id ?? ""), enabled: !!id, queryFn: async () => (await get<AgentList>(`${p(id!)}/agents`)).data });

export const useCalls = (id: string | undefined, agent?: string) =>
  useQuery({
    queryKey: keys.calls(id ?? "", agent),
    enabled: !!id,
    queryFn: async () => (await get<CallList>(`${p(id!)}/calls?limit=100${agent ? `&agent_id=${enc(agent)}` : ""}`)).data,
  });

/** Every project call made in the activity window, read page by page (bounded; see collectRecent). */
export const useRecentCalls = (id: string | undefined) =>
  useQuery({
    queryKey: keys.recentCalls(id ?? ""),
    enabled: !!id,
    queryFn: () => collectRecent(
      async (cursor) => (await get<CallList>(`${p(id!)}/calls?limit=100${cursor ? `&cursor=${enc(cursor)}` : ""}`)).data,
      Date.now() - WINDOW_MS,
    ),
  });

export const useLogs = (id: string | undefined) =>
  useQuery({ queryKey: keys.logs(id ?? ""), enabled: !!id, queryFn: async () => (await get<LogList>(`${p(id!)}/logs`)).data });

export const useLogIndex = (id: string | undefined, log: string | undefined, section: IndexSection) =>
  useQuery({
    queryKey: keys.index(id ?? "", log ?? "", section),
    enabled: !!id && !!log,
    queryFn: async () => (await get<LogIndex>(`${p(id!)}/logs/${enc(log!)}/index?section=${section}&limit=100`)).data,
  });

const threadPath = (r: ThreadRef) => `${p(r.project_id)}/logs/${enc(r.log_id)}/threads/${enc(r.thread_id)}`;
/** With `live` the page follows what agents write; they do that without telling MAS. */
export const useThread = (r: ThreadRef | undefined, live = false) =>
  useQuery({
    queryKey: r ? keys.thread(r) : ["thread", "none"],
    enabled: !!r,
    queryFn: async () => (await get<ThreadDocument>(threadPath(r!))).data,
    refetchInterval: live ? 10_000 : false,
  });

/** The Owner's own decision about a thread. A new comment makes it old, so it is read again with each revision. */
export const useAcceptance = (r: ThreadRef, revision: string) =>
  useQuery({ queryKey: [...keys.acceptance(r), revision], queryFn: async () => (await get<ThreadAcceptance>(`${threadPath(r)}/acceptance`)).data });
export function useAccept(r: ThreadRef) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ key, ...body }: { revision: string; accepted: boolean; key: string }) =>
      (await put<ThreadAcceptance>(`${threadPath(r)}/acceptance`, body, { idempotencyKey: key })).data,
    onSettled: () => { void qc.invalidateQueries({ queryKey: keys.thread(r) }); void qc.invalidateQueries({ queryKey: keys.acceptance(r) }); },
  });
}

export const useInbox = () =>
  useQuery({ queryKey: keys.inbox, queryFn: async () => (await get<Inbox>("/inbox?limit=100")).data, refetchInterval: 30_000 });

/** Work of all projects that stopped without telling anybody. */
export const useAttention = () =>
  useQuery({ queryKey: keys.attention, queryFn: async () => (await get<AttentionList>("/attention?limit=100")).data, refetchInterval: 10_000 });

/** Who gets the Owner's requests in this project. */
export const useLead = (id: string | undefined) =>
  useQuery({ queryKey: keys.lead(id ?? ""), enabled: !!id, queryFn: async () => (await get<ProjectLead>(`${p(id!)}/lead`)).data });

/** What the Owner wants every agent of a project to know. */
export const useNotes = (id: string | undefined) =>
  useQuery({ queryKey: keys.notes(id ?? ""), enabled: !!id, queryFn: async () => (await get<ProjectNoteList>(`${p(id!)}/notes`)).data });

/** The requests that MAS sends by itself. That also changes without this page, so an open one asks again. */
export const useSchedules = (id: string) =>
  useQuery({ queryKey: keys.schedules(id), queryFn: async () => (await get<ScheduleList>(`${p(id)}/schedules`)).data, refetchInterval: 10_000 });

const UNDER_WAY: Delivery["state"][] = ["queued", "dispatching", "running"];
/** One request after it was sent, followed until it ends. */
export const useDelivery = (id: string, delivery: string | undefined) =>
  useQuery({
    queryKey: ["calls", id, "one", delivery ?? ""],
    enabled: !!delivery,
    queryFn: async () => (await get<Delivery>(`${p(id)}/calls/${enc(delivery!)}`)).data,
    refetchInterval: (query) => (query.state.data && !UNDER_WAY.includes(query.state.data.state) ? false : 2000),
  });

export const useRunOutput = (id: string, run: string | undefined, offset: string) =>
  useQuery({
    queryKey: keys.output(id, run ?? "", offset),
    enabled: !!run,
    queryFn: async () => (await get<RunOutput>(`${p(id)}/runs/${enc(run!)}/output?offset=${offset}&limit=100`)).data,
    // Output chunks are not in the SSE stream (contract): poll until eof, also when caught up.
    refetchInterval: (query) => (query.state.data?.eof ? false : 1500),
  });

// ---- Git and file review (Owner only) ---------------------------------------------------

/** A review must not change under the reader, and must not start from an old copy: nothing refetches
 *  by itself, and leaving a view drops it. Invalidate keys.vcs(...) to refresh. */
const REVIEW = { staleTime: Infinity, gcTime: 0, refetchOnReconnect: false, retry: false } as const;

const vcsPath = (id: string, folder: string, rest: string, query: Record<string, string | number | string[] | undefined> = {}) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) for (const x of [v].flat()) if (x !== undefined) q.append(k, String(x));
  const s = q.toString();
  return `${p(id)}/folders/${enc(folder)}/${rest}${s && `?${s}`}`;
};

export const useVcsStatus = (id: string | undefined, folder: string | undefined) =>
  useQuery({
    ...REVIEW,
    queryKey: [...keys.vcs(id ?? "", folder ?? ""), "status"],
    enabled: !!id && !!folder,
    queryFn: async () => (await get<VcsStatus>(vcsPath(id!, folder!, "vcs/status"))).data,
  });

export const useVcsDiff = (id: string | undefined, folder: string | undefined, target: DiffTarget, o: { commit?: string; path?: string; context?: number } = {}) =>
  useQuery({
    ...REVIEW,
    queryKey: [...keys.vcs(id ?? "", folder ?? ""), "diff", target, o.commit ?? "", o.path ?? "", o.context ?? 3],
    enabled: !!id && !!folder && (target !== "commit" || !!o.commit),
    queryFn: async () => (await get<VcsDiff>(vcsPath(id!, folder!, "vcs/diff", { target, commit: o.commit, path: o.path, context: o.context }))).data,
  });

export const useVcsCommits = (id: string | undefined, folder: string | undefined, limit = 20) =>
  useQuery({
    ...REVIEW,
    queryKey: [...keys.vcs(id ?? "", folder ?? ""), "commits", limit],
    enabled: !!id && !!folder,
    queryFn: async () => (await get<VcsCommits>(vcsPath(id!, folder!, "vcs/commits", { limit }))).data,
  });

export const useFileContent = (id: string | undefined, folder: string | undefined, path: string | undefined, rev: FileRev = "worktree") =>
  useQuery({
    ...REVIEW,
    queryKey: [...keys.vcs(id ?? "", folder ?? ""), "file", path ?? "", rev],
    enabled: !!id && !!folder && !!path,
    queryFn: async () => (await get<FileContent>(vcsPath(id!, folder!, "files/content", { path, rev }))).data,
  });

// ---- Workspace files (Owner only) --------------------------------------------------------

const filesPath = (r: FolderRef, rest: string, query: Parameters<typeof vcsPath>[3]) => vcsPath(r.project_id, r.folder_id, `files/${rest}`, query);

const levelsOf = (results: UseQueryResult<FileList>[]) => results.map((r) => ({ data: r.data, error: r.error }));
/** One level of each directory that is open in the tree, in the order asked. */
export const useFileLevels = (dirs: FileRef[]) =>
  useQueries({
    combine: levelsOf,
    queries: dirs.map((d) => ({
      queryKey: [...keys.levels, d.project_id, d.folder_id, d.path],
      queryFn: async () => (await get<FileList>(filesPath(d, "list", { path: d.path || undefined }))).data,
    })),
  });

/** Files of each folder whose name matches q, best first. */
export const useFindFiles = (folders: FolderRef[], q: string) =>
  useQueries({
    queries: folders.map((f) => ({
      queryKey: ["files", "find", f.project_id, f.folder_id, q],
      enabled: !!q,
      gcTime: 0,
      queryFn: async ({ signal }: { signal: AbortSignal }) => (await get<FoundFiles>(filesPath(f, "find", { q, limit: 50 }), signal)).data,
    })),
  });

/** Asks every two seconds, while the page is visible, whether open files changed on disk (50 paths at most).
 *  askedAt lets the reader drop an answer that is older than its own last save. */
export const useFileStates = (folder: FolderRef, paths: string[]) =>
  useQuery({
    queryKey: ["files", "state", folder.project_id, folder.folder_id, paths],
    queryFn: async () => {
      const askedAt = performance.now();
      return { askedAt, items: (await get<FileStates>(filesPath(folder, "state", { path: paths }))).data.items };
    },
    refetchInterval: 2000,
    refetchOnWindowFocus: "always",
    retry: false,
    gcTime: 0,
  });

export const imageUrl = (r: FileRef) => API_BASE + filesPath(r, "image", { path: r.path });

// Reading and saving are plain calls, not hooks: the text of an open file lives outside React (lib/openFile).
export const readDocument = async (r: FileRef, encoding?: TextEncoding) =>
  (await get<FileDocument>(filesPath(r, "document", { path: r.path, encoding }))).data;

export const saveDocument = async (r: FileRef, digest: string, body: SaveDocumentRequest) =>
  (await put<SavedDocument>(filesPath(r, "document", { path: r.path }), body, { ifMatch: `"${digest}"`, idempotencyKey: idempotencyKey() })).data;

// ---- mutations -------------------------------------------------------------------------

/** Shows a local folder in the Workspace; a folder no project knows yet is registered without agents. */
export function useOpenFolder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (root: string) => (await post<OpenedFolder>("/projects/open-folder", { root }, { idempotencyKey: idempotencyKey() })).data,
    onSuccess: (r) => { if (r.created) void qc.invalidateQueries({ queryKey: keys.projects }); },
  });
}

/** Another lead, team, connection or note changes what a scheduled request would meet, and can stop it until the Owner looks. */
function useSetupChanged() {
  const qc = useQueryClient();
  return () => { for (const queryKey of [["schedules"], keys.attention]) void qc.invalidateQueries({ queryKey }); };
}

/** What the pages show about connections after one changed: names, users and states. */
function useConnectionsChanged() {
  const qc = useQueryClient(), setupChanged = useSetupChanged();
  return (id?: string) => {
    setupChanged();
    void qc.invalidateQueries({ queryKey: keys.connections });
    void qc.invalidateQueries({ queryKey: ["agents"] });
    if (id) void qc.invalidateQueries({ queryKey: keys.connectionStatus(id) });
  };
}

// gcTime 0: a sent key does not stay behind in the memory of finished requests.
export function useCreateConnection() {
  const changed = useConnectionsChanged();
  return useMutation({
    gcTime: 0,
    mutationFn: async (v: { body: CreateConnectionRequest; key: string }) => (await post<Connection>("/connections", v.body, { idempotencyKey: v.key })).data,
    onSuccess: () => changed(),
  });
}

export function useUpdateConnection(id: string) {
  const changed = useConnectionsChanged();
  return useMutation({
    gcTime: 0,
    mutationFn: async (v: { body: UpdateConnectionRequest; key: string }) => (await put<Connection>(connection(id), v.body, { idempotencyKey: v.key })).data,
    onSuccess: () => changed(id),
  });
}

export function useDeleteConnection(id: string) {
  const changed = useConnectionsChanged();
  return useMutation({ mutationFn: async (key: string) => (await del(connection(id), { idempotencyKey: key })).data, onSettled: () => changed() });
}

/** Asks the provider for its list of models: free, and nothing is sent to a model. */
export const useTestConnection = (id: string) =>
  useMutation({ mutationFn: async (key: string) => (await post<ConnectionTest>(`${connection(id)}/test`, undefined, { idempotencyKey: key })).data });

/** Opens the CLI's own sign-in in a window on this computer. */
export const useOpenSignIn = (id: string) =>
  useMutation({ mutationFn: async (key: string) => (await post<OpenedSignIn>(`${connection(id)}/sign-in`, undefined, { idempotencyKey: key })).data });

export const setAgentConnection = async (projectId: string, agentId: string, v: { connection_id: string; start_new_session: boolean; key: string }) =>
  (await put<AgentView>(`${p(projectId)}/agents/${enc(agentId)}/connection`, { connection_id: v.connection_id, start_new_session: v.start_new_session }, { idempotencyKey: v.key })).data;
export function useSetAgentConnection(projectId: string, agentId: string) {
  const changed = useConnectionsChanged();
  return useMutation({
    mutationFn: (v: { connection_id: string; start_new_session: boolean; key: string }) => setAgentConnection(projectId, agentId, v),
    onSuccess: () => changed(),
  });
}

export function useChooseLead(id: string) {
  const qc = useQueryClient(), setupChanged = useSetupChanged();
  return useMutation({
    mutationFn: async (v: { agent_id: string | null; key: string }) => (await put<ProjectLead>(`${p(id)}/lead`, { agent_id: v.agent_id }, { idempotencyKey: v.key })).data,
    onSuccess: (lead) => { qc.setQueryData(keys.lead(id), lead); setupChanged(); },
  });
}

/** The key of a request that must not happen twice. The same one again keeps its key for as long as it has no verdict. */
function useOnce() {
  const attempt = useRef<{ sent: string; key: string } | null>(null);
  return {
    key: (body: unknown) => {
      const sent = JSON.stringify(body);
      if (attempt.current?.sent !== sent) attempt.current = { sent, key: idempotencyKey() };
      return attempt.current.key;
    },
    onSuccess: () => { attempt.current = null; },
    onError: (e: unknown) => { if (outcome(e) !== "unanswered") attempt.current = null; },
  };
}

/** Writes, changes and removes notes of a project. They count from the next run on. */
export function useNoteActions(id: string) {
  const qc = useQueryClient(), setupChanged = useSetupChanged();
  const onSettled = () => { setupChanged(); return qc.invalidateQueries({ queryKey: keys.notes(id) }); };
  const one = (note: string) => `${p(id)}/notes/${enc(note)}`;
  const { key: once, ...verdict } = useOnce();
  return {
    add: useMutation({
      mutationFn: async (body: { kind: NoteKind; text: string; source?: { log_id: string; thread_id: string; comment: number } }) =>
        (await post<ProjectNote>(`${p(id)}/notes`, body, { idempotencyKey: once(body) })).data,
      ...verdict,
      onSettled,
    }),
    change: useMutation({ mutationFn: async ({ key, note, ...body }: { note: string; kind: NoteKind; text: string; active: boolean; updated_at: string; key: string }) => (await put<ProjectNote>(one(note), body, { idempotencyKey: key })).data, onSettled }),
    remove: useMutation({ mutationFn: async (v: { note: string; key: string }) => (await del(one(v.note), { idempotencyKey: v.key })).data, onSettled }),
  };
}

/** What the Owner does with a schedule. Enabling and running name the setup that the page showed. */
export function useScheduleActions(id: string) {
  const qc = useQueryClient();
  const onSettled = () => {
    for (const queryKey of [keys.attention, keys.agents(id), ["calls", id]]) void qc.invalidateQueries({ queryKey });
    return qc.invalidateQueries({ queryKey: keys.schedules(id) });
  };
  const one = (schedule: string) => `${p(id)}/schedules/${enc(schedule)}`;
  const saving = useOnce(), running = useOnce();
  return {
    add: useMutation({ mutationFn: async (body: NewSchedule) => (await post<Schedule>(`${p(id)}/schedules`, body, { idempotencyKey: saving.key(body) })).data, onSuccess: saving.onSuccess, onError: saving.onError, onSettled }),
    change: useMutation({ mutationFn: async ({ schedule, ...body }: NewSchedule & { schedule: string; updated_at: string }) => (await put<Schedule>(one(schedule), body, { idempotencyKey: idempotencyKey() })).data, onSettled }),
    remove: useMutation({ mutationFn: async (s: Schedule) => (await del(one(s.schedule_id), { idempotencyKey: idempotencyKey() })).data, onSettled }),
    enable: useMutation({ mutationFn: async (s: Schedule) => (await post<Schedule>(`${one(s.schedule_id)}/enable`, { setup_id: s.setup_id }, { idempotencyKey: idempotencyKey() })).data, onSettled }),
    pause: useMutation({ mutationFn: async (s: Schedule) => (await post<Schedule>(`${one(s.schedule_id)}/pause`, undefined, { idempotencyKey: idempotencyKey() })).data, onSettled }),
    run: useMutation({ mutationFn: async (s: Schedule) => (await post<Schedule>(`${one(s.schedule_id)}/run`, { setup_id: s.setup_id }, { idempotencyKey: running.key([s.schedule_id, s.setup_id]) })).data, onSuccess: running.onSuccess, onError: running.onError, onSettled }),
  };
}

/** Hides an entry for as long as its problem lasts. An entry that is gone already is as good as hidden. */
export function useDismissAttention() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { id: string; key: string }) => (await post<unknown>(`/attention/${enc(v.id)}/dismiss`, undefined, { idempotencyKey: v.key })).data,
    onSettled: () => qc.invalidateQueries({ queryKey: keys.attention }),
  });
}

export function useReplyAsOwner() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { ref: ThreadRef; body: ReplyRequest; key: string }) =>
      (await post<ReplyReceipt>(`${p(v.ref.project_id)}/logs/${enc(v.ref.log_id)}/threads/${enc(v.ref.thread_id)}/reply`, v.body, { idempotencyKey: v.key })).data,
    onSuccess: (_r, v) => {
      void qc.invalidateQueries({ queryKey: keys.inbox });
      void qc.invalidateQueries({ queryKey: keys.thread(v.ref) });
      void qc.invalidateQueries({ queryKey: ["index", v.ref.project_id, v.ref.log_id] });
    },
  });
}

/** Read-only folder snapshot. Reuse the key to repeat one request; a new key takes a new snapshot. */
export function useInspectFolder() {
  return useMutation({
    mutationFn: async (v: { root: string; key: string }) =>
      (await post<FolderInspection>("/projects/inspect-folder", { root: v.root } satisfies InspectFolderRequest, { idempotencyKey: v.key })).data,
  });
}

/** One model turn that drafts a team; registers nothing. Repeating a key never starts a second turn. */
export function useSuggestRoster() {
  return useMutation({
    mutationFn: async (v: { body: SuggestRosterRequest; key: string }) =>
      (await post<RosterSuggestion>("/projects/suggest-roster", v.body, { idempotencyKey: v.key })).data,
  });
}

/** The teams that the Owner saved, by name. */
export const useTemplates = () =>
  useQuery({ queryKey: keys.templates, queryFn: async () => (await get<{ items: TeamTemplate[] }>("/templates")).data.items });

/** Saves a team as the editor shows it. With `replace` it takes the place of the one with this name. */
export function useSaveTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ key, ...body }: { name: string; config: ProjectConfig; replace: boolean; renamed: Record<string, string>; key: string }) => (await post<TeamTemplate>("/templates", body, { idempotencyKey: key })).data,
    onSuccess: () => void qc.invalidateQueries({ queryKey: keys.templates }),
  });
}

export function useDeleteTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { id: string; key: string }) => (await del(`/templates/${enc(v.id)}`, { idempotencyKey: v.key })).data,
    onSettled: () => void qc.invalidateQueries({ queryKey: keys.templates }),
  });
}

/** Fits a saved team to a folder. Like the inspection it registers and writes nothing. */
export const useTemplateDraft = () =>
  useMutation({ mutationFn: async (v: { id: string; root: string; key: string }) => (await post<TemplateDraft>(`/templates/${enc(v.id)}/draft`, { root: v.root }, { idempotencyKey: v.key })).data });

/** Registers a project. With the etag of a project that has no team yet, that project gets this one. */
export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { config: ProjectConfig; key: string; etag?: string }) => {
      const r = v.etag
        ? await put<ProjectRecord>(p(v.config.project.id), v.config, { ifMatch: v.etag, idempotencyKey: v.key })
        : await post<ProjectRecord>("/projects", v.config, { idempotencyKey: v.key });
      return { ...r.data, etag: r.etag ?? `"${r.data.revision}"` };
    },
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: keys.projects }); void qc.invalidateQueries({ queryKey: keys.project(r.config.project.id) }); },
  });
}

export function useUpdateProject(id: string) {
  const qc = useQueryClient(), setupChanged = useSetupChanged();
  return useMutation({
    mutationFn: async (v: { config: ProjectConfig; etag: string; key: string }) =>
      (await put<ProjectRecord>(p(id), v.config, { ifMatch: v.etag, idempotencyKey: v.key })).data,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.project(id) });
      void qc.invalidateQueries({ queryKey: keys.projects });
      // Another team can have another lead, or none.
      void qc.invalidateQueries({ queryKey: keys.lead(id) });
      setupChanged();
    },
  });
}

export function usePreviewProject(id: string) {
  return useMutation({
    mutationFn: async (v: { etag: string; key: string; adoptRoster?: boolean }) => {
      const body: PreviewRequest | undefined = v.adoptRoster ? { adopt_roster: true } : undefined;
      return (await post<Preview>(`${p(id)}/preview`, body, { ifMatch: v.etag, idempotencyKey: v.key })).data;
    },
  });
}

export function useApplyProject(id: string) {
  const qc = useQueryClient(), setupChanged = useSetupChanged();
  return useMutation({
    mutationFn: async (v: { previewId: string; etag: string; key: string }) =>
      (await post<ProjectRecord>(`${p(id)}/apply`, { preview_id: v.previewId }, { ifMatch: v.etag, idempotencyKey: v.key })).data,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.project(id) });
      void qc.invalidateQueries({ queryKey: keys.projects });
      setupChanged();
    },
  });
}

export function useAgentAction(id: string) {
  const qc = useQueryClient();
  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: keys.agents(id) });
    void qc.invalidateQueries({ queryKey: ["calls", id] });
    void qc.invalidateQueries({ queryKey: keys.attention });
  };
  const a = (agent: string, action: string) => `${p(id)}/agents/${enc(agent)}/${action}`;
  return {
    call: useMutation({ mutationFn: async (v: { agent: string; body: CallRequest; key: string }) => (await post<Delivery>(a(v.agent, "call"), v.body, { idempotencyKey: v.key })).data, onSuccess: invalidate }),
    message: useMutation({ mutationFn: async (v: { agent: string; body: MessageRequest; key: string }) => (await post<Delivery>(a(v.agent, "message"), v.body, { idempotencyKey: v.key })).data, onSuccess: invalidate }),
    wake: useMutation({ mutationFn: async (v: { agent: string; key: string }) => (await post<Delivery>(a(v.agent, "wake"), undefined, { idempotencyKey: v.key })).data, onSuccess: invalidate }),
    stop: useMutation({ mutationFn: async (v: { agent: string; key: string }) => (await post<AgentStatus>(a(v.agent, "stop"), undefined, { idempotencyKey: v.key })).data, onSuccess: invalidate }),
    resumeQueue: useMutation({ mutationFn: async (v: { agent: string; key: string; confirmStopped?: boolean }) => (await post<AgentStatus>(a(v.agent, "resume-queue"), v.confirmStopped ? { confirm_stopped: true } : undefined, { idempotencyKey: v.key })).data, onSuccess: invalidate }),
    cancel: useMutation({ mutationFn: async (v: { call: string; key: string }) => (await post<Delivery>(`${p(id)}/calls/${enc(v.call)}/cancel`, undefined, { idempotencyKey: v.key })).data, onSuccess: invalidate }),
  };
}
