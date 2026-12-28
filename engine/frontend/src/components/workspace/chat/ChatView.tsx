import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useAsk, useChat, useFollow, useUpdateChat, type Chat, type ChatMessage, type ChatRef } from "../../../api/chats";
import { idempotencyKey } from "../../../api/client";
import { Button, ErrorNote } from "../../ui";
import { Dialog } from "../Dialog";
import { ChatSettings } from "./ChatSettings";
import { setChatView, useChatView } from "./chatState";
import { Composer } from "./Composer";
import { ChatIcon } from "./icons";
import { Answer, Question } from "./Messages";
import type { FilePlace } from "./places";

/** What a screen reader hears; the text of an answer is not read out while it grows. */
const SAID: Record<ChatMessage["state"], string> = { running: "The answer is being written.", done: "The answer is complete.", stopped: "The answer was stopped.", failed: "There is no complete answer." };

/** One conversation: what answers in it, the messages, and the next question. */
export function ChatView({ chat: ref, root, onPlace, onLeave }: { chat: ChatRef; root: string; onPlace: (place: FilePlace) => void; onLeave: () => void }) {
  const { data: doc, error, refetch } = useChat(ref);
  const messages = doc?.messages, last = messages?.[messages.length - 1], running = last?.state === "running" ? last : undefined;
  const lost = useFollow(ref, running), ask = useAsk(ref);

  const [said, say] = useState(""), before = useRef<string>();
  useEffect(() => {
    if (!doc) return;
    const now = last ? `${last.message_id} ${last.state}` : "";
    if (before.current !== undefined && before.current !== now && last) say(SAID[last.state]);
    before.current = now;
  }, [!doc, last?.message_id, last?.state]);

  // The end stays in view while text comes in, unless the Owner scrolled up to read.
  const log = useRef<HTMLDivElement>(null), atEnd = useRef(true), [away, setAway] = useState(false);
  const toEnd = useCallback(() => {
    atEnd.current = true;
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, []);
  useLayoutEffect(() => { if (atEnd.current) toEnd(); }, [messages, lost, toEnd]);
  useEffect(() => {
    if (!doc || typeof ResizeObserver === "undefined") return;
    const sized = new ResizeObserver(() => { if (atEnd.current) toEnd(); });
    [log.current!, log.current!.firstElementChild!].forEach((e) => sized.observe(e));
    return () => sized.disconnect();
  }, [!doc, toEnd]);
  const scrolled = () => {
    const { scrollHeight, scrollTop, clientHeight } = log.current!;
    atEnd.current = scrollHeight - scrollTop - clientHeight < 40;
    setAway(!atEnd.current);
  };

  const place = useRef(onPlace);
  place.current = onPlace;
  const openPlace = useCallback((p: FilePlace) => place.current(p), []);

  if (!doc) {
    if (!error) return <p className="chat__pad muted file__empty--late" role="status">Loading...</p>;
    return <div className="chat__pad"><ErrorNote error={error} /><div><Button onClick={() => void refetch()}>Try again</Button></div></div>;
  }
  const question = last?.role === "answer" && last.state === "failed" ? messages![messages!.length - 2] : undefined;
  const again = question && !ask.isPending && doc.chat.connection
    ? () => { toEnd(); ask.mutate({ question: { text: question.text, attachments: question.attachments }, key: idempotencyKey() }); } : undefined;
  return (
    <>
      <Answers chat={doc.chat} />
      <div className="chat__middle">
        <div ref={log} className="chat__log" role="region" aria-label="Conversation" tabIndex={0} onScroll={scrolled}>
          <div>
            {!messages!.length && <p className="muted">Nothing was sent yet. {doc.chat.read_files ? "The model can read this folder, but never changes it." : "The model sees only what you send."}</p>}
            {messages!.map((m) => (m.role === "question" ? <Question key={m.message_id} message={m} />
              : <Answer key={m.message_id} message={m} folder={doc.chat} root={root} onPlace={openPlace} onAgain={m === last ? again : undefined} />))}
            <ErrorNote error={ask.error} />
            {lost && <p className="note note--warn" role="status">MAS does not answer at the moment. This page keeps trying.</p>}
          </div>
        </div>
        {away && <button type="button" className="btn chat__end" onClick={() => { toEnd(); setAway(false); }}><ChatIcon name="down" size={14} />{running ? "Newest text" : "To the end"}</button>}
      </div>
      <p className="chat__said" role="status">{said}</p>
      <Composer doc={doc} running={running} onSend={toEnd} onLeave={() => { log.current?.focus(); onLeave(); }} />
    </>
  );
}

/** Which connection and model answer the next question, and the way to change that. */
function Answers({ chat }: { chat: Chat }) {
  const { connection, model, effort } = chat, [changing, setChanging] = useState(false);
  const update = useUpdateChat(), { models } = useChatView();
  return (
    <div className="chat__head">
      <h3>{chat.title}</h3>
      <p>
        {connection ? <><b>{connection.name}</b> <span className={connection.kind === "api_key" ? "chat__key" : undefined}>{connection.kind === "api_key" ? "API key" : "Subscription"}</span> <span>{model}</span>{effort && <span>effort {effort}</span>}</>
          : <span className="chat__key">The connection of this chat was deleted. Choose another one.</span>}
        <button type="button" className="linklike" disabled={chat.state === "answering"} title={chat.state === "answering" ? "Stop the answer first" : undefined}
          onClick={() => { update.reset(); setChanging(true); }}>Change</button>
      </p>
      {changing && (
        <Dialog title="What answers the next question" onCancel={() => setChanging(false)}>
          <ChatSettings chat={chat} action="Save" busy={update.isPending} error={update.error} onCancel={() => setChanging(false)} onSave={(choice) => {
            const moved = choice.connection_id !== connection?.connection_id;
            update.mutate({ chat, change: { ...choice, ...(moved && chat.message_count > 0 && { confirmed: true }) } }, { onSuccess: () => {
              setChatView({ connection: choice.connection_id, models: { ...models, [choice.connection_id]: { model: choice.model, effort: choice.effort } } });
              setChanging(false);
            } });
          }} />
        </Dialog>
      )}
    </div>
  );
}
