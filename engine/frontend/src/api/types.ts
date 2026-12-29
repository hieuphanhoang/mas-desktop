// Friendly aliases over the generated contract types. Only this file imports from generated/.
import type { components, operations } from "../generated/api";

type S = components["schemas"];

export type Id = S["Id"];
export type Revision = S["Revision"];
export type Cursor = S["Cursor"];
export type ThreadRef = S["ThreadRef"];
export type ThreadStatus = S["ThreadStatus"];
export type AgentStatus = S["AgentStatus"];
export type Delivery = S["Delivery"];
export type ApiErrorShape = S["Error"];
export type PermissionProfile = S["PermissionProfile"];
export type AdapterCapability = S["AdapterCapability"];
export type ProjectSummary = S["ProjectSummary"];
export type ProjectRecord = S["ProjectRecord"];
// openapi-typescript copies the schema file's `$defs` block into the type; it is not payload data.
export type ProjectConfig = Omit<S["project.schema"], "$defs">;
export type AgentConfig = S["Agent"];
export type Preview = S["Preview"];
export type PreviewRequest = NonNullable<operations["previewProject"]["requestBody"]>["content"]["application/json"];
export type InspectFolderRequest = operations["inspectFolder"]["requestBody"]["content"]["application/json"];
export type FolderPreset = Omit<S["FolderPreset"], "config"> & { config: ProjectConfig };
export type SuggestRosterRequest = S["SuggestRosterRequest"];
export type RosterSuggestion = Omit<S["RosterSuggestion"], "preset"> & { preset: FolderPreset };
export type FolderInspection = Omit<S["FolderInspection"], "presets"> & { presets: FolderPreset[] };
export type ExistingRoster = NonNullable<S["FolderInspection"]["existing_roster"]>;
export type AgentView = S["AgentView"];
export type CallRequest = S["CallRequest"];
export type MessageRequest = S["MessageRequest"];
export type Freshness = S["Freshness"];
export type LogView = S["LogView"];
export type ThreadSummary = S["ThreadSummary"];
export type HistoryRow = S["HistoryRow"];
export type LogIndex = S["LogIndex"];
export type ThreadDocument = S["ThreadDocument"];
export type ReplyRequest = S["ReplyRequest"];
export type ReplyReceipt = S["ReplyReceipt"];
export type RunOutput = S["RunOutput"];
export type ResumeWindowReceipt = S["ResumeWindowReceipt"];

// Git and file review (contract 0.5.0)
export type DiffTarget = S["DiffTarget"];
export type ReviewSnapshot = S["ReviewSnapshot"];
export type VcsFile = S["VcsFile"];
export type VcsStatus = S["VcsStatus"];
export type VcsDiff = S["VcsDiff"];
export type VcsCommits = S["VcsCommits"];
export type VcsCommit = VcsCommits["items"][number];
export type FileContent = S["FileContent"];
export type FileRev = FileContent["rev"];

// Workspace files (contract 0.8.0)
export type OpenedFolder = S["OpenedFolder"];
export type FileEntry = S["FileEntry"];
export type FileList = S["FileList"];
export type FoundFiles = S["FoundFiles"];
export type FileState = S["FileState"];
export type FileWriter = S["FileWriter"];
export type FileDocument = S["FileDocument"];
export type SaveDocumentRequest = S["SaveDocumentRequest"];
export type SavedDocument = S["SavedDocument"];
export type SaveConflict = S["SaveConflict"];
export type TextEncoding = S["TextEncoding"];
export type LineEndings = S["LineEndings"];
export type ReadOnlyReason = S["ReadOnlyReason"];

// Connections (contract 0.9.0)
export type Connection = S["Connection"];
export type ConnectionStatus = S["ConnectionStatus"];
export type ConnectionTest = S["ConnectionTest"];
export type CreateConnectionRequest = S["CreateConnectionRequest"];
export type UpdateConnectionRequest = S["UpdateConnectionRequest"];
export type AgentConnection = S["AgentConnection"];
export type ConnectionRef = S["ConnectionRef"];

// What runs and answers used (contract 0.11.0)
export type UsagePeriod = S["UsagePeriod"];
export type UsageReport = S["UsageReport"];
export type UsageItem = S["UsageItem"];
export type Quota = S["Quota"];
export type Charge = UsageItem["charges"][number];

// Saved teams (contract 0.11.0)
export type TeamTemplate = S["TeamTemplate"];
export type TemplateDraft = Omit<S["TemplateDraft"], "config"> & { config: ProjectConfig };

// The lead, and work that needs the Owner (contract 0.11.0)
export type ProjectLead = S["ProjectLead"];
export type ProjectNote = S["ProjectNote"];
export type ProjectNoteList = S["ProjectNoteList"];
export type NoteKind = S["NoteKind"];
export type Schedule = S["Schedule"];
export type ScheduleList = S["ScheduleList"];
export type SchedulePart = S["SchedulePart"];
export type ScheduleSetup = S["ScheduleSetup"];
export type ScheduledRun = S["ScheduledRun"];
export type NewSchedule = S["NewSchedule"];
export type ThreadAcceptance = S["ThreadAcceptance"];
export type AttentionItem = S["AttentionItem"];

export type IndexSection = NonNullable<operations["getLogIndex"]["parameters"]["query"]>["section"];

export type Capabilities = S["Capabilities"];
export type ProjectList = operations["listProjects"]["responses"][200]["content"]["application/json"];
export type ConnectionList = operations["listConnections"]["responses"][200]["content"]["application/json"];
export type OpenedSignIn = operations["openSignIn"]["responses"][202]["content"]["application/json"];
export type AgentList = operations["listAgents"]["responses"][200]["content"]["application/json"];
export type FileStates = operations["getFileStates"]["responses"][200]["content"]["application/json"];
export type LogList = operations["listLogs"]["responses"][200]["content"]["application/json"];
export type AttentionList = operations["listAttention"]["responses"][200]["content"]["application/json"];
export type Inbox = operations["getInbox"]["responses"][200]["content"]["application/json"];
export type CallList = operations["listCalls"]["responses"][200]["content"]["application/json"];
export type Session = operations["getSession"]["responses"][200]["content"]["application/json"];

export const threadKey = (r: ThreadRef) => `${r.project_id}/${r.log_id}/${r.thread_id}`;

export interface FolderRef { project_id: Id; folder_id: Id }
/** A file or directory of a registered folder; the path is empty for the folder itself. */
export interface FileRef extends FolderRef { path: string }
export const folderKey = (r: FolderRef) => `${r.project_id}/${r.folder_id}`;
export const fileKey = (r: FileRef) => `${folderKey(r)}/${r.path}`;
