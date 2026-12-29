import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useExisting, type ChatMessage, type ChatStep } from "../../../api/chats";
import type { FolderRef } from "../../../api/types";
import { copyText } from "../../../lib/copyText";
import { RichMarkdown, type ShowPart } from "../../../lib/richMarkdown";
import { count } from "../../../lib/usage";
import { Button, fmtTime } from "../../ui";
import { takeApart } from "./compose";
import { ChatIcon } from "./icons";
import { filesNamed, placeOf, placesIn, unescaped, type FilePlace } from "./places";

/** What the Owner asked: the own words, and what came from files folded away. */
export const Question = memo(function Question({ message }: { message: ChatMessage }) {
  const { words, parts } = useMemo(() => takeApart(message), [message]);
  return (
    <article className="chat__question" aria-label="Your question" title={fmtTime(message.created_at)}>
      <p>{words}</p>
      {parts.map((part, i) => <details key={i}><summary>{part.place}</summary><pre tabIndex={0}>{part.text}</pre></details>)}
    </article>
  );
});

/** An answer: who gave it, what the model looked at, the text, and why it is not complete if it is not. */
export const Answer = memo(function Answer({ message, folder, root, onPlace, onAgain }: {
  message: ChatMessage;
  folder: FolderRef;
  /** The folder on disk; models write such paths too. */
  root: string;
  onPlace: (place: FilePlace) => void;
  /** Only for the newest question, when it got no complete answer. */
  onAgain?: () => void;
}) {
  const { text, state, connection, login, model, effort, usage, reason } = message, running = state === "running";
  const { project_id, folder_id } = folder;
  const page = useMemo(() => ({ project_id, folder_id, path: "answer" }), [project_id, folder_id]); // links are relative to the folder

  // Places become links when the answer is there: only then it is asked which of the files exist.
  const named = useMemo(() => (running ? [] : filesNamed(text, root)), [running, text, root]);
  const existing = useExisting(folder, named).data;
  const show = useCallback<ShowPart>((part, written, inside) => {
    const link = (place: FilePlace | null, content: ReactNode) => (place && existing?.includes(place.path) ? <PlaceLink place={place} onOpen={onPlace}>{content}</PlaceLink> : null);
    if (part === "code") return <div className="chat__code">{inside}<CopyButton text={written} /></div>;
    if (part === "codespan") return link(placeOf(written, root), inside);
    if (part === "link") return /^(https?:|#)/i.test(written) ? null : link(placeOf(unescaped(written), root), inside) ?? inside;
    if (!existing?.length) return null;
    return placesIn(written, root).map((p, i) => (typeof p === "string" ? p : <span key={i}>{link(p.place, p.written) ?? p.written}</span>));
  }, [existing, root, onPlace]);

  const by = [login ?? (connection && (connection.kind === "api_key" ? "API key" : "Subscription")), model, effort && `effort ${effort}`].filter(Boolean);
  const fromCache = usage?.cached_input_tokens != null && ` (${count(usage.cached_input_tokens)} from cache)`;
  const used = [usage?.input_tokens != null && `${count(usage.input_tokens)} tokens read${fromCache || ""}`, usage?.output_tokens != null && `${count(usage.output_tokens)} tokens written`].filter(Boolean);
  return (
    <article className="chat__answer" aria-label={`Answer of ${connection?.name ?? "the model"}`}>
      <p className="chat__by" title={fmtTime(message.finished_at ?? message.created_at)}><b>{connection?.name}</b>{by.map((fact) => <span key={fact}>{fact}</span>)}</p>
      <Steps steps={message.steps} running={running} />
      {text.length > 500_000 ? <pre className="chat__plain">{text}</pre> : text && <RichMarkdown text={text} file={page} id={message.message_id} onOpen={(file) => onPlace({ path: file.path })} show={show} />}
      {running && <p className="chat__working"><i className="lamp lamp--busy" aria-hidden="true" />{text ? "Writing..." : "Working..."}</p>}
      {state === "stopped" && <p className="note note--warn">You stopped this answer.{text && " The text so far stays."}</p>}
      {reason && state !== "stopped" && (
        <p className={state === "failed" ? "note note--bad" : "note note--warn"}>
          {state === "failed" && <strong>No complete answer. </strong>}{reason.message || "The reason is not known."}
          {reason.code === "login_unclear" && <> See <Link to="/connections">Connections</Link>.</>}
        </p>
      )}
      {used.length > 0 && <p className="chat__usage">{used.join(", ")}</p>}
      {onAgain && <div><Button onClick={onAgain}>Ask again</Button></div>}
    </article>
  );
});

const STEP: Record<ChatStep["kind"], string> = { list: "List", find: "Find", read: "Read", search: "Search", command: "Command", other: "Step" };
/** So many steps are shown in full; of more, the newest ones while the answer is written. */
const FEW = 6;

function Steps({ steps, running }: { steps: ChatStep[]; running: boolean }) {
  const [all, setAll] = useState(false);
  if (!steps.length) return null;
  const many = steps.length > FEW, refused = steps.filter((s) => s.state === "refused").length;
  const shown = all || !many ? steps : running ? steps.slice(-3) : [];
  return (
    <div className="chat__steps">
      {many && (
        <button type="button" className="linklike" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Hide the steps" : `${steps.length} steps${refused ? `, ${refused} refused` : ""}`}
        </button>
      )}
      <ol aria-label="Steps">
        {shown.map((s, i) => (
          <li key={i} className={`chat__step chat__step--${s.state}`} title={s.label}>
            <ChatIcon name={s.kind} size={14} /><b>{STEP[s.kind]}</b><span>{s.label}</span>{s.state === "refused" && <em>refused</em>}
          </li>
        ))}
      </ol>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState<string | null>(null), timer = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = async () => {
    setDone((await copyText(text)) ? "Copied" : "Not copied");
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setDone(null), 2000);
  };
  return <button type="button" className="chat__copy" aria-label={done ?? "Copy the code"} title="Copy the code" onClick={() => void copy()}>{done ?? <ChatIcon name="copy" size={14} />}</button>;
}

function PlaceLink({ place, onOpen, children }: { place: FilePlace; onOpen: (place: FilePlace) => void; children: ReactNode }) {
  return (
    <a role="link" tabIndex={0} className="chat__place" title={`Open ${place.path}${place.line ? ` at line ${place.line}` : ""}`} onClick={() => onOpen(place)}
      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); onOpen(place); } }}>{children}</a>
  );
}
