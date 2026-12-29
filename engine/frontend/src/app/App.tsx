import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useTheme } from "./theme";
import { ensureSession, onSessionChange, sessionRefused } from "../api/client";
import { useAttention, useInbox } from "../api/queries";
import type { AttentionList, Inbox } from "../api/types";
import { ProjectsPage } from "../pages/ProjectsPage";
import { QuickTaskPage } from "../pages/QuickTaskPage";
import { AgentsPage } from "../pages/AgentsPage";
import { ThreadsPage } from "../pages/ThreadsPage";
import { InboxPage } from "../pages/InboxPage";
import { ConnectionsPage } from "../pages/ConnectionsPage";
import { McpServersPage } from "../pages/McpServersPage";
import { WorkspacePage } from "../pages/WorkspacePage";
import { Glyph, Icon } from "../components/icons";

const queryClient = new QueryClient({
  // The service is on this computer: requests go on when Windows has no network.
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 5_000, networkMode: "always" }, mutations: { networkMode: "always" } },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Shell />
      </BrowserRouter>
    </QueryClientProvider>
  );
}

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return <time className="mono" dateTime={now.toISOString()}>{now.toLocaleTimeString(undefined, { hour12: false })}</time>;
}

/** The top bar's count of open ASKs and of work that needs attention. It is only a total when every log and
 *  the last page were read; otherwise it is shown as a lower bound and says why (AGENT-010 #4). */
export function ownerCount(inbox: Inbox | undefined, failed: boolean, attention?: AttentionList, attentionFailed = false): { value: string; label: string; title: string; partial: boolean } {
  if (!inbox) return failed
    ? { value: "?", label: "inbox unavailable", title: "The inbox could not be read", partial: true }
    : { value: "-", label: "for the owner", title: "Reading the inbox", partial: false };
  const n = inbox.items.length;
  const unread = inbox.sources.filter((s) => s.freshness.state !== "current").length;
  const more = inbox.next_cursor != null;
  const stopped = attention?.items.length ?? 0;
  const why = [
    more && `more than ${n} are waiting; the Inbox lists the first ${n}`,
    unread && `${unread} ${unread === 1 ? "log" : "logs"} could not be read, so questions there are not counted`,
    attention?.next_cursor != null && `more than ${stopped} need attention`,
    attentionFailed && "work that needs attention could not be read",
  ].filter(Boolean);
  const what = `Open ASK threads waiting for you${stopped ? `, and ${stopped} that ${stopped === 1 ? "needs" : "need"} attention` : ""}, all projects`;
  return {
    value: why.length ? `${n + stopped}+` : String(n + stopped),
    label: unread ? "for the owner - logs unread" : "for the owner",
    title: why.length ? `${what}: ${why.join("; ")}` : what,
    partial: why.length > 0,
  };
}

/** Sticky top bar: brand, what waits for the Owner across all projects, the local clock. */
function TopBar() {
  const inbox = useInbox();
  const attention = useAttention();
  const c = ownerCount(inbox.data, inbox.isError, attention.data, attention.isError);
  return (
    <header className="top">
      <div className="top__brand">
        <span className="top__title">MAS</span>
        <span className="top__sub">multi-agent system</span>
      </div>
      <div className="stats">
        <Link to="/inbox" className={`stat stat--ask stat--link ${c.partial ? "stat--partial" : ""}`} title={c.title}>
          <b>{c.value}</b><span>{c.label}</span>
        </Link>
        <div className="stat stat--clock"><b><Clock /></b><span>local time</span></div>
      </div>
    </header>
  );
}

/** The engine knows this page no longer, or never did. A session opened in any tab serves this one too, so
 *  the page keeps asking and stays as it is, unsaved text included. */
function SessionNotice() {
  const qc = useQueryClient();
  const refused = useSyncExternalStore(onSessionChange, sessionRefused);
  const was = useRef(refused);
  useEffect(() => {
    if (was.current && !refused) void qc.invalidateQueries();
    was.current = refused;
    if (!refused) return;
    const t = setInterval(() => void ensureSession().catch(() => undefined), 3000);
    return () => clearInterval(t);
  }, [refused, qc]);
  if (!refused) return null;
  return (
    <div className="note note--warn" role="alert">
      <strong>MAS does not know this page.</strong> It was restarted, or the page was not opened from its start address.
      Run <code>mas web</code> again: it opens a new page, and this one continues by itself.
    </div>
  );
}

function Shell() {
  const { theme, toggle } = useTheme();
  return (
    <div className="shell">
      <aside className="rail">
        <div className="brand" aria-hidden="true">
          <span className="brand__logo"><Glyph harness="owner" size={22} /></span>
        </div>
        <nav className="nav" aria-label="Main">
          <NavLink to="/workspace"><Icon name="workspace" />Workspace</NavLink>
          <NavLink to="/projects"><Icon name="projects" />Projects</NavLink>
          <NavLink to="/agents"><Icon name="agents" />Agents</NavLink>
          <NavLink to="/threads"><Icon name="threads" />Threads</NavLink>
          <NavLink to="/inbox"><Icon name="inbox" />Inbox</NavLink>
          <NavLink to="/connections"><Icon name="connections" />Connections</NavLink>
          <NavLink to="/mcp-servers"><Icon name="mcp" />MCP servers</NavLink>
        </nav>
        <div className="rail__foot">
          <button className="btn btn--ghost btn--icon" onClick={toggle} aria-label="Toggle theme" title={theme === "dark" ? "Light theme" : "Dark theme"}>
            <Icon name={theme === "dark" ? "sun" : "moon"} />
          </button>
        </div>
      </aside>
      <div className="shell__main">
      <TopBar />
      <SessionNotice />
      <main className="shell__body">
        <Routes>
          <Route path="/" element={<Navigate to="/projects" replace />} />
          <Route path="/workspace" element={<WorkspacePage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/quick" element={<QuickTaskPage />} />
          <Route path="/projects/:projectId" element={<ProjectsPage />} />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/agents/:projectId" element={<AgentsPage />} />
          <Route path="/threads" element={<ThreadsPage />} />
          <Route path="/threads/:projectId" element={<ThreadsPage />} />
          <Route path="/threads/:projectId/:logId/:threadId" element={<ThreadsPage />} />
          <Route path="/inbox" element={<InboxPage />} />
          <Route path="/connections" element={<ConnectionsPage />} />
          <Route path="/mcp-servers" element={<McpServersPage />} />
          {["/harnesses", "/capabilities"].map((old) => <Route key={old} path={old} element={<Navigate to="/connections" replace />} />)}
        </Routes>
      </main>
      </div>
    </div>
  );
}
