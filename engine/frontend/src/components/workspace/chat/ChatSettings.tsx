import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useChatConnections, useModels, type Chat } from "../../../api/chats";
import { billing } from "../../../lib/connections";
import { workOf } from "../../../lib/recommend";
import { Recommend } from "../../Recommend";
import { Button, ErrorNote } from "../../ui";
import { takeFocus, useChatView } from "./chatState";

export interface Choice { connection_id: string; model: string; effort: string | null; read_files: boolean }

const MODEL = /^[^\s-]\S{0,199}$/;
const OTHER = " other"; // no model name starts with a space

/** Chooses what answers: the connection first, because it decides who pays and who gets the text. For a chat with
 *  messages another connection also gets those, so that is said before it is saved. */
export function ChatSettings({ chat, about, question, action, busy, error, onSave, onCancel }: {
  /** The chat to change; without one these are the choices for a new chat. */
  chat?: Chat;
  about?: ReactNode;
  /** The question of a new chat, which a recommendation can go by. It is there again when the chat starts. */
  question?: { text: string; onChange: (text: string) => void };
  action: string;
  busy: boolean;
  error: unknown;
  onSave: (choice: Choice) => void;
  onCancel?: () => void;
}) {
  const connections = useChatConnections(), { connection: used, models: usedModels, readFiles } = useChatView();
  const [picked, pick] = useState(chat?.connection?.connection_id);
  // Never an API key by itself: the Owner chose it before, or chooses it now.
  const list = connections.data ?? [], first = list.find((c) => c.connection_id === used) ?? (chat ? undefined : list.find((c) => c.kind === "sign_in"));
  const connection = list.find((c) => c.connection_id === picked) ?? first, id = connection?.connection_id ?? "";

  // The model and effort as they were chosen last with this connection.
  const kept = chat && chat.connection?.connection_id === id ? chat : usedModels[id];
  const [named, setNamed] = useState<{ for: string; model?: string; effort?: string | null; own?: boolean }>({ for: "" });
  const now = named.for === id ? named : { for: id };
  const models = useModels(id), options = models.data ?? [];
  const written = now.model ?? kept?.model ?? "";
  const own = now.own ?? (models.isError || (models.isSuccess && (!options.length || (!!written && !options.some((o) => o.model === written)))));
  const model = own ? written.trim() : written || options[0]?.model || "";
  const efforts = options.find((o) => o.model === model)?.efforts ?? [];
  const wished = now.effort !== undefined ? now.effort : kept?.effort ?? null, effort = efforts.includes(wished ?? "") ? wished : null;

  const [reads, setReads] = useState(chat?.read_files ?? readFiles);
  const names = useId(), form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (list.length && takeFocus()) form.current?.querySelector<HTMLElement>("input:checked, input, select")?.focus();
  });

  if (connections.isError) return <div className="chat__pad"><ErrorNote error={connections.error} /><div><Button onClick={() => void connections.refetch()}>Try again</Button></div></div>;
  if (!connections.data) return <p className="chat__pad muted file__empty--late" role="status">Loading...</p>;
  if (!list.length) {
    return (
      <div className="chat__pad">
        <p>No connection can answer yet. Sign in to Claude, Codex or another agent program, or store an API key, on the <Link to="/connections">Connections</Link> page.</p>
        {onCancel && <div><Button onClick={onCancel}>Close</Button></div>}
      </div>
    );
  }

  const moves = !!chat?.message_count && !!connection && connection.connection_id !== chat.connection?.connection_id;
  const wrong = own && !!model && !MODEL.test(model);
  return (
    <form ref={form} className="chat__settings" onSubmit={(e) => {
      e.preventDefault();
      if (connection && model && !wrong) onSave({ connection_id: id, model, effort, read_files: connection.kind === "sign_in" || reads });
    }}>
      {about}
      <fieldset className="chat__connections">
        <legend>Who answers</legend>
        {list.map((c) => (
          <label key={c.connection_id}>
            <input type="radio" name={names} checked={c === connection} onChange={() => pick(c.connection_id)} />
            <b>{c.name}</b>
            <span>{billing(c)}</span>
          </label>
        ))}
      </fieldset>

      {connection && (
        <div className="chat__model">
          <label className="field">
            <span>Model</span>
            {models.isPending && !written ? <select disabled><option>Asking for the models...</option></select>
              : own && !options.length ? null : (
                <select value={own ? OTHER : model} onChange={(e) => setNamed(e.target.value === OTHER ? { ...now, own: true, model: "" } : { ...now, own: false, model: e.target.value })}>
                  {!own && !options.some((o) => o.model === model) && <option value={model}>{model}</option>}
                  {options.map((o) => <option key={o.model} value={o.model}>{o.label || o.model}</option>)}
                  <option value={OTHER}>Another model...</option>
                </select>
              )}
            {own && <input value={written} onChange={(e) => setNamed({ ...now, own: true, model: e.target.value })} aria-label="Name of the model" placeholder="Name of the model" spellCheck={false} />}
          </label>
          {efforts.length > 0 && (
            <label className="field">
              <span>Effort</span>
              <select value={effort ?? ""} onChange={(e) => setNamed({ ...now, effort: e.target.value || null })}>
                <option value="">Default</option>
                {efforts.map((e) => <option key={e}>{e}</option>)}
              </select>
            </label>
          )}
        </div>
      )}
      {connection && question && (
        <Recommend guess={workOf(question.text)} connections={list} now={{ connection: id, model, effort }}
          note={connection.kind === "api_key" && !reads ? "It sees only what you send, because you do not let it read files." : null}
          onUse={(c) => { pick(c.connection); setNamed({ for: c.connection, model: c.model, effort: c.effort }); }}>
          <label className="field"><span>What do you want to ask? (optional)</span>
            <textarea rows={3} value={question.text} onChange={(e) => question.onChange(e.target.value)} />
          </label>
        </Recommend>
      )}
      {wrong && <p className="note note--warn" role="alert">A model name has no spaces and does not start with a hyphen.</p>}
      {models.isError && <p className="small muted">MAS could not get the list of models. Type the name of one.</p>}

      {connection && (connection.kind === "sign_in"
        ? <p className="small muted">{connection.name} can read the files of this folder by itself, but not change them. That includes files with keys, such as .env.{connection.connection_id === "codex" && " Codex can also read files outside of this folder."} The answer shows each step.</p>
        : (
          <label className="check chat__reads">
            <input type="checkbox" checked={reads} onChange={(e) => setReads(e.target.checked)} />
            <span>The model may read files of this folder<small>It lists, finds and reads files by itself, but cannot change them. The answer shows each step. When this is off, it sees only what you send.</small></span>
          </label>
        ))}

      {moves && (
        <p className="note note--warn" role="alert">
          <strong>{connection.name} gets the whole conversation.</strong> With your next question, all {chat.message_count} earlier messages go to it, and the files in them.
        </p>
      )}
      <ErrorNote error={error} />
      <div className="row">
        <Button type="submit" variant="primary" disabled={busy || !connection || !model || wrong}>{moves ? `Continue with ${connection.name}` : action}</Button>
        {onCancel && <Button onClick={onCancel} type="button">Cancel</Button>}
      </div>
    </form>
  );
}
