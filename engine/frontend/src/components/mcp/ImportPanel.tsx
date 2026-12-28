import { useState } from "react";
import { idempotencyKey } from "../../api/client";
import { useImportMcpServers, useMcpImports, type McpImportItem } from "../../api/mcp";
import { Button, Empty, ErrorNote, Loading, Pill } from "../ui";
import { Exact, secretText } from "./parts";

/** Copies servers from the settings of Claude and Codex. The files are read when this opens and never changed. */
export function ImportPanel({ onDone }: { onDone: (copied: number) => void }) {
  const found = useMcpImports();
  const copy = useImportMcpServers();
  const [chosen, setChosen] = useState<Record<string, string[]>>({}); // import_id -> values to treat as secret too
  const count = Object.keys(chosen).length;
  const toggle = (id: string) => setChosen(({ [id]: was, ...rest }) => (was ? rest : { ...rest, [id]: [] }));
  const submit = () => copy.mutate(
    { items: Object.entries(chosen).map(([import_id, secret]) => ({ import_id, secret })), key: idempotencyKey() },
    { onSuccess: (items) => onDone(items.length), onError: () => { setChosen({}); void found.refetch(); } });
  return (
    <div className="panel mcp" role="group" aria-label="Import servers">
      <p className="muted small">MAS reads these settings only now and changes nothing in them. A copied server is not approved, and later changes in Claude or Codex do not reach it.</p>
      <ErrorNote error={found.error} />
      {found.isLoading && <Loading />}
      {found.data?.length === 0 && <Empty>MAS found no settings of Claude or Codex on this computer.</Empty>}
      {found.data?.map((source) => (
        <section key={`${source.label}/${source.path}`} aria-label={source.label}>
          <strong>{source.label}</strong> <code className="muted">{source.path}</code>
          {source.problem && <div className="note note--bad small">{source.problem}</div>}
          {!source.problem && source.items.length === 0 && <div className="muted small">No servers in it.</div>}
          <ul className="mcp__import">
            {source.items.map((item) => (
              <Item key={item.import_id} item={item} marked={chosen[item.import_id]} onToggle={() => toggle(item.import_id)}
                onMark={(secret) => setChosen((all) => ({ ...all, [item.import_id]: secret }))} />
            ))}
          </ul>
        </section>
      ))}
      <ErrorNote error={copy.error} />
      <div className="row">
        <Button variant="primary" disabled={!count || copy.isPending} onClick={submit}>{copy.isPending ? "Copying..." : count === 1 ? "Copy 1 server" : `Copy ${count} servers`}</Button>
        <Button onClick={() => onDone(0)}>Cancel</Button>
      </div>
    </div>
  );
}

function Item({ item, marked, onToggle, onMark }: { item: McpImportItem; marked: string[] | undefined; onToggle: () => void; onMark: (secret: string[]) => void }) {
  return (
    <li>
      <label className="check">
        <input type="checkbox" checked={!!marked} disabled={!!item.problem} onChange={onToggle} />
        <span><strong>{item.original_name}</strong>{item.name !== item.original_name && <span className="muted"> becomes {item.name}</span>} {item.already_listed && <Pill tone="info">already in MAS</Pill>}</span>
      </label>
      <div className="mcp__sub">
        {(item.command || item.address) && <Exact server={item} />}
        {item.folder && <div className="small">Folder <code>{item.folder}</code></div>}
        {item.problem && <div className="note note--warn small">{item.problem}</div>}
        {item.values.map((v) => (
          <div key={v.name} className="small">
            <code>{v.name}</code> {v.secret ? <span className="muted">({v.hint === null ? "secret, enter its value after the copy" : secretText(v.hint)})</span> : (
              <>= <code>{v.value || '""'}</code>{marked && (
                <label className="nowrap"> <input type="checkbox" checked={marked.includes(v.name)} onChange={(e) => onMark(e.target.checked ? [...marked, v.name] : marked.filter((n) => n !== v.name))} aria-label={`${v.name} is secret`} /> secret</label>
              )}</>
            )}
          </div>
        ))}
      </div>
    </li>
  );
}
