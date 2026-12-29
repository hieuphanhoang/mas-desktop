// The chats about a folder: what can answer in them, the conversations, and an answer while it is written.
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import type { components } from "../generated/api";
import { ApiError, del, get, post, put } from "./client";
import type { FileStates, FolderRef } from "./types";

type S = components["schemas"];
export type Connection = S["Connection"];
export type ModelOption = S["ModelOption"];
export type Chat = S["Chat"];
export type ChatAttachment = S["ChatAttachment"];
export type ChatStep = S["ChatStep"];
export type ChatMessage = S["ChatMessage"];
export type ChatDocument = S["ChatDocument"];
export type CreateChatRequest = S["CreateChatRequest"];
export type UpdateChatRequest = S["UpdateChatRequest"];
export type Question = S["SendChatMessageRequest"];
/** Every Chat is one: it names its folder itself. */
export type ChatRef = FolderRef & Pick<Chat, "chat_id">;

const enc = encodeURIComponent;
const folderPath = (f: FolderRef) => `/projects/${enc(f.project_id)}/folders/${enc(f.folder_id)}`;
const chatPath = (c: ChatRef) => `${folderPath(c)}/chats/${enc(c.chat_id)}`;

const listKey = (f: FolderRef) => ["chats", f.project_id, f.folder_id] as const;
const chatKey = (c: ChatRef) => ["chat", c.project_id, c.folder_id, c.chat_id] as const;

// ---- what can answer -------------------------------------------------------------------

export const useChatConnections = () =>
  useQuery({ queryKey: ["connections", "for chats"], queryFn: async () => (await get<{ items: Connection[] }>("/connections")).data.items.filter((c) => c.chat) });

/** Asked from the CLI or the provider, which can take a moment; the list hardly ever changes. Without ask it is only
 *  there when it was asked for before. */
export const useModels = (connection: string, ask = true) =>
  useQuery({
    queryKey: ["connections", "for chats", connection, "models"],
    enabled: !!connection && ask,
    queryFn: async () => (await get<{ items: ModelOption[] }>(`/connections/${enc(connection)}/models`)).data.items,
    staleTime: 600_000,
  });

// ---- chats -----------------------------------------------------------------------------

export const useChats = (folder: FolderRef) =>
  useQuery({
    queryKey: listKey(folder),
    queryFn: async () => (await get<{ items: Chat[] }>(`${folderPath(folder)}/chats`)).data.items,
    // Only the chat on the page is followed. For the others this shows when an answer is done.
    refetchInterval: (query) => (query.state.data?.some((c) => c.state === "answering") ? 3000 : false),
  });

export function useChat(chat: ChatRef) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: chatKey(chat),
    staleTime: 0,
    queryFn: async () => {
      const { data } = await get<ChatDocument>(chatPath(chat));
      // An answer that was followed meanwhile can be further on than this copy of the chat.
      const shown = new Map(qc.getQueryData<ChatDocument>(chatKey(chat))?.messages.map((m) => [m.message_id, m]));
      return { ...data, messages: data.messages.map((m) => ((shown.get(m.message_id)?.version ?? -1) > m.version ? shown.get(m.message_id)! : m)) };
    },
  });
}

const refresh = (qc: QueryClient, chat: ChatRef) =>
  Promise.all([listKey(chat), chatKey(chat)].map((queryKey) => qc.invalidateQueries({ queryKey })));

/** Puts these messages into the chat on the page: new ones at the end, a known one only when it is not older. */
function show(qc: QueryClient, chat: ChatRef, ...messages: ChatMessage[]) {
  qc.setQueryData<ChatDocument>(chatKey(chat), (doc) => doc && {
    ...doc,
    messages: messages.reduce((list, m) => {
      const known = list.find((x) => x.message_id === m.message_id);
      return !known ? [...list, m] : known.version > m.version ? list : list.map((x) => (x === known ? m : x));
    }, doc.messages),
  });
}

export function useCreateChat(folder: FolderRef) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CreateChatRequest) => (await post<Chat>(`${folderPath(folder)}/chats`, body)).data,
    onSuccess: (chat) => {
      qc.setQueryData<Chat[]>(listKey(folder), (list) => [chat, ...(list ?? [])]);
      void qc.invalidateQueries({ queryKey: listKey(folder) });
    },
  });
}

export function useUpdateChat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ chat, change }: { chat: ChatRef; change: UpdateChatRequest }) => (await put<Chat>(chatPath(chat), change)).data,
    onSettled: (_, __, { chat }) => refresh(qc, chat),
  });
}

export function useDeleteChat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (chat: ChatRef) => (await del<{ deleted: true }>(chatPath(chat))).data,
    onSuccess: (_, chat) => {
      qc.removeQueries({ queryKey: chatKey(chat) });
      return qc.invalidateQueries({ queryKey: listKey(chat) });
    },
  });
}

/** `key` stays the same when the same question is sent again after the connection broke, so it is asked once. */
export function useAsk(chat: ChatRef) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ question, key }: { question: Question; key: string }) =>
      (await post<{ question: ChatMessage; answer: ChatMessage }>(`${chatPath(chat)}/messages`, question, { idempotencyKey: key })).data,
    onSuccess: (sent) => show(qc, chat, sent.question, sent.answer),
    onSettled: () => void refresh(qc, chat),
  });
}

export function useStopAnswer(chat: ChatRef) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => (await post<ChatMessage>(`${chatPath(chat)}/messages/${enc(id)}/stop`)).data,
    onSuccess: (message) => show(qc, chat, message),
    onSettled: () => void refresh(qc, chat),
  });
}

/** Keeps a running answer up to date: every request waits in the service until there is something new.
 *  True while the service does not answer; the page then asks again by itself. */
export function useFollow(chat: ChatRef, answer: ChatMessage | undefined): boolean {
  const qc = useQueryClient();
  const [lost, setLost] = useState(false);
  const running = answer?.state === "running" ? answer.message_id : null;
  useEffect(() => {
    if (!running) return;
    const leave = new AbortController(), { signal } = leave;
    void (async () => {
      for (let version = answer!.version, failures = 0; !signal.aborted; ) {
        const askedAt = performance.now();
        try {
          const { data } = await get<ChatMessage>(`${chatPath(chat)}/messages/${enc(running)}?after=${version}`, signal);
          if (signal.aborted) return;
          setLost(false);
          failures = 0;
          show(qc, chat, data);
          if (data.state !== "running") return void refresh(qc, chat);
          // Nothing new although the service did not wait: do not ask in a tight loop.
          if (data.version <= version && performance.now() - askedAt < 1000) await pause(1000, signal);
          version = Math.max(version, data.version);
        } catch (error) {
          if (signal.aborted) return;
          if (error instanceof ApiError && error.status === 404) return void refresh(qc, chat);
          setLost(true);
          await pause(Math.min(500 * 2 ** failures++, 8000), signal);
        }
      }
    })();
    return () => {
      leave.abort();
      setLost(false);
    };
  }, [qc, running, ...chatKey(chat)]);
  return lost;
}

const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", () => { clearTimeout(timer); done(); }, { once: true });
  });

/** Which of these files the folder has. The service answers for at most 50 at a time. */
export const useExisting = (folder: FolderRef, paths: string[]) =>
  useQuery({
    queryKey: ["files", "existing", folder.project_id, folder.folder_id, paths],
    enabled: paths.length > 0,
    queryFn: async () => {
      const query = new URLSearchParams(paths.slice(0, 50).map((path) => ["path", path]));
      return (await get<FileStates>(`${folderPath(folder)}/files/state?${query}`)).data.items.filter((f) => f.exists).map((f) => f.path);
    },
    staleTime: 60_000,
  });
