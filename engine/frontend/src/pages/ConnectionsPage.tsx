import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { idempotencyKey } from "../api/client";
import {
  useCapabilities, useConnectionStatus, useConnections, useCreateConnection, useDeleteConnection, useOpenSignIn, useTestConnection, useUpdateConnection,
} from "../api/queries";
import type { AdapterCapability, Connection, ConnectionStatus, ConnectionTest } from "../api/types";
import { AgentTypes } from "../components/AgentTypes";
import { Glyph, Icon, type Harness } from "../components/icons";
import { Button, Empty, ErrorNote, Loading, Pill } from "../components/ui";
import { Usage } from "../components/Usage";
import { OPENCODE_MODEL, PROVIDERS, type Provider } from "../lib/connections";

const STATES: Record<ConnectionStatus["state"], [string, "ok" | "warn" | "bad" | "off"]> = {
  ready: ["ready", "ok"], sign_in_needed: ["not signed in", "warn"], not_installed: ["not installed", "off"],
  unsupported: ["not available", "off"], key_missing: ["key missing", "bad"], unclear: ["unclear", "bad"],
};

/** What pays for agents and chats: the sign-ins of the CLIs and the Owner's own API keys. */
export function ConnectionsPage() {
  const list = useConnections();
  const caps = useCapabilities();
  const [adding, setAdding] = useState(false);
  const [params, setParams] = useSearchParams();
  const usage = params.get("show") === "usage";
  const items = list.data ?? [];
  const keysOnly = items.filter((c) => c.kind === "api_key");
  return (
    <section>
      <h1 className="h1">Connections</h1>
      <p className="muted">A connection pays for the work of agents and chats. MAS never changes to another one by itself.</p>
      <div className="tabs" role="group" aria-label="Show">
        <button type="button" className={`tab ${usage ? "" : "tab--on"}`} aria-pressed={!usage} onClick={() => setParams({}, { replace: true })}>Accounts and keys</button>
        <button type="button" className={`tab ${usage ? "tab--on" : ""}`} aria-pressed={usage} onClick={() => setParams({ show: "usage" }, { replace: true })}>Usage</button>
      </div>
      <ErrorNote error={list.error} />
      {list.isLoading && <Loading />}
      {usage && <Usage connections={items} />}
      {list.data && !usage && (
        <>
          <h2 className="h2">Sign-ins</h2>
          <p className="muted small">Sign in opens a window of the CLI itself. You log in there, and MAS never sees your password or your login.</p>
          <div className="cards cards--fill">
            {items.filter((c) => c.kind === "sign_in").map((c) => (
              <SignIn key={c.connection_id} c={c} type={caps.data?.adapters.find((a) => a.harness === c.harness)} />
            ))}
          </div>

          <h2 className="h2">API keys</h2>
          <div className="row row--between conn__bar">
            <p className="muted small conn__about">
              The provider bills an API key for each use. That is separate from your subscriptions. Keys are stored only in Windows Credential Manager,
              for your Windows account, and MAS never shows them again. Test asks the provider for its list of models, which is free.
            </p>
            {!adding && <Button variant="primary" onClick={() => setAdding(true)}><Icon name="plus" size={15} />Add API key</Button>}
          </div>
          {adding && <div className="conn__bar"><AddKey onDone={() => setAdding(false)} /></div>}
          {keysOnly.length === 0 && !adding && <Empty>No API key stored. You need one only to work without a subscription, or with a model server of your own.</Empty>}
          <div className="cards cards--fill">{keysOnly.map((c) => <ApiKey key={c.connection_id} c={c} />)}</div>
        </>
      )}
      {!usage && <ErrorNote error={caps.error} />}
      {list.data && !usage && caps.isLoading && <Loading />}
      {caps.data && !usage && <AgentTypes caps={caps.data} />}
    </section>
  );
}

/** Agents and chats that use a connection now, as links. */
function Users({ c, all = false }: { c: Connection; all?: boolean }) {
  const shown = all ? c.agents : c.agents.slice(0, 4);
  const more = c.agents.length - shown.length;
  const chats = c.chat_count === 1 ? "1 chat" : `${c.chat_count} chats`;
  if (!c.agents.length && !c.chat_count) return <>nothing yet</>;
  return (
    <>
      {shown.map((a, i) => (
        <span key={`${a.project_id}/${a.agent_id}`}>{i > 0 && ", "}<Link to={`/agents/${a.project_id}`}>{a.agent_name}</Link> <span className="muted">({a.project_name})</span></span>
      ))}
      {more > 0 && ` and ${more} more`}
      {c.chat_count > 0 && `${c.agents.length ? ", " : ""}${chats}`}
    </>
  );
}

function SignIn({ c, type }: { c: Connection; type: AdapterCapability | undefined }) {
  const status = useConnectionStatus(c.connection_id);
  const signIn = useOpenSignIn(c.connection_id);
  const s = status.data;
  const usable = s && s.state !== "not_installed" && s.state !== "unsupported";
  const [label, tone] = s ? STATES[s.state] : (["checking", "off"] as const);
  return (
    <article className="card" aria-label={c.name}>
      <div className="conn__head">
        <Glyph harness={c.harness as Harness} size={18} title={c.harness ?? undefined} />
        <h3 className="conn__name">{c.name}</h3>
        {(s || status.isLoading) && <Pill tone={tone}>{label}</Pill>}
      </div>
      <ErrorNote error={status.error} />
      {s && s.state !== "ready" && <div className={`note small ${tone === "bad" || tone === "warn" ? `note--${tone}` : ""}`}>{s.detail}</div>}
      {type?.closed_run?.state === "failed" && <div className="note note--bad small">Agents of this type do not start, because this version failed MAS&apos;s own test: {type.closed_run.detail}</div>}
      <dl className="facts facts--card">
        {s?.account && <><dt>Account</dt><dd>{s.account}</dd></>}
        {s?.version && <><dt>Version</dt><dd>{s.version}</dd></>}
        <dt>Used by</dt><dd><Users c={c} /></dd>
        {s && <><dt>Checked</dt><dd>{fmtClock(s.checked_at)}</dd></>}
      </dl>
      {signIn.data && (
        <div className="note note--ok small" role="status">
          A window with <code>{signIn.data.command}</code> is open. Log in there, close it, then press Check again.
        </div>
      )}
      <ErrorNote error={signIn.error} />
      <div className="row conn__actions">
        {usable && (
          <Button variant={s.state === "ready" ? undefined : "primary"} disabled={signIn.isPending} onClick={() => signIn.mutate(idempotencyKey())}>
            {c.harness === "opencode" ? "Add a login" : s.state === "ready" ? "Sign in again" : "Sign in"}
          </Button>
        )}
        <Button disabled={status.isFetching} onClick={() => { signIn.reset(); void status.refetch(); }}>
          <Icon name="refresh" size={15} />{status.isFetching ? "Checking..." : "Check again"}
        </Button>
      </div>
    </article>
  );
}

const fmtClock = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour12: false });

function ApiKey({ c }: { c: Connection }) {
  const status = useConnectionStatus(c.connection_id);
  const test = useTestConnection(c.connection_id);
  const [open, setOpen] = useState<"change" | "delete" | null>(null);
  const provider = c.provider as Provider;
  const s = status.data;
  return (
    <article className="card" aria-label={c.name}>
      <div className="conn__head">
        <h3 className="conn__name">{c.name}</h3>
        {s && s.state !== "ready" && <Pill tone={STATES[s.state][1]}>{STATES[s.state][0]}</Pill>}
        <Pill tone="off">{PROVIDERS[provider]}</Pill>
      </div>
      {s && s.state !== "ready" && <div className="note note--bad small">{s.detail}</div>}
      <dl className="facts facts--card">
        <dt>Key</dt><dd>{c.key_hint === null ? "none needed" : c.key_hint ? <>ends with <code>{c.key_hint}</code></> : "stored"}</dd>
        {c.base_url && <><dt>Address</dt><dd><code>{c.base_url}</code></dd></>}
        <dt>For</dt>
        <dd>
          {c.chat && "chats, "}agents of type {c.agent_harnesses.join(", ")}
          {c.agent_harnesses.includes("opencode") && <div className="muted small">The model of an opencode agent must start with <code>{OPENCODE_MODEL[provider]}</code></div>}
        </dd>
        <dt>Used by</dt><dd><Users c={c} /></dd>
      </dl>
      {test.data && <TestResult r={test.data} />}
      <ErrorNote error={test.error} />
      {open === "change" && <ChangeKey c={c} onDone={(changed) => { if (changed) test.reset(); setOpen(null); }} />}
      {open === "delete" && <DeleteKey c={c} onCancel={() => setOpen(null)} />}
      {!open && (
        <div className="row conn__actions">
          <Button disabled={test.isPending} onClick={() => test.mutate(idempotencyKey())}>
            <Icon name="check" size={15} />{test.isPending ? "Testing..." : "Test"}
          </Button>
          <Button onClick={() => setOpen("change")}>Change</Button>
          <Button variant="danger" onClick={() => setOpen("delete")}>Delete</Button>
        </div>
      )}
    </article>
  );
}

/** The engine explains the result; the colour says whether it proves the key. */
function TestResult({ r }: { r: ConnectionTest }) {
  const tone = !r.ok ? "bad" : r.key_checked === false ? "warn" : "ok";
  return <div className={`note note--${tone} small`} role="status">{r.detail}{!r.free && " This test was billed."} <span className="muted nowrap">{fmtClock(r.checked_at)}</span></div>;
}

/** A key goes into a password field and leaves the page with the request. */
function KeyField({ label, value, onChange, required, help }: { label: string; value: string; onChange: (v: string) => void; required: boolean; help: string }) {
  return (
    <label className="field"><span>{label}</span>
      <input type="password" value={value} onChange={(e) => onChange(e.target.value)} required={required} maxLength={1000} autoComplete="new-password" spellCheck={false} />
      <span className="muted small">{help}</span>
    </label>
  );
}

function AddressField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <label className="field"><span>Address</span>
      <input value={value} onChange={(e) => onChange(e.target.value)} required pattern="https?://[^\s?#@]+" maxLength={500} placeholder="http://127.0.0.1:11434/v1" spellCheck={false} />
      <span className="muted small">Without /chat/completions at the end. Plain http:// works only for this computer and your own network.</span>
    </label>
  );
}

function AddKey({ onDone }: { onDone: () => void }) {
  const create = useCreateConnection();
  const [provider, setProvider] = useState<Provider>("anthropic");
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [key, setKey] = useState("");
  const own = provider === "openai_compatible";
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const body = { name: name.trim(), provider, ...(own ? { base_url: address.trim() } : {}), ...(key.trim() ? { key: key.trim() } : {}) };
    create.mutate({ body, key: idempotencyKey() }, { onSuccess: onDone });
  };
  return (
    <form className="panel form" aria-label="Add API key" onSubmit={submit}>
      <div className="grid2">
        <label className="field"><span>Provider</span>
          <select value={provider} onChange={(e) => setProvider(e.target.value as Provider)}>
            {Object.entries(PROVIDERS).map(([id, label]) => <option key={id} value={id}>{label}{id === "openai_compatible" ? " (your own address)" : ""}</option>)}
          </select>
        </label>
        <label className="field"><span>Name</span><input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} placeholder="Work key" /></label>
        {own && <AddressField value={address} onChange={setAddress} />}
        <KeyField label={own ? "API key (optional)" : "API key"} value={key} onChange={setKey} required={!own}
          help={own ? "Leave it empty if the address needs no key, for example Ollama on this computer." : "Goes to Windows Credential Manager. Saving sends nothing to the provider."} />
      </div>
      <ErrorNote error={create.error} />
      <div className="row"><Button variant="primary" disabled={create.isPending}>Save</Button><Button type="button" onClick={onDone}>Cancel</Button></div>
    </form>
  );
}

function ChangeKey({ c, onDone }: { c: Connection; onDone: (changed: boolean) => void }) {
  const update = useUpdateConnection(c.connection_id);
  const [name, setName] = useState(c.name);
  const [address, setAddress] = useState(c.base_url ?? "");
  const [key, setKey] = useState("");
  const moved = address.trim() !== (c.base_url ?? "");
  const again = moved && c.key_hint !== null;
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const body = { name: name.trim(), ...(moved ? { base_url: address.trim() } : {}), ...(key.trim() ? { key: key.trim() } : {}) };
    update.mutate({ body, key: idempotencyKey() }, { onSuccess: () => onDone(true) });
  };
  return (
    <form className="form" aria-label={`Change ${c.name}`} onSubmit={submit}>
      <label className="field"><span>Name</span><input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} /></label>
      {c.provider === "openai_compatible" && <AddressField value={address} onChange={setAddress} />}
      <KeyField label="New key" value={key} onChange={setKey} required={again}
        help={again ? "Enter the key again: MAS sends a stored key only to the address it was entered for." : c.key_hint === null ? "Leave it empty to work without a key." : "Leave it empty to keep the stored key."} />
      <ErrorNote error={update.error} />
      <div className="row"><Button variant="primary" disabled={update.isPending}>Save</Button><Button type="button" onClick={() => onDone(false)}>Cancel</Button></div>
    </form>
  );
}

function DeleteKey({ c, onCancel }: { c: Connection; onCancel: () => void }) {
  const remove = useDeleteConnection(c.connection_id);
  const used = c.agents.length > 0;
  return (
    <div className={`note small ${used ? "note--warn" : "note--bad"}`} role="group" aria-label={`Delete ${c.name}`}>
      {used
        ? <>These agents still use it. Choose another connection for them on the Agents page first: <Users c={{ ...c, chat_count: 0 }} all />.</>
        : <>{c.key_hint === null ? "Delete this connection?" : "Delete this connection and its key?"}{c.chat_count > 0 && ` ${c.chat_count === 1 ? "1 chat keeps its text but needs" : `${c.chat_count} chats keep their text but need`} another connection for the next question.`}</>}
      <ErrorNote error={remove.error} />
      <div className="row conn__actions">
        {!used && <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(idempotencyKey())}>Delete now</Button>}
        <Button onClick={onCancel}>{used ? "Close" : "Keep it"}</Button>
      </div>
    </div>
  );
}
