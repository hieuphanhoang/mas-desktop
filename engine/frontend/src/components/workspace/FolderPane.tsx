import { useCallback, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { keys, useOpenFolder, useProject } from "../../api/queries";
import { folderKey, type FileRef, type FolderRef } from "../../api/types";
import { LOCAL_ROOT_RE, ROOT_HELP, normalizeRoot } from "../../lib/projectConfig";
import { addFolder, setShowHidden, useWorkspace } from "../../lib/workspace";
import { Icon } from "../icons";
import { ProjectPicker } from "../ProjectPicker";
import { Button, ErrorNote } from "../ui";
import { FileTree } from "./FileTree";

/** The left side: every open folder in one tree, and the ways to open another one. */
export function FolderPane({ names, onOpen, onFind, onCloseFolder }: {
  names: Map<string, string>;
  onOpen: (file: FileRef, focus: boolean) => void;
  onFind: () => void;
  onCloseFolder: (folder: FolderRef) => void;
}) {
  const { folders, showHidden } = useWorkspace();
  const qc = useQueryClient();
  const refresh = useCallback(() => void qc.invalidateQueries({ queryKey: keys.levels }), [qc]);
  // Another program may have added or removed files while the Owner was there.
  useEffect(() => {
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [refresh]);

  const [form, setForm] = useState<"path" | "project" | null>(null);
  const [failed, setFailed] = useState<{ root: string; error: unknown }[]>([]);
  const opening = useOpenFolder();
  /** Opens each folder through the service; the ones that did not work are listed with the reason. */
  const open = async (roots: string[]) => {
    const problems: typeof failed = [];
    for (const root of roots.map(normalizeRoot)) {
      try {
        const { project_id, folder_id } = await opening.mutateAsync(root);
        addFolder({ project_id, folder_id, root });
      } catch (error) {
        problems.push({ root, error });
      }
    }
    setFailed(problems);
    return !problems.length;
  };
  const choose = async () => {
    if (!window.masDesktop) return setForm(form === "path" ? null : "path");
    setForm(null);
    try {
      await open(await window.masDesktop.pickFolders());
    } catch (error) {
      setFailed([{ root: "", error }]);
    }
  };

  return (
    <section className="ws__folders" aria-label="Open folders">
      <div className="ws__bar">
        <h1 className="ws__title">Folders</h1>
        <button type="button" className="btn btn--ghost btn--icon" onClick={onFind} disabled={!folders.length} aria-label="Find a file" title="Find a file (Ctrl+P)"><Icon name="search" size={16} /></button>
        <button type="button" className="btn btn--ghost btn--icon" onClick={refresh} disabled={!folders.length} aria-label="Refresh folders" title="Read the folders again"><Icon name="refresh" size={16} /></button>
      </div>
      <div className="ws__add">
        <div className="row">
          <Button onClick={() => void choose()} disabled={opening.isPending} aria-expanded={window.masDesktop ? undefined : form === "path"}>
            {opening.isPending ? "Opening..." : "Open folder"}
          </Button>
          <Button variant="ghost" onClick={() => setForm(form === "project" ? null : "project")} aria-expanded={form === "project"}>From a project</Button>
        </div>
        {form === "path" && <PathForm busy={opening.isPending} onOpen={async (root) => { if (await open([root])) setForm(null); }} />}
        {form === "project" && <ProjectFolders />}
        {failed.map((f) => <div key={f.root}><p className="ws__failed">{f.root ? <>Could not open <code>{f.root}</code></> : "The folder dialog did not open"}</p><ErrorNote error={f.error} /></div>)}
      </div>
      {folders.length ? <FileTree names={names} onOpen={onOpen} onCloseFolder={onCloseFolder} /> : <p className="ws__hint">No folder is open. MAS writes nothing into a folder when it opens it.</p>}
      <label className="ws__hidden check" title="Build output, dependencies and Git data">
        <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} />
        <span>Show hidden</span>
      </label>
    </section>
  );
}

function PathForm({ busy, onOpen }: { busy: boolean; onOpen: (root: string) => void }) {
  const [path, setPath] = useState("");
  const [wrong, setWrong] = useState(false);
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const ok = LOCAL_ROOT_RE.test(normalizeRoot(path));
    setWrong(!ok);
    if (ok) onOpen(path);
  };
  return (
    <form className="form" onSubmit={submit}>
      <label className="field">
        <span>Folder path</span>
        <input value={path} onChange={(e) => setPath(e.target.value)} placeholder="D:/projects/app" spellCheck={false} autoFocus />
      </label>
      {wrong && <div className="note note--warn" role="alert">{ROOT_HELP}</div>}
      <div><Button variant="primary" type="submit" disabled={busy || !path.trim()}>Open</Button></div>
    </form>
  );
}

/** Folders that a project already registers; opening one asks nothing of the service. */
function ProjectFolders() {
  const { folders } = useWorkspace();
  const [id, setId] = useState<string>();
  const project = useProject(id);
  const open = new Set(folders.map(folderKey));
  return (
    <div className="form">
      <ProjectPicker value={id} onChange={setId} />
      <ErrorNote error={project.error} />
      <ul className="ws__choices">
        {id && project.data?.config.folders.map((f) => (
          <li key={f.id}>
            <button type="button" className="linklike" disabled={open.has(`${id}/${f.id}`)} onClick={() => addFolder({ project_id: id, folder_id: f.id, root: f.path })}>{f.path}</button>
            {open.has(`${id}/${f.id}`) && <span className="muted"> open</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}
