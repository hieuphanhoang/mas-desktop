import { useEffect } from "react";
import { useCreateChat, useChats } from "../../../api/chats";
import { folderKey, type FolderRef } from "../../../api/types";
import type { OpenFolder } from "../../../lib/workspace";
import { Icon } from "../../icons";
import { Button, ErrorNote } from "../../ui";
import { ChatList } from "./ChatList";
import { ChatSettings } from "./ChatSettings";
import { LIST, NEW, detach, draftKey, openChat, moveDraft, setChatView, setQuestion, showInPane, useChatView, useDraft } from "./chatState";
import { ChatView } from "./ChatView";
import { Chips } from "./Composer";
import { ChatIcon } from "./icons";
import type { FilePlace } from "./places";
import "./chat.css";

/** The right side of the Workspace: questions about one folder. The service keeps the chats; a question that is not
 *  sent yet is kept for as long as this page is open. */
export function ChatPane({ folder, folders, names, onFolder, onPlace, onLeave, onClose }: {
  /** The folder of the file in front, or the one the Owner chose here. */
  folder?: OpenFolder;
  folders: OpenFolder[];
  names: Map<string, string>;
  onFolder: (key: string) => void;
  /** A place in an answer leads to a file of the folder. */
  onPlace: (folder: FolderRef, place: FilePlace) => void;
  /** Puts the focus back into the file. */
  onLeave: () => void;
  onClose: () => void;
}) {
  const to = (what: string) => { if (folder) { showInPane(folder, what); openChat(); } };
  return (
    <section className="chat" aria-label="Chat">
      <div className="ws__bar">
        <h2 className="ws__title">Chat</h2>
        {folder && folders.length > 1 && (
          <select className="chat__folder" aria-label="Folder of the chat" value={folderKey(folder)} onChange={(e) => onFolder(e.target.value)}>
            {folders.map((f) => <option key={folderKey(f)} value={folderKey(f)}>{names.get(folderKey(f))}</option>)}
          </select>
        )}
        <button type="button" className="btn btn--ghost btn--icon" disabled={!folder} aria-label="All chats" title="All chats of this folder" onClick={() => to(LIST)}><ChatIcon name="chats" /></button>
        <button type="button" className="btn btn--ghost btn--icon" disabled={!folder} aria-label="New chat" title="New chat" onClick={() => to(NEW)}><Icon name="plus" size={16} /></button>
        <button type="button" className="btn btn--ghost btn--icon" aria-label="Close the chat" title="Close the chat (Ctrl+J)" onClick={onClose}><Icon name="close" size={16} /></button>
      </div>
      {folder ? <FolderChats key={folderKey(folder)} folder={folder} name={names.get(folderKey(folder)) ?? ""} onPlace={(place) => onPlace(folder, place)} onLeave={onLeave} />
        : <p className="chat__pad muted">Open a folder first. A chat is about the files of one folder.</p>}
    </section>
  );
}

/** The chat of this folder that was open last, the list of its chats, or the start of a new one. */
function FolderChats({ folder, name, onPlace, onLeave }: { folder: OpenFolder; name: string; onPlace: (place: FilePlace) => void; onLeave: () => void }) {
  const at = useChatView().at[folderKey(folder)] ?? "", chats = useChats(folder);
  // The chat that was open last is gone. A question that was meant for it goes on in a new one.
  const gone = !!at && at !== LIST && at !== NEW && chats.isSuccess && !chats.isFetching && !chats.data.some((c) => c.chat_id === at);
  useEffect(() => { if (gone) showInPane(folder, moveDraft(folder, at, NEW) ? NEW : LIST); }, [gone]);
  if (chats.isError && !chats.data) return <div className="chat__pad"><ErrorNote error={chats.error} /><div><Button onClick={() => void chats.refetch()}>Try again</Button></div></div>;
  if (!chats.data) return <p className="chat__pad muted file__empty--late" role="status">Loading...</p>;
  const chat = chats.data.find((c) => c.chat_id === at);
  if (chat) return <ChatView key={at} chat={chat} root={folder.root} onPlace={onPlace} onLeave={onLeave} />;
  if (at === NEW || !chats.data.length) return <NewChat folder={folder} name={name} />;
  return <ChatList chats={chats.data} onOpen={(c) => { showInPane(folder, c.chat_id); openChat(); }} />;
}

function NewChat({ folder, name }: { folder: FolderRef; name: string }) {
  const create = useCreateChat(folder), { models } = useChatView();
  const key = draftKey(folder, NEW), { text, attachments } = useDraft(key);
  return (
    <ChatSettings action="Start the chat" busy={create.isPending} error={create.error} question={{ text, onChange: (value) => setQuestion(key, value) }}
      onSave={(choice) => create.mutate(choice, { onSuccess: ({ chat_id }) => {
        setChatView({ connection: choice.connection_id, models: { ...models, [choice.connection_id]: { model: choice.model, effort: choice.effort } }, readFiles: choice.read_files });
        moveDraft(folder, NEW, chat_id);
        showInPane(folder, chat_id);
        openChat();
      } })}
      about={<>
        <h3 className="chat__new">New chat about {name}</h3>
        <Chips attachments={attachments} onRemove={(id) => detach(key, id)} />
      </>} />
  );
}
