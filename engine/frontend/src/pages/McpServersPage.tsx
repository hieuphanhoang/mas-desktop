import { useState } from "react";
import { useMcpServers } from "../api/mcp";
import { Icon } from "../components/icons";
import { ImportPanel } from "../components/mcp/ImportPanel";
import { ServerCard } from "../components/mcp/ServerCard";
import { ServerForm } from "../components/mcp/ServerForm";
import "../components/mcp/mcp.css";
import { Button, Empty, ErrorNote, Loading } from "../components/ui";

/** The Owner's list of MCP servers. Which agent gets which one is chosen on the Agents page. */
export function McpServersPage() {
  const list = useMcpServers();
  const [open, setOpen] = useState<"add" | "import" | null>(null);
  const [copied, setCopied] = useState(0);
  const show = (what: "add" | "import") => { setCopied(0); setOpen(what); };
  return (
    <section>
      <h1 className="h1">MCP servers</h1>
      <p className="muted mcp__intro">
        An MCP server gives agents more tools, for example for a database or a web service. MAS starts or calls a server only after you approve
        its exact command or address. An agent gets only the servers you choose for it on the Agents page.
      </p>
      <ErrorNote error={list.error} />
      {list.isLoading && <Loading />}
      {list.data && (
        <>
          {!open && (
            <div className="row mcp__bar">
              <Button variant="primary" onClick={() => show("add")}><Icon name="plus" size={15} />Add server</Button>
              <Button onClick={() => show("import")}>Import from Claude or Codex</Button>
            </div>
          )}
          {open === "add" && <div className="mcp__bar"><ServerForm onDone={() => setOpen(null)} /></div>}
          {open === "import" && <div className="mcp__bar"><ImportPanel onDone={(count) => { setCopied(count); setOpen(null); }} /></div>}
          {copied > 0 && <div className="note note--ok small mcp__bar" role="status">{copied === 1 ? "1 server was copied." : `${copied} servers were copied.`} Look at each one below and approve it before an agent can use it.</div>}
          {list.data.length === 0 && !open && <Empty>No MCP server yet. Agents work without one.</Empty>}
          <div className="mcp__list">{list.data.map((s) => <ServerCard key={s.server_id} s={s} />)}</div>
        </>
      )}
    </section>
  );
}
