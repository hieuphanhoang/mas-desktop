import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useFileLevels } from "../../api/queries";
import { fileKey, folderKey, type FileRef, type FolderRef } from "../../api/types";
import { openDirectories, treeRows, type TreeRow } from "../../lib/fileTree";
import { toggleDirectory, useWorkspace } from "../../lib/workspace";
import { Icon } from "../icons";

const ROW = 24;
/** Rows drawn above and below the part in view. */
const SPARE = 12;

/** All open folders in one tree. The tree itself has the focus; the row the keys act on is its active descendant. */
export function FileTree({ names, onOpen, onCloseFolder }: {
  names: Map<string, string>;
  /** focus: the Owner opened it with a key and wants to go on in the file. */
  onOpen: (file: FileRef, focus: boolean) => void;
  onCloseFolder: (folder: FolderRef) => void;
}) {
  const { folders, expanded, active, showHidden } = useWorkspace();
  const dirs = useMemo(() => openDirectories(folders, expanded), [folders, expanded]);
  const levels = useFileLevels(dirs);
  const rows = useMemo(
    () => treeRows(folders, names, expanded, new Map(dirs.map((d, i) => [fileKey(d), levels[i]])), showHidden),
    [folders, names, expanded, dirs, levels, showHidden],
  );
  const roots = useMemo(() => new Map(folders.map((f) => [folderKey(f), f.root.replace(/\/$/, "")])), [folders]);

  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [part, setPart] = useState({ top: 0, height: 0 });
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => setPart({ top: el.scrollTop, height: el.clientHeight }));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const indexOf = (key: string | null) => rows.findIndex((r) => r.key === key);
  const at = [indexOf(cursor), indexOf(active), 0].find((i) => i >= 0)!;
  const first = Math.max(0, Math.floor(part.top / ROW) - SPARE);
  const last = Math.min(rows.length, Math.ceil((part.top + (part.height || 800)) / ROW) + SPARE);

  const go = (i: number) => {
    const el = box.current;
    if (!rows[i] || !el) return;
    setCursor(rows[i].key);
    if (i * ROW < el.scrollTop) el.scrollTop = i * ROW;
    else if ((i + 1) * ROW > el.scrollTop + el.clientHeight) el.scrollTop = (i + 1) * ROW - el.clientHeight;
    // At once, not with the scroll event: the active row must be on the page.
    setPart({ top: el.scrollTop, height: el.clientHeight });
  };
  /** The nearest entry from i on, passing over notes. */
  const entry = (i: number, by: 1 | -1) => {
    while (rows[i]?.kind === "note") i += by;
    return i;
  };
  const isDirectory = (r: TreeRow) => r.kind === "folder" || r.kind === "directory";
  const act = (r: TreeRow, focus: boolean) => {
    if (isDirectory(r)) toggleDirectory(r.key);
    else if (r.kind === "file") onOpen(r.ref, focus);
  };

  const key = (e: React.KeyboardEvent) => {
    const row = rows[at];
    if (!row || e.ctrlKey || e.altKey || e.metaKey) return;
    switch (e.key) {
      case "ArrowDown": go(entry(at + 1, 1)); break;
      case "ArrowUp": go(entry(at - 1, -1)); break;
      case "Home": go(0); break;
      case "End": go(entry(rows.length - 1, -1)); break;
      case "ArrowRight":
        if (isDirectory(row) && !row.open) toggleDirectory(row.key);
        else if (rows[at + 1]?.parent === row.key) go(entry(at + 1, 1));
        break;
      case "ArrowLeft":
        if (row.open) toggleDirectory(row.key);
        else go(indexOf(row.parent));
        break;
      case "Enter": case " ": act(row, true); break;
      case "Delete": if (row.kind === "folder") onCloseFolder(row.ref); break;
      default: return;
    }
    e.preventDefault();
  };

  return (
    <div ref={box} className="tree" role="tree" aria-label="Folders" tabIndex={0} aria-activedescendant={rows[at] ? `${id}${at}` : undefined}
      onKeyDown={key} onScroll={(e) => setPart({ top: e.currentTarget.scrollTop, height: e.currentTarget.clientHeight })}>
      <div className="tree__rows" role="presentation" style={{ height: rows.length * ROW }}>
        {rows.slice(first, last).map((r, i) => {
          const n = first + i, place = { top: n * ROW, "--depth": r.level - 1 } as React.CSSProperties;
          if (r.kind === "note") return <div key={r.key} className="tree__row tree__row--note" role="presentation" style={place} title={r.name}>{r.name}</div>;
          const path = `${roots.get(folderKey(r.ref))}/${r.ref.path}`;
          return (
            <div key={r.key} id={`${id}${n}`} role="treeitem" aria-label={r.kind === "link" ? `${r.name}, link` : r.name} aria-level={r.level} aria-posinset={r.position} aria-setsize={r.siblings}
              aria-expanded={isDirectory(r) ? r.open : undefined} aria-selected={r.key === active}
              className={["tree__row", r.kind === "folder" && "tree__row--root", r.key === active && "tree__row--on", n === at && "tree__row--at", r.faint && "tree__row--faint"].filter(Boolean).join(" ")}
              style={place} title={r.kind === "link" ? `${path}\nA link; the Workspace does not follow links.` : r.kind === "other" ? `${path}\nThe Workspace does not open this.` : path}
              onClick={() => { setCursor(r.key); act(r, false); }}>
              {isDirectory(r) ? <Icon name="chevron" size={12} className="tree__fold" /> : <i className="tree__fold" />}
              <span className="tree__name">{r.name}</span>
              {r.kind === "link" && <span className="tree__kind">link</span>}
              {r.kind === "folder" && (
                <button type="button" className="tree__close" tabIndex={-1} aria-label={`Close folder ${r.name}`} title="Close this folder (Delete)"
                  onClick={(e) => { e.stopPropagation(); onCloseFolder(r.ref); }}><Icon name="close" size={12} /></button>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
