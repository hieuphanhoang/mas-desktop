import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, idempotencyKey } from "../api/client";
import { useSaveTemplate } from "../api/queries";
import type { ProjectConfig } from "../api/types";
import { Button, ErrorNote } from "./ui";

/** Saves the team as the editor shows it, so that another folder can get the same one. `team` is null while its JSON is broken. */
export function SaveTemplate({ suggested, team, renamed, onClose }: {
  suggested: string;
  team: () => ProjectConfig | null;
  /** New agent ID to the one that the saved project knows. */
  renamed: Record<string, string>;
  onClose: () => void;
}) {
  const save = useSaveTemplate();
  const [name, setName] = useState(suggested);
  const taken = save.error instanceof ApiError && save.error.code === "name_taken";
  const submit = (replace: boolean) => {
    const config = team();
    if (config) save.mutate({ name: name.trim(), config, replace, renamed: Object.fromEntries(Object.entries(renamed).filter(([id]) => config.agents.some((a) => a.id === id))), key: idempotencyKey() });
  };
  if (save.data) {
    return (
      <div className="note note--ok" role="status">
        Saved as {save.data.name}. <Link to="/projects/quick">Quick Task</Link> offers this team for other folders. <button type="button" className="linklike" onClick={onClose}>Close</button>
      </div>
    );
  }
  return (
    <form className="panel form" aria-label="Save as template" onSubmit={(e) => { e.preventDefault(); submit(false); }}>
      <label className="field"><span>Name of the team</span>
        <input value={name} maxLength={80} required onChange={(e) => { setName(e.target.value); save.reset(); }} />
      </label>
      <ul className="muted small">
        <li><strong>Kept:</strong> roles, levels, who may call whom, the lead, models, effort, the name of each connection, and folders inside this project.</li>
        <li><strong>Not kept:</strong> keys, sessions, conversations, notes, scheduled requests, permissions, MCP servers, folders outside this project, and what you changed in the instruction files.</li>
      </ul>
      <ErrorNote error={save.error} />
      <div className="row">
        {taken
          ? <Button type="button" variant="primary" disabled={save.isPending} onClick={() => submit(true)}>Replace the saved team</Button>
          : <Button variant="primary" disabled={save.isPending || !name.trim()}>Save template</Button>}
        <Button type="button" onClick={onClose}>Cancel</Button>
      </div>
    </form>
  );
}
