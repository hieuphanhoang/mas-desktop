import { useEffect, useId, useRef, useState } from "react";
import { useFindFiles } from "../../api/queries";
import { fileKey, folderKey, type FileRef } from "../../api/types";
import { baseName, dirName } from "../../lib/fileFacts";
import type { OpenFolder } from "../../lib/workspace";
import { ErrorNote } from "../ui";
import { Dialog } from "./Dialog";

const SHOWN = 50;

/** Finds a file by name in all open folders (Ctrl+P). */
export function FileFinder({ folders, names, onOpen, onClose }: {
  folders: OpenFolder[];
  names: Map<string, string>;
  onOpen: (file: FileRef) => void;
  onClose: () => void;
}) {
  const id = useId();
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("");
  const [at, setAt] = useState(0);
  /** Enter was pressed before the answer was there: open the best match once it is. */
  const enter = useRef(false);
  useEffect(() => {
    const timer = setTimeout(() => setAsked(text.trim()), 150);
    return () => clearTimeout(timer);
  }, [text]);

  const answers = useFindFiles(folders, asked);
  const waiting = text.trim() !== asked || answers.some((a) => a.isLoading);
  // The last list stays on the screen until the next answer is there.
  const last = useRef<FileRef[]>([]);
  if (!waiting) last.current = rank(asked, folders.map((f, i) => (answers[i].data?.items ?? []).map((path) => ({ project_id: f.project_id, folder_id: f.folder_id, path }))));
  const found = last.current;
  const cut = folders.filter((_, i) => answers[i].data?.truncated);

  useEffect(() => {
    if (!enter.current || waiting) return;
    enter.current = false;
    if (found[0]) onOpen(found[0]);
  });
  const chosen = useRef<HTMLLIElement>(null);
  useEffect(() => chosen.current?.scrollIntoView?.({ block: "nearest" }), [at]);

  const key = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") setAt(Math.min(at + 1, found.length - 1));
    else if (e.key === "ArrowUp") setAt(Math.max(at - 1, 0));
    else if (e.key === "Enter") {
      if (waiting) enter.current = true;
      else if (found[at]) onOpen(found[at]);
    } else return;
    e.preventDefault();
  };

  return (
    <Dialog title="Find a file" className="finder" onCancel={onClose}>
      <input className="finder__input" value={text} maxLength={200} placeholder="File name" spellCheck={false} role="combobox" aria-label="File name" aria-autocomplete="list"
        aria-expanded={found.length > 0} aria-controls={`${id}list`} aria-activedescendant={found[at] ? `${id}${at}` : undefined}
        onChange={(e) => { setText(e.target.value); setAt(0); enter.current = false; }} onKeyDown={key} />
      {answers.map((a, i) => a.error ? <div key={folderKey(folders[i])}><p className="ws__failed">{names.get(folderKey(folders[i]))}</p><ErrorNote error={a.error} /></div> : null)}
      <ul className="finder__list" id={`${id}list`} role="listbox" aria-label="Files found">
        {found.map((f, i) => (
          <li key={fileKey(f)} id={`${id}${i}`} ref={i === at ? chosen : undefined} role="option" aria-selected={i === at} className={i === at ? "finder__file finder__file--on" : "finder__file"}
            onMouseDown={(e) => e.preventDefault()} onClick={() => onOpen(f)}>
            <span className="finder__name">{baseName(f.path)}</span>
            <span className="finder__dir">{dirName(f.path)}</span>
            <span className="finder__folder">{names.get(folderKey(f))}</span>
          </li>
        ))}
      </ul>
      <p className="finder__hint" role="status">
        {!text.trim() ? "Type a part of the name. Hidden folders are not searched."
          : waiting ? "Searching..."
          : !found.length && !answers.some((a) => a.error) ? "No file with this name in the open folders."
          : cut.length ? `More files than the search reads in ${cut.map((f) => names.get(folderKey(f))).join(", ")}: some can be missing here.`
          : "Enter opens the file."}
      </p>
    </Dialog>
  );
}

/** One list out of the answers of all folders, best first: a name that is, or starts with, the text comes
 *  before the rest; within that the folders take turns, in the order the service gave. */
export function rank(q: string, answers: FileRef[][]): FileRef[] {
  const text = q.toLowerCase();
  const score = ({ path }: FileRef) => {
    const name = baseName(path).toLowerCase();
    return name === text ? 0 : name.startsWith(text) ? 1 : 2;
  };
  const longest = Math.max(0, ...answers.map((a) => a.length));
  const turns = Array.from({ length: longest }, (_, i) => answers.flatMap((a) => a.slice(i, i + 1))).flat();
  return turns.map((f) => ({ f, s: score(f) })).sort((a, b) => a.s - b.s).slice(0, SHOWN).map(({ f }) => f);
}
