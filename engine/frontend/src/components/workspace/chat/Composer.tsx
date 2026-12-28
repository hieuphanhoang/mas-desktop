import { useEffect, useMemo, useRef, useState } from "react";
import { useAsk, useStopAnswer, type ChatDocument, type ChatMessage, type Question } from "../../../api/chats";
import { ApiError, idempotencyKey } from "../../../api/client";
import { baseName, dirName } from "../../../lib/fileFacts";
import { Icon } from "../../icons";
import { Button, ErrorNote } from "../../ui";
import { Dialog } from "../Dialog";
import { asked, clearDraft, detach, draftKey, draftOf, lengthOf, partOf, setQuestion, takeFocus, useDraft, type Attachment, type Draft } from "./chatState";
import { LARGE, MOST_CHARACTERS, compose, placeName } from "./compose";
import { ChatIcon } from "./icons";

const questionOf = (draft: Draft) => compose(draft.text, draft.attachments.map(partOf));
const same = (a: Question, b: Question) => JSON.stringify(a) === JSON.stringify(b);
const count = (n: number) => n.toLocaleString("en-US");
const isSettled = (e: unknown) => e instanceof ApiError && e.status < 500 && e.code !== "operation_in_progress" && e.code !== "uncertain";

/** The question that is being written, with what was added from files. */
export function Composer({ doc, running, onSend, onLeave }: {
  doc: ChatDocument;
  /** The answer that is being written now. */
  running?: ChatMessage;
  /** The question goes out: show the end of the conversation. */
  onSend: () => void;
  /** Escape: the focus goes back to the file. */
  onLeave: () => void;
}) {
  const { chat } = doc, key = draftKey(chat, chat.chat_id), draft = useDraft(key);
  const ask = useAsk(chat), stop = useStopAnswer(chat);
  const [showing, setShowing] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (takeFocus()) field.current?.focus(); });

  // The exact length is only made when it could matter.
  const size = useMemo(() => {
    const about = draft.attachments.reduce((n, a) => n + lengthOf(a) + a.path.length + 80, draft.text.length);
    return about < LARGE ? about : questionOf(draft).text.length;
  }, [draft]);
  const tooLong = size > MOST_CHARACTERS, ready = !!draft.text.trim() && !!chat.connection && !tooLong && !running && !ask.isPending;

  const send = async (question: Question) => {
    if (!ready) return;
    const before = asked.get(key), sent = before && same(before.question, question) ? before : { question, key: idempotencyKey() }, { text } = draft;
    asked.set(key, sent);
    setShowing(false);
    onSend();
    await ask.mutateAsync(sent).then(() => {
      // The pane can have been closed and opened again meanwhile, and something else typed.
      if (draftOf(key).text === text) clearDraft(key);
      if (asked.get(key) === sent) asked.delete(key);
    }, (e) => {
      // After any answer of the service the key is used up: the same key gets the same answer.
      if (isSettled(e) && asked.get(key) === sent) asked.delete(key);
    });
    field.current?.focus();
  };

  const press = (e: React.KeyboardEvent) => {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return; // these keys belong to the input method
    if (e.key === "Escape") onLeave();
    else if (e.key === "Enter" && !e.shiftKey) void send(questionOf(draft));
    else return;
    e.preventDefault();
    e.stopPropagation();
  };

  const error = ask.error ?? stop.error;
  return (
    <div className="chat__ask">
      {error && (error instanceof ApiError ? <ErrorNote error={error} /> : <p className="note note--bad" role="alert">MAS did not answer. Your question is still here.</p>)}
      {tooLong ? <p className="note note--bad" role="alert"><strong>Too long to send.</strong> The question has {count(size)} characters, and {count(MOST_CHARACTERS)} are possible. Remove a file, or add only the lines that matter.</p>
        : size > LARGE && <p className="note note--warn" role="status">This question is long: {count(size)} characters. It uses more of your plan or budget, and some models refuse it.</p>}
      <div className="chat__box">
        <Chips attachments={draft.attachments} onRemove={(id) => { detach(key, id); field.current?.focus(); }} />
        <textarea ref={field} value={draft.text} onChange={(e) => setQuestion(key, e.target.value)} onKeyDown={press} readOnly={ask.isPending} rows={2}
          aria-label="Question" placeholder={doc.messages.length ? "Ask more" : "Ask about this folder"} />
        <div className="chat__send">
          <button type="button" className="linklike small" disabled={!draft.text.trim() && !draft.attachments.length} onClick={() => setShowing(true)}>What will be sent</button>
          {running
            ? <Button onClick={() => stop.mutate(running.message_id)} disabled={stop.isPending}><Icon name="stop" size={14} />{stop.isPending ? "Stopping..." : "Stop"}</Button>
            : <Button variant="primary" disabled={!ready} title="Send (Enter). Shift+Enter starts a new line." onClick={() => void send(questionOf(draft))}><ChatIcon name="send" size={14} />{ask.isPending ? "Sending..." : "Send"}</Button>}
        </div>
      </div>
      {showing && <SendPreview doc={doc} draft={draft} ready={ready} onSend={(q) => void send(q)} onClose={() => setShowing(false)} />}
    </div>
  );
}

const nameOf = (a: Attachment) => placeName({ path: a.path, first_line: a.lines?.first ?? null, last_line: a.lines?.last ?? null });
const state = (a: Attachment) => [a.unsaved && "not saved yet", !a.file.view && "as it was when its tab was closed"].filter(Boolean).join(", ");

/** The files and lines that go with the question. */
export function Chips({ attachments, onRemove }: { attachments: Attachment[]; onRemove: (id: number) => void }) {
  if (!attachments.length) return null;
  return (
    <ul className="chat__chips" aria-label="Added to the question">
      {attachments.map((a) => {
        const name = nameOf(a), dir = dirName(a.path);
        return (
          <li key={a.id} className="chip" title={[name, state(a)].filter(Boolean).join(" - ")}>
            {a.unsaved && <i className="dot dot--unsaved" role="img" aria-label="Not saved yet" />}
            {dir && <span className="chip__dir">{dir}/</span>}
            <b>{baseName(a.path)}</b>
            {a.lines && <span className="chip__lines">{a.lines.first}{a.lines.last > a.lines.first && `-${a.lines.last}`}</span>}
            <button type="button" aria-label={`Remove ${name}`} title="Remove" onClick={() => onRemove(a.id)}><Icon name="close" size={12} /></button>
          </li>
        );
      })}
    </ul>
  );
}

/** Everything MAS gives to the model with this question, word for word. */
function SendPreview({ doc: { chat, messages, instructions }, draft, ready, onSend, onClose }: { doc: ChatDocument; draft: Draft; ready: boolean; onSend: (question: Question) => void; onClose: () => void }) {
  const question = useMemo(() => questionOf(draft), [draft]), notes = draft.attachments.filter(state);
  return (
    <Dialog title="What will be sent" className="sending" onCancel={onClose}>
      {chat.connection
        ? <p>To <b>{chat.connection.name}</b> ({chat.connection.kind === "sign_in" ? "subscription" : "API key"}), model <b>{chat.model}</b>{chat.effort && <>, effort <b>{chat.effort}</b></>}.</p>
        : <p className="note note--warn">The connection of this chat was deleted. Choose another one first.</p>}
      <h3>Your question <span>{count(question.text.length)} characters</span></h3>
      <pre tabIndex={0} aria-label="Your question">{question.text || "Your question is still empty."}</pre>
      {notes.length > 0 && <ul className="small muted">{notes.map((a) => <li key={a.id}>{nameOf(a)}: {state(a)}</li>)}</ul>}
      <h3>Instructions that MAS adds</h3>
      <pre tabIndex={0} aria-label="Instructions that MAS adds">{instructions}</pre>
      <p className="muted">
        {messages.length > 0 && <>The {messages.length === 1 ? "earlier message" : `${messages.length} earlier messages`} of this chat {messages.length === 1 ? "goes" : "go"} along. </>}
        {chat.read_files ? "The model can also read files of this folder by itself; the answer shows each step." : "The model cannot read files by itself."}
      </p>
      <div className="row">
        <Button variant="primary" disabled={!ready} onClick={() => onSend(question)}>Send</Button>
        <Button onClick={onClose}>Close</Button>
      </div>
    </Dialog>
  );
}
