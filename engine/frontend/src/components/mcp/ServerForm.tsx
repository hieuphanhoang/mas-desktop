import { useState } from "react";
import { idempotencyKey } from "../../api/client";
import { useSaveMcpServer, type McpServer, type SaveMcpServerRequest } from "../../api/mcp";
import { Icon } from "../icons";
import { Button, ErrorNote } from "../ui";

interface Row { id: number; name: string; value: string; secret: boolean; stored: string | null }

let nextRow = 1;
const row = (over: Partial<Row> = {}): Row => ({ id: nextRow++, name: "", value: "", secret: false, stored: null, ...over });

/** Add a server, or change one. A stored secret is never shown; an empty field keeps it. */
export function ServerForm({ server, onDone }: { server?: McpServer; onDone: () => void }) {
  const save = useSaveMcpServer(server?.server_id);
  const [kind, setKind] = useState<"local" | "remote">(server?.kind ?? "local");
  const [name, setName] = useState(server?.name ?? "");
  const [command, setCommand] = useState(server?.command ?? "");
  const [args, setArgs] = useState(server?.arguments.join("\n") ?? "");
  const [folder, setFolder] = useState(server?.folder ?? "");
  const [address, setAddress] = useState(server?.address ?? "");
  const [rows, setRows] = useState<Row[]>(() => (server?.values ?? []).map((v) => row({ name: v.name, value: v.value ?? "", secret: v.secret, stored: v.hint })));
  const local = kind === "local";
  const moved = !local && !!server && address.trim().replace(/\/$/, "") !== server.address;
  const change = (id: number, over: Partial<Row>) => setRows((all) => all.map((r) => (r.id === id ? { ...r, ...over } : r)));

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const values = rows.map((r) => ({ name: r.name.trim(), secret: r.secret, ...(r.secret && r.value === "" ? {} : { value: r.value }) }));
    const body: SaveMcpServerRequest = local
      ? { name: name.trim(), kind, command: command.trim(), arguments: args.trim() ? args.replace(/\n+$/, "").split("\n") : [], folder: folder.trim() || null, values }
      : { name: name.trim(), kind, address: address.trim(), values };
    save.mutate({ body, key: idempotencyKey() }, { onSuccess: onDone });
  };

  return (
    <form className={server ? "form" : "panel form"} aria-label={server ? `Edit ${server.name}` : "Add server"} onSubmit={submit}>
      <div className="grid2">
        <label className="field"><span>Name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={32} pattern="[A-Za-z]([A-Za-z0-9\-]*[A-Za-z0-9])?" placeholder="notes" spellCheck={false} />
          <span className="muted small">Letters, digits and -. The agent sees it in the names of the tools.</span>
        </label>
        <label className="field"><span>Kind</span>
          <select value={kind} onChange={(e) => setKind(e.target.value as "local" | "remote")}>
            <option value="local">Program on this computer</option>
            <option value="remote">Remote address (HTTP)</option>
          </select>
        </label>
        {local ? (
          <>
            <label className="field"><span>Program</span>
              <input value={command} onChange={(e) => setCommand(e.target.value)} required maxLength={1000} placeholder="npx" spellCheck={false} />
              <span className="muted small">Only the program: a name such as npx, uvx or node, or a full path.</span>
            </label>
            <label className="field"><span>Working folder (optional)</span>
              <input value={folder} onChange={(e) => setFolder(e.target.value)} maxLength={1000} spellCheck={false} />
              <span className="muted small">Without one the server starts in the folder of the agent, and for an agy agent in a folder of MAS. Claude and agy agents cannot use a server with a folder of its own.</span>
            </label>
            <label className="field span2"><span>Arguments, one per line</span>
              <textarea rows={4} value={args} onChange={(e) => setArgs(e.target.value)} placeholder={"-y\n@example/notes-server"} spellCheck={false} />
              <span className="muted small">No quotes are needed around spaces. Do not enter keys here: other programs can read arguments. Use a secret variable.</span>
            </label>
          </>
        ) : (
          <label className="field span2"><span>Address</span>
            <input value={address} onChange={(e) => setAddress(e.target.value)} required maxLength={2000} placeholder="https://example.com/mcp" spellCheck={false} />
            <span className="muted small">Plain http:// works only for this computer and your own network.</span>
          </label>
        )}
      </div>
      <fieldset className="field">
        <span>{local ? "Variables" : "Headers"}</span>
        <span className="muted small">{local ? "The server gets these environment variables." : "For example Authorization with the value Bearer and your key, as a secret."} Secret values go to Windows Credential Manager, and MAS never shows them again.</span>
        {rows.map((r) => {
          const keeps = r.secret && r.stored !== null && !moved;
          return (
            <div className="mcp__value" key={r.id}>
              <input aria-label="Name" value={r.name} onChange={(e) => change(r.id, { name: e.target.value, stored: null })} required maxLength={128} placeholder={local ? "NOTES_TOKEN" : "Authorization"} spellCheck={false} />
              <input aria-label={`Value of ${r.name || "the new entry"}`} type={r.secret ? "password" : "text"} value={r.value} onChange={(e) => change(r.id, { value: e.target.value })}
                required={r.secret && !keeps} maxLength={4000} autoComplete="new-password" spellCheck={false}
                placeholder={keeps ? (r.stored ? `stored, ends with ${r.stored}` : "stored") : r.secret && moved && r.stored !== null ? "enter it again" : ""} />
              <label className="field--inline field"><input type="checkbox" checked={r.secret} onChange={(e) => change(r.id, { secret: e.target.checked })} />Secret</label>
              <Button type="button" variant="ghost" className="btn--icon" aria-label={`Remove ${r.name || "this entry"}`} onClick={() => setRows((all) => all.filter((other) => other.id !== r.id))}><Icon name="close" size={15} /></Button>
            </div>
          );
        })}
        <div><Button type="button" onClick={() => setRows((all) => [...all, row({ secret: !local })])}><Icon name="plus" size={15} />{local ? "Add variable" : "Add header"}</Button></div>
      </fieldset>
      {moved && rows.some((r) => r.secret && r.stored !== null) && <div className="note note--warn small">Enter the secrets again: MAS sends a stored secret only to the address it was entered for.</div>}
      <ErrorNote error={save.error} />
      <div className="row">
        <Button variant="primary" disabled={save.isPending}>{save.isPending ? "Saving..." : "Save"}</Button>
        <Button type="button" onClick={onDone}>Cancel</Button>
        <span className="muted small">{server ? "A changed definition needs your approval again. A new name or secret value does not." : "Saving starts nothing."}</span>
      </div>
    </form>
  );
}
