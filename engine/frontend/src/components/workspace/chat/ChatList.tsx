import { useEffect, useRef, useState } from "react";
import { useDeleteChat, useUpdateChat, type Chat } from "../../../api/chats";
import { Button, ErrorNote, fmtTime } from "../../ui";
import { Dialog } from "../Dialog";
import { clearDraft, draftKey, takeFocus } from "./chatState";
import { ChatIcon } from "./icons";

export const messages = (n: number) => `${n} ${n === 1 ? "message" : "messages"}`;

/** The chats of a folder, last used first. */
export function ChatList({ chats, onOpen }: { chats: Chat[]; onOpen: (chat: Chat) => void }) {
  const [deleting, setDeleting] = useState<Chat | null>(null);
  const list = useRef<HTMLUListElement>(null), remove = useDeleteChat();
  useEffect(() => {
    if (takeFocus()) list.current?.querySelector("button")?.focus();
  });
  return (
    <>
      <ul ref={list} className="chat__list" tabIndex={-1} aria-label="Chats of this folder">
        {chats.map((c) => <Row key={c.chat_id} chat={c} onOpen={() => onOpen(c)} onDelete={() => { remove.reset(); setDeleting(c); }} />)}
      </ul>
      {deleting && (
        <Dialog title="Delete this chat?" onCancel={() => setDeleting(null)}>
          <p><b>{deleting.title}</b> and its {messages(deleting.message_count)} are deleted from MAS. This cannot be undone.</p>
          <p className="muted">If a subscription program such as Claude or Codex answered here, it keeps its own record of the conversation. MAS does not touch that.</p>
          <ErrorNote error={remove.error} />
          <div className="row">
            <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(deleting, { onSuccess: () => {
              clearDraft(draftKey(deleting, deleting.chat_id));
              setDeleting(null);
              list.current?.focus();
            } })}>Delete it</Button>
            <Button onClick={() => setDeleting(null)}>Keep it</Button>
          </div>
        </Dialog>
      )}
    </>
  );
}

function Row({ chat, onOpen, onDelete }: { chat: Chat; onOpen: () => void; onDelete: () => void }) {
  const [renaming, setRenaming] = useState(false), rename = useUpdateChat();
  const button = useRef<HTMLButtonElement>(null), named = useRef(false);
  useEffect(() => {
    if (named.current && !renaming) button.current?.focus(); // the field is gone, and the focus with it
    named.current = renaming;
  }, [renaming]);
  const save = (title: string) => {
    if (!title || title === chat.title) setRenaming(false);
    else rename.mutate({ chat, change: { title } }, { onSuccess: () => setRenaming(false) });
  };
  const answering = chat.state === "answering", wait = answering ? "Stop the answer first" : undefined;
  return (
    <li className="chat__row">
      {renaming ? (
        <form className="field" onSubmit={(e) => { e.preventDefault(); save(new FormData(e.currentTarget).get("title")!.toString().trim()); }}>
          <input name="title" defaultValue={chat.title} maxLength={200} aria-label="Name of the chat" autoFocus onFocus={(e) => e.target.select()}
            onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setRenaming(false); } }} />
          <div className="row"><Button variant="primary" type="submit" disabled={rename.isPending}>Rename</Button><Button type="button" onClick={() => setRenaming(false)}>Cancel</Button></div>
          <ErrorNote error={rename.error} />
        </form>
      ) : (
        <>
          <button ref={button} type="button" className="chat__open" onClick={onOpen}>
            <b>{chat.title}</b>
            <span>
              {answering && <i className="lamp lamp--busy" aria-hidden="true" />}
              {[answering && "answering", chat.connection?.name ?? "connection deleted", messages(chat.message_count), fmtTime(chat.updated_at)].filter(Boolean).join(" - ")}
            </span>
          </button>
          <button type="button" className="btn btn--ghost btn--icon" aria-label={`Rename ${chat.title}`} title={wait ?? "Rename"} disabled={answering} onClick={() => { rename.reset(); setRenaming(true); }}><ChatIcon name="rename" /></button>
          <button type="button" className="btn btn--ghost btn--icon" aria-label={`Delete ${chat.title}`} title={wait ?? "Delete"} disabled={answering} onClick={onDelete}><ChatIcon name="remove" /></button>
        </>
      )}
    </li>
  );
}
