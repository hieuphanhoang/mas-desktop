// A pretend folder on disk behind the Workspace routes of the contract, and the chats about it. A test changes
// `disk` to play another program that writes the file, and plays the model with ChatService.
import type { Chat, ChatMessage, Connection, CreateChatRequest, ModelOption, Question, UpdateChatRequest } from "../api/chats";
import { fileKey, type FileDocument, type FileEntry, type FileWriter } from "../api/types";
import { closeFile } from "../lib/openFile";
import { restartWorkspace, type OpenTab, type Workspace } from "../lib/workspace";
import { fail, projectRecord, reply, session, type Handler } from "./mockApi";

const STORED = "mas.workspace.v1";

export interface DiskFile extends Partial<Omit<FileDocument, "content" | "digest" | "writers">> { content: string | null }

/** Stands in for the SHA-256 of a file: the same text always gives the same 64 hex digits. */
export function digestOf(text: string | null): string {
  let h = 7;
  for (const c of text ?? "binary") h = (Math.imul(h, 31) + c.codePointAt(0)!) >>> 0;
  return h.toString(16).padStart(8, "0").repeat(8);
}
const endingsOf = (text: string) => {
  const kinds = new Set(text.match(/\r\n?|\n/g));
  return kinds.size > 1 ? "mixed" : kinds.has("\r\n") ? "crlf" : kinds.has("\n") ? "lf" : kinds.has("\r") ? "cr" : "none";
};

export function documentOf(path: string, file: DiskFile, writers: FileWriter[] = []): FileDocument {
  const { content } = file;
  return {
    path, size: content?.length ?? 4096, modified_at: "2026-12-25T08:00:00Z", digest: digestOf(content), kind: content === null ? "binary" : "text",
    encoding: content === null ? null : "utf-8", encoding_source: content === null ? null : "detected", bom: false,
    line_endings: content === null ? null : endingsOf(content), read_only_reason: content === null ? "binary" : null, owner_agent_ids: [], writers, ...file,
  };
}

export const entry = (path: string, kind: FileEntry["kind"] = "file", over: Partial<FileEntry> = {}): FileEntry => ({
  name: path.split("/").pop()!, path, kind, size: kind === "file" ? 10 : null, modified_at: "2026-12-25T08:00:00Z", hidden: false, ...over,
});

/** Routes of one folder, by default project "p", folder "root". Files that are not on `disk` do not exist. */
export function folderRoutes(disk: Record<string, DiskFile>, { project = "p", folder = "root", writers = {} as Record<string, FileWriter[]> } = {}): Record<string, Handler> {
  const base = `/api/v1/projects/${project}/folders/${folder}/files`;
  const at = (url: URL) => url.searchParams.get("path") ?? "";
  return {
    [`GET ${base}/list`]: (url) => {
      const dir = at(url), inside = dir ? `${dir}/` : "";
      const names = new Map<string, FileEntry>();
      for (const path of Object.keys(disk).filter((x) => x.startsWith(inside))) {
        const [name, ...rest] = path.slice(inside.length).split("/");
        names.set(name, entry(inside + name, rest.length ? "directory" : "file", { hidden: rest.length > 0 && name === "build" }));
      }
      const items = [...names.values()].sort((a, b) => a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name));
      return { folder_id: folder, path: dir, items, truncated: false };
    },
    [`GET ${base}/find`]: (url) => ({ items: Object.keys(disk).filter((x) => x.toLowerCase().includes(url.searchParams.get("q")!.toLowerCase())), truncated: false }),
    [`GET ${base}/state`]: (url) => ({
      items: url.searchParams.getAll("path").map((path) => ({ path, exists: path in disk, digest: path in disk ? digestOf(disk[path].content) : null, writers: writers[path] ?? [] })),
    }),
    [`GET ${base}/document`]: (url) => {
      const file = disk[at(url)], encoding = url.searchParams.get("encoding");
      if (!file) return fail(404, "not_found", "This file does not exist.");
      const chosen = encoding && { encoding: encoding as FileDocument["encoding"], encoding_source: "chosen" as const, read_only_reason: null };
      return documentOf(at(url), { ...file, ...chosen }, writers[at(url)]);
    },
    [`PUT ${base}/document`]: (url, init) => {
      const path = at(url), file = disk[path], { content } = JSON.parse(String(init!.body)) as { content: string };
      if (!file) return fail(404, "not_found", "This file does not exist.");
      if (new Headers(init!.headers).get("If-Match") !== `"${digestOf(file.content)}"`)
        return reply(409, { code: "file_changed", message: "The file changed on disk.", details: [], request_id: "r1", retryable: false, current: documentOf(path, file) });
      disk[path] = { ...file, content };
      const { size, modified_at, digest, line_endings } = documentOf(path, disk[path]);
      return { path, size, modified_at, digest, line_endings };
    },
  };
}

export const connection = (over: Partial<Connection> = {}): Connection => ({
  connection_id: "claude", kind: "sign_in", name: "Claude", harness: "claude", provider: null, base_url: null, key_hint: null,
  chat: true, agent_harnesses: ["claude"], agents: [], chat_count: 0, ...over,
});

/** The connections, and the chats of one folder. The answer to a question grows when the test calls `write`; until
 *  then a request that follows it waits, as in the service. Chats are c1, c2, ... and messages m1, m2, ... */
export class ChatService {
  connections = [
    connection(),
    connection({ connection_id: "work", kind: "api_key", name: "OpenAI work", harness: null, provider: "openai", key_hint: "1234", agent_harnesses: [] }),
    connection({ connection_id: "agy", name: "agy", harness: "agy", chat: false }),
  ];
  models: Record<string, ModelOption[]> = {
    claude: [{ model: "opus", label: "Opus", efforts: ["low", "high"], description: "For complex work" }, { model: "haiku", label: "Haiku", efforts: [], description: "Fast, for simple tasks" }],
    work: [{ model: "gpt-6", label: "GPT-6", efforts: [], description: null }],
  };
  instructions = "You answer questions about the files of one folder. You cannot change them.";
  chats: Chat[] = [];
  readonly messages = new Map<string, ChatMessage[]>();
  private waiting: (() => void)[] = [];
  private ids = { c: 0, m: 0 };

  constructor(private readonly project = "p", private readonly folder = "root") {}

  chat(over: Partial<Chat> = {}, messages: Partial<ChatMessage>[] = []): Chat {
    const chat: Chat = {
      chat_id: `c${++this.ids.c}`, project_id: this.project, folder_id: this.folder, title: "New chat", connection: { connection_id: "claude", name: "Claude", kind: "sign_in" },
      model: "opus", effort: null, read_files: true, state: "idle", message_count: messages.length, created_at: "2026-12-27T08:00:00Z", updated_at: "2026-12-27T08:00:00Z", ...over,
    };
    this.chats.unshift(chat);
    this.messages.set(chat.chat_id, messages.map((m) => this.message(m)));
    return chat;
  }
  private message(over: Partial<ChatMessage>): ChatMessage {
    const answer = over.role === "answer";
    return {
      message_id: `m${++this.ids.m}`, role: "question", state: "done", version: 1, text: "", attachments: [], steps: [], connection: answer ? { connection_id: "claude", name: "Claude", kind: "sign_in" } : null,
      login: answer ? "Claude Max" : null, model: answer ? "opus" : null, effort: null, usage: null, reason: null, created_at: "2026-12-27T08:00:00Z", finished_at: null, ...over,
    };
  }

  /** The newest answer of a chat goes on: with this text, these steps, or this end. */
  write(next: Partial<ChatMessage>, chat = "c1") {
    const list = this.messages.get(chat)!, last = list[list.length - 1];
    list[list.length - 1] = { ...last, ...next, version: last.version + 1 };
    if ((next.state ?? last.state) !== "running") this.change(chat, { state: "idle" });
    this.waiting.splice(0).forEach((go) => go());
  }
  private change(id: string, next: Partial<Chat>) {
    this.chats = this.chats.map((c) => (c.chat_id === id ? { ...c, ...next } : c));
    return this.chats.find((c) => c.chat_id === id)!;
  }

  routes(): Record<string, Handler> {
    const base = `/api/v1/projects/${this.project}/folders/${this.folder}/chats`;
    const body = <T,>(init?: RequestInit) => JSON.parse(String(init!.body)) as T;
    const ref = (id: string) => { const { connection_id, name, kind } = this.connections.find((c) => c.connection_id === id)!; return { connection_id, name, kind }; };
    const all: Record<string, Handler> = {
      "GET /api/v1/connections": () => ({ items: this.connections }),
      [`GET ${base}`]: () => ({ items: this.chats }),
      [`POST ${base}`]: (_, init) => {
        const { connection_id, ...rest } = body<CreateChatRequest>(init);
        return reply(201, this.chat({ connection: ref(connection_id), ...rest }));
      },
    };
    for (const c of this.connections) all[`GET /api/v1/connections/${c.connection_id}/models`] = () => ({ items: this.models[c.connection_id] ?? [] });
    // The routes of a test have fixed paths, so the first few ids are there from the start.
    for (const id of ["c1", "c2", "c3"]) {
      const at = `${base}/${id}`, known = (answer: (chat: Chat) => unknown) => {
        const chat = this.chats.find((c) => c.chat_id === id);
        return chat ? answer(chat) : fail(404, "not_found", "This chat does not exist.");
      };
      all[`GET ${at}`] = () => known((chat) => ({ chat, messages: this.messages.get(id), instructions: this.instructions }));
      all[`PUT ${at}`] = (_, init) => known((chat) => {
        const { connection_id, confirmed, ...rest } = body<UpdateChatRequest>(init);
        if (chat.state === "answering") return fail(409, "chat_busy", "An answer is running.");
        if (connection_id && connection_id !== chat.connection?.connection_id && chat.message_count && !confirmed) return fail(409, "confirmation_needed", "The other connection gets the whole conversation.");
        return this.change(id, { ...rest, ...(connection_id && { connection: ref(connection_id) }) });
      });
      all[`DELETE ${at}`] = () => known(() => { this.chats = this.chats.filter((c) => c.chat_id !== id); return { chat_id: id, deleted: true }; });
      all[`POST ${at}/messages`] = (_, init) => known((chat) => {
        if (chat.state === "answering") return fail(409, "chat_busy", "An answer is running.");
        const { text, attachments = [] } = body<Question>(init), list = this.messages.get(id)!;
        const question = this.message({ text, attachments }), answer = this.message({ role: "answer", state: "running", connection: chat.connection, login: null, model: chat.model, effort: chat.effort });
        list.push(question, answer);
        this.change(id, { state: "answering", message_count: list.length, title: chat.message_count ? chat.title : text.slice(0, 60) });
        return reply(202, { question, answer });
      });
      for (let n = 1; n <= 12; n++) {
        const find = () => this.messages.get(id)?.find((m) => m.message_id === `m${n}`);
        all[`GET ${at}/messages/m${n}`] = async (url) => {
          while (find() && find()!.version <= Number(url.searchParams.get("after") ?? -1)) await new Promise<void>((go) => { this.waiting.push(go); });
          return find() ?? fail(404, "not_found", "This message does not exist.");
        };
        all[`POST ${at}/messages/m${n}/stop`] = () => { this.write({ state: "stopped" }, id); return reply(200, find()); };
      }
    }
    return all;
  }
}

/** What every page asks for, and the project behind the pretend folder. */
export const appRoutes = (): Record<string, Handler> => ({
  "GET /api/v1/session": session,
  "GET /api/v1/projects": () => ({ items: [{ project_id: "p", name: "Firmware", root: "D:/p", revision: "r1", scaffold_state: "applied", agent_count: 0, active_run_count: 0 }], next_cursor: null }),
  "GET /api/v1/projects/p": () => reply(200, projectRecord(), { ETag: '"r1"' }),
});

export function remembered(): Partial<Workspace> {
  try {
    return JSON.parse(localStorage.getItem(STORED) ?? "{}") as Partial<Workspace>;
  } catch {
    return {};
  }
}
/** A fresh start of the app: no open file is left from another test, and the browser remembers only `stored`. */
export function startWorkspace(stored?: Partial<Workspace>) {
  remembered().tabs?.forEach((t) => closeFile(fileKey(t)));
  localStorage.clear();
  if (stored) localStorage.setItem(STORED, JSON.stringify(stored));
  restartWorkspace();
}

/** The pretend folder, open in the Workspace. */
export const P_ROOT = { project_id: "p", folder_id: "root", root: "D:/p" };
export const tabFor = (path: string, over: Partial<OpenTab> = {}): OpenTab => ({ project_id: "p", folder_id: "root", path, ...over });
