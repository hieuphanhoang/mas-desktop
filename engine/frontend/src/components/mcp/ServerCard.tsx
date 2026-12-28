import { useState } from "react";
import { Link } from "react-router-dom";
import { idempotencyKey } from "../../api/client";
import { useApproveMcpServer, useDeleteMcpServer, useTestMcpServer, type McpServer } from "../../api/mcp";
import { Icon } from "../icons";
import { Button, ErrorNote, Pill, fmtTime } from "../ui";
import { Effect, Exact, secretText } from "./parts";
import { ServerForm } from "./ServerForm";

export function ServerCard({ s }: { s: McpServer }) {
  const test = useTestMcpServer(s.server_id);
  const [open, setOpen] = useState<"approve" | "edit" | "delete" | null>(null);
  const local = s.kind === "local";
  const t = s.last_test;
  return (
    <article className="card mcp" aria-label={s.name}>
      <div className="mcp__head">
        <h3 className="mcp__name">{s.name}</h3>
        {s.problem ? <Pill tone="bad">cannot start</Pill> : s.approved_at ? <Pill tone="ok">approved</Pill> : <Pill tone="warn">not approved</Pill>}
        <Pill tone="off">{local ? "local program" : "remote"}</Pill>
      </div>
      {s.problem && <div className="note note--bad small">{s.problem}</div>}
      {open === "edit" ? <ServerForm server={s} onDone={() => { test.reset(); setOpen(null); }} /> : (
        <>
          <Exact server={s} />
          <dl className="facts mcp__facts">
            {s.folder && <><dt>Folder</dt><dd><code>{s.folder}</code></dd></>}
            {s.values.length > 0 && (
              <><dt>{local ? "Variables" : "Headers"}</dt><dd>{s.values.map((v) => (
                <div key={v.name}><code>{v.name}</code> {v.secret ? <span className="muted">({secretText(v.hint)})</span> : <>= <code>{v.value || '""'}</code></>}</div>
              ))}</dd></>
            )}
            <dt>Used by</dt><dd>{s.agents.length ? <Users s={s} /> : "no agent yet"}</dd>
            {s.approved_at && <><dt>Approved</dt><dd>{fmtTime(s.approved_at)}</dd></>}
          </dl>
          {s.warnings.map((text) => <div key={text} className="note note--warn small">{text}</div>)}
          {open === "approve" && !s.approved_at && <Approve s={s} onDone={() => setOpen(null)} />}
          {test.isPending ? <div className="note small" role="status">{local ? "Starting the program and reading its tools. The first start can take a minute if it downloads something." : "Calling the server and reading its tools."}</div> : t && (
            <div className={`note note--${t.ok ? "ok" : "bad"} small`} role="status">
              {t.detail} <span className="muted nowrap">{fmtTime(t.tested_at)}</span>
              {t.server_name && <div className="muted">It calls itself {t.server_name}{t.server_version && ` ${t.server_version}`} and speaks MCP {t.protocol_version}.</div>}
              {t.stderr && <details open={!t.ok}><summary>Messages of the program</summary><pre className="mcp__stderr">{t.stderr}</pre></details>}
            </div>
          )}
          <ErrorNote error={test.error} />
          {s.tools.length > 0 && (
            <details>
              <summary>{s.tools.length === 1 ? "1 tool" : `${s.tools.length} tools`}</summary>
              <p className="muted small">What a tool may do is what the server says about it. MAS cannot check that.</p>
              <ul className="mcp__tools">
                {s.tools.map((tool) => (
                  <li key={tool.name}>
                    <div className="row"><code>{tool.name}</code><Effect tool={tool} /></div>
                    {tool.description && <div className="muted small mcp__clip" title={tool.description}>{tool.description}</div>}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {open === "delete" && <Delete s={s} onCancel={() => setOpen(null)} />}
          {!open && (
            <div className="row">
              {s.approved_at
                ? <Button disabled={test.isPending || !!s.problem} onClick={() => test.mutate(idempotencyKey())}><Icon name="check" size={15} />{test.isPending ? "Testing..." : "Test"}</Button>
                : <Button variant="primary" onClick={() => setOpen("approve")}>Review and approve</Button>}
              <Button disabled={test.isPending} onClick={() => setOpen("edit")}>Edit</Button>
              <Button variant="danger" disabled={test.isPending} onClick={() => setOpen("delete")}>Delete</Button>
            </div>
          )}
        </>
      )}
    </article>
  );
}

function Users({ s }: { s: McpServer }) {
  return <>{s.agents.map((a, i) => <span key={`${a.project_id}/${a.agent_id}`}>{i > 0 && ", "}<Link to={`/agents/${a.project_id}`}>{a.agent_name}</Link> <span className="muted">({a.project_name})</span></span>)}</>;
}

/** The digest was read together with what is on the screen, so exactly that is approved. */
function Approve({ s, onDone }: { s: McpServer; onDone: () => void }) {
  const approve = useApproveMcpServer(s.server_id);
  const secrets = s.values.filter((v) => v.secret).map((v) => v.name);
  const [seen] = useState(s.digest); // a change by another page needs another look
  return (
    <div className="note note--warn small mcp__approve" role="group" aria-label={`Approve ${s.name}`}>
      {s.kind === "local" ? (
        <>
          <p><strong>This program runs on your computer with your rights.</strong> It can read and change your files and use the network. Approve it only if you trust its maker.</p>
          <p>MAS and the agents you choose will start exactly the program above, with each line as one argument{s.folder && ", in the folder above"}{secrets.length > 0 && <>, and give it {secrets.join(", ")}</>}.</p>
          <p>MAS asks again when this command changes. It does not notice when the program itself is updated, for example a package that npx downloads.</p>
        </>
      ) : (
        <>
          <p><strong>This server is run by someone else.</strong> It sees everything that an agent sends to its tools{secrets.length > 0 && <>, and gets {secrets.join(", ")}</>}. Its answers reach the agent. Approve it only if you trust its owner.</p>
          <p>MAS asks again when the address or a header changes. It does not notice when the server itself changes.</p>
        </>
      )}
      {seen !== s.digest && <p><strong>This server was changed in the meantime. Close this and look at it again.</strong></p>}
      <ErrorNote error={approve.error} />
      <div className="row">
        <Button variant="primary" disabled={approve.isPending || seen !== s.digest} onClick={() => approve.mutate({ digest: seen, key: idempotencyKey() }, { onSuccess: onDone })}>
          {s.kind === "local" ? "Approve this command" : "Approve this address"}
        </Button>
        <Button onClick={onDone}>Not now</Button>
      </div>
    </div>
  );
}

function Delete({ s, onCancel }: { s: McpServer; onCancel: () => void }) {
  const remove = useDeleteMcpServer(s.server_id);
  return (
    <div className="note note--bad small" role="group" aria-label={`Delete ${s.name}`}>
      Delete this server{s.values.some((v) => v.secret) && " and its secrets"}? {s.agents.length > 0 && <>These agents lose it with their next run: <Users s={s} />.</>}
      <ErrorNote error={remove.error} />
      <div className="row mcp__actions">
        <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(idempotencyKey())}>Delete now</Button>
        <Button onClick={onCancel}>Keep it</Button>
      </div>
    </div>
  );
}
