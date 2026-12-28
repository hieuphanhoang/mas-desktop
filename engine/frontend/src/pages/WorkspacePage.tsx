import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { openSearchPanel } from "@codemirror/search";
import { useFileStates } from "../api/queries";
import { fileKey, folderKey, type FileRef, type FolderRef } from "../api/types";
import { ChatPane } from "../components/workspace/chat/ChatPane";
import { CHAT_DEFAULT, CHAT_MIN, EDITOR_MIN, NEW, attach, draftKey, openChat, selectedLines, setChatView, setChatWidth, showInPane, useChatView } from "../components/workspace/chat/chatState";
import { MOST_ATTACHMENTS } from "../components/workspace/chat/compose";
import { ChatIcon } from "../components/workspace/chat/icons";
import { Menu, type MenuItem } from "../components/workspace/chat/Menu";
import type { FilePlace } from "../components/workspace/chat/places";
import { Dialog } from "../components/workspace/Dialog";
import { FileFinder } from "../components/workspace/FileFinder";
import { FileTabs } from "../components/workspace/FileTabs";
import { FileView, type Goal } from "../components/workspace/FileView";
import { FolderPane } from "../components/workspace/FolderPane";
import { UnsavedDialog } from "../components/workspace/UnsavedDialog";
import { Button } from "../components/ui";
import { isMarkdown } from "../lib/fileFacts";
import { closeFile, fileOf, isUnsaved } from "../lib/openFile";
import { TREE_DEFAULT, TREE_MIN, folderNames, openTab, removeFolder, removeTabs, setTab, setTreeWidth, showTab, useWorkspace, type OpenTab } from "../lib/workspace";

/** Read and edit the files of local folders: the folders on the left, the open files, and on the right the chat. */
export function WorkspacePage() {
  const { folders, tabs, active, treeWidth } = useWorkspace();
  const names = useMemo(() => folderNames(folders), [folders]);
  const [finding, setFinding] = useState(false);
  const front = tabs.find((t) => fileKey(t) === active);

  const chat = useChatView(), page = useRef<HTMLDivElement>(null);
  // What is left for the chat beside an editor that is wide enough to work in. With less it covers the editor.
  const room = useWidth(page) - treeWidth - EDITOR_MIN, covers = chat.open && room < CHAT_MIN;

  /** After a click in the tree the focus stays there; a file opened with a key or a link gets it. */
  const goal = useRef<Goal | null>(null);
  const open = (file: FileRef, focus: boolean, at: Pick<Goal, "anchor" | "line"> = {}) => {
    goal.current = { key: fileKey(file), focus, ...at };
    if (covers) setChatView({ open: false });
    openTab(file);
  };

  /** Tabs that should close, once the Owner said what happens to their unsaved edits. */
  const [closing, setClosing] = useState<{ tabs: OpenTab[]; folder?: FolderRef } | null>(null);
  const close = (c: NonNullable<typeof closing>) => {
    setClosing(null);
    c.tabs.forEach((t) => closeFile(fileKey(t)));
    if (c.folder) removeFolder(c.folder);
    else removeTabs(c.tabs.map(fileKey));
  };
  const unsaved = (list: OpenTab[]) => list.filter((t) => isUnsaved(fileKey(t)));
  const askToClose = (c: NonNullable<typeof closing>) => (unsaved(c.tabs).length ? setClosing(c) : close(c));

  /** The chat is about the folder of the file in front, until the Owner chooses another folder there. */
  const [chosen, choose] = useState<{ folder: string; active: string | null } | null>(null);
  const about = chosen?.active === active ? chosen.folder : front && folderKey(front);
  const folder = folders.find((f) => folderKey(f) === about) ?? folders[0];
  const toFile = () => document.querySelector<HTMLElement>(".file--on :is(.cm-content, .file__preview)")?.focus();
  const closeChat = () => {
    const inside = !!document.activeElement?.closest(".chat");
    flushSync(() => setChatView({ open: false }));
    if (inside) toFile();
  };
  /** Adds the selected lines of a file, or all of it, to the question that is being written. */
  const addToChat = async (tab: OpenTab, whole = false) => {
    const file = fileOf(tab);
    if (!file.view) await file.open(tab.encoding);
    if (!file.view) return showTab(fileKey(tab)); // it says there why it has no text
    const at = chat.at[folderKey(tab)] ?? "", to = at && !at.startsWith("/") ? at : NEW;
    if (to === NEW) showInPane(tab, NEW);
    choose({ folder: folderKey(tab), active });
    setFull(!attach(draftKey(tab, to), tab, whole || isPage(tab) ? null : selectedLines(file.view.state)));
    openChat();
  };
  const [full, setFull] = useState(false);
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuItem[] } | null>(null);
  const linesMenu = (tab: OpenTab, x: number, y: number) => {
    const view = fileOf(tab).view!, { first, last } = selectedLines(view.state)!;
    const edit = (command: string) => () => { view.focus(); document.execCommand(command); };
    setMenu({ x, y, items: [
      { label: first === last ? `Add line ${first} to chat` : `Add lines ${first}-${last} to chat`, keys: "Ctrl+L", run: () => void addToChat(tab) },
      { label: "Copy", keys: "Ctrl+C", run: edit("copy") },
      ...(view.state.readOnly ? [] : [{ label: "Cut", keys: "Ctrl+X", run: edit("cut") }]),
    ] });
  };

  useKeys({
    j: () => (chat.open ? closeChat() : openChat()),
    l: () => (front ? void addToChat(front) : openChat()),
    p: () => { if (folders.length) setFinding(true); },
    s: () => {
      const file = front && fileOf(front);
      if (file && !file.get().compare) void file.save();
    },
    // The editor handles Ctrl+F itself; this is for the tree and the preview.
    f: () => {
      const file = front && fileOf(front);
      if (!file?.view || file.get().compare) return false;
      if (isPage(front!)) flushSync(() => setTab(active!, { view: "side" }));
      openSearchPanel(file.view);
    },
  });

  // A tab is read when it first comes to the front, and stays on the page from then on.
  const shown = tabs.filter((t) => fileKey(t) === active || fileOf(t).started);
  return (
    <div ref={page} className={["ws", chat.open && (covers ? "ws--covered" : "ws--chat")].filter(Boolean).join(" ")}
      style={{ "--tree-w": `${treeWidth}px`, "--chat-w": `${Math.min(chat.width, room)}px` } as React.CSSProperties}>
      <FolderPane names={names} onOpen={open} onFind={() => setFinding(true)}
        onCloseFolder={(folder) => askToClose({ tabs: tabs.filter((t) => folderKey(t) === folderKey(folder)), folder })} />
      <Grip name="Resize folder pane" width={treeWidth} least={TREE_MIN} usual={TREE_DEFAULT} onWidth={setTreeWidth} />
      <div className="ws__main" {...(covers && { inert: "" })}>
        <div className="ws__top">
          {tabs.length > 0 && <FileTabs tabs={tabs} active={active} names={names} onClose={(key) => askToClose({ tabs: tabs.filter((t) => fileKey(t) === key) })}
            onMenu={(tab, x, y) => setMenu({ x, y, items: [
              { label: "Add the file to chat", run: () => void addToChat(tab, true) },
              { label: "Close", run: () => askToClose({ tabs: [tab] }) },
            ] })} />}
          {!chat.open && <button type="button" className="btn btn--ghost ws__chat" aria-expanded={false} aria-keyshortcuts="Control+J" title="Ask about this folder (Ctrl+J)" onClick={openChat}><ChatIcon name="chat" />Chat</button>}
        </div>
        {watched(shown).map((group) => <Watch key={group.map(fileKey).join("\n")} tabs={group} />)}
        <div className="ws__files">
          {shown.map((t) => <FileView key={fileKey(t)} tab={t} folder={names.get(folderKey(t)) ?? ""} shown={fileKey(t) === active} goal={goal}
            onOpen={(f, anchor) => open(f, true, { anchor })} onChat={() => void addToChat(t)} onMenu={(x, y) => linesMenu(t, x, y)} />)}
          {!tabs.length && (
            <div className="ws__empty">
              <p>{folders.length ? <>Open a file from the tree, or press <kbd>Ctrl</kbd> <kbd>P</kbd> to find it by name.</> : "Open a folder to read and edit its files."}</p>
            </div>
          )}
        </div>
      </div>
      {chat.open && !covers && <Grip name="Resize chat" width={Math.min(chat.width, room)} least={CHAT_MIN} usual={CHAT_DEFAULT} onWidth={(w) => setChatWidth(w, room)} fromRight />}
      {chat.open && (
        <ChatPane folder={folder} folders={folders} names={names} onFolder={(key) => choose({ folder: key, active })} onLeave={toFile} onClose={closeChat}
          onPlace={(at, { path, line }: FilePlace) => {
            // Windows does not tell "Main.c" from "main.c": go to the tab that shows the file already.
            const same = tabs.filter((t) => folderKey(t) === folderKey(at) && t.path.toLowerCase() === path.toLowerCase());
            open(same.find((t) => t.path === path) ?? same[0] ?? { ...at, path }, true, { line });
          }} />
      )}
      {menu && <Menu {...menu} onClose={() => setMenu(null)} />}
      {full && (
        <Dialog title="The question is full" onCancel={() => setFull(false)}>
          <p>A question can hold {MOST_ATTACHMENTS} files or parts of files. Remove one before you add another.</p>
          <div><Button variant="primary" onClick={() => setFull(false)}>OK</Button></div>
        </Dialog>
      )}
      {finding && <FileFinder folders={folders} names={names} onClose={() => setFinding(false)} onOpen={(f) => { setFinding(false); open(f, true); }} />}
      {closing && (
        <UnsavedDialog tabs={unsaved(closing.tabs)} onClose={() => close(closing)}
          onStay={(tab) => { setClosing(null); if (tab) showTab(fileKey(tab)); }} />
      )}
    </div>
  );
}

/** Only the page of a Markdown file is shown, not its source. */
const isPage = (tab: OpenTab) => isMarkdown(tab.path) && (tab.view ?? "preview") === "preview";

/** How wide the element is; before it is on the page, how wide the window is. */
function useWidth(ref: React.RefObject<HTMLElement>): number {
  const [width, setWidth] = useState(window.innerWidth);
  useLayoutEffect(() => {
    const measure = () => setWidth(ref.current?.clientWidth || window.innerWidth);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [ref]);
  return width;
}

/** Runs an action for Ctrl and one of these letters, wherever the focus is on the page. With `false` the
 *  browser does what it does for this key. */
function useKeys(actions: Record<string, () => void | false>) {
  const latest = useRef(actions);
  latest.current = actions;
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      const action = e.ctrlKey && !e.altKey && !e.shiftKey ? latest.current[e.key.toLowerCase()] : undefined;
      if (!action || e.defaultPrevented) return;
      if (document.querySelector("dialog[open]") || action() !== false) e.preventDefault();
    };
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  }, []);
}

/** The service answers for one folder and at most 50 files at a time. */
function watched(tabs: OpenTab[]): OpenTab[][] {
  const folders = [...new Set(tabs.map(folderKey))].map((k) => tabs.filter((t) => folderKey(t) === k));
  return folders.flatMap((f) => Array.from({ length: Math.ceil(f.length / 50) }, (_, i) => f.slice(i * 50, (i + 1) * 50)));
}

/** Tells the open files what is on disk now. It never changes a text; the file only shows that there is something new. */
function Watch({ tabs }: { tabs: OpenTab[] }) {
  const { data, isError } = useFileStates(tabs[0], tabs.map((t) => t.path));
  useEffect(() => {
    data?.items.forEach((item, i) => fileOf(tabs[i]).seen(item, data.askedAt));
  }, [data]); // another list of tabs is another Watch
  return isError ? <p className="ws__unwatched" role="status">MAS cannot see changes on disk at the moment. Saving still never overwrites a newer version.</p> : null;
}

/** Drag, or use the arrow keys, to make a pane wider or narrower; double-click resets it. */
function Grip({ name, width, least, usual, onWidth, fromRight }: { name: string; width: number; least: number; usual: number; onWidth: (width: number) => void; fromRight?: boolean }) {
  const way = fromRight ? -1 : 1;
  const start = (e: React.PointerEvent) => {
    e.preventDefault();
    const x0 = e.clientX;
    const move = (ev: PointerEvent) => onWidth(width + way * (ev.clientX - x0));
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      document.body.classList.remove("resizing");
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    document.body.classList.add("resizing");
  };
  const key = (e: React.KeyboardEvent) => {
    const by = { ArrowLeft: -40, ArrowRight: 40 }[e.key];
    if (by) { e.preventDefault(); onWidth(width + way * by); }
  };
  return (
    <div className="ws__grip" role="separator" aria-orientation="vertical" aria-label={name} aria-valuenow={width} aria-valuemin={least} tabIndex={0}
      title="Drag to resize - double-click to reset" onPointerDown={start} onKeyDown={key} onDoubleClick={() => onWidth(usual)} />
  );
}
