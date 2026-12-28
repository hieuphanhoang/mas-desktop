// A Markdown file as React elements, for the preview in the Workspace. The file is untrusted: marked only
// splits the text into tokens, and nothing here is ever given to the browser as HTML. What cannot be shown
// safely (embedded HTML, images from the internet, unusual links) is shown as text or as a labelled note.
import { Fragment, useMemo, useRef, useState, type ReactNode } from "react";
import { cppLanguage } from "@codemirror/lang-cpp";
import { classHighlighter, highlightCode } from "@lezer/highlight";
import { Lexer, type MarkedToken, type Token } from "marked";
import { imageUrl } from "../api/queries";
import { fileKey, type FileRef } from "../api/types";

/** Longer files would make the page stop for a moment on every edit. */
const LONGEST = 500_000;
/** Lists and quotes inside each other; what is deeper is shown as its source. */
const DEEPEST = 40;

/** Shows a part of the text in another way, or as usual when it returns nothing: a chat links places in files
 *  and puts a button on code. `inside` is what the part shows; for a link, the text of the link. */
export type ShowPart = (part: "text" | "codespan" | "code" | "link", text: string, inside: ReactNode) => ReactNode;

interface Context {
  file: FileRef;
  id: string;
  /** How often each heading text was used so far. */
  headings: Map<string, number>;
  open: (file: FileRef, anchor?: string) => void;
  visit: (url: string) => void;
  show?: ShowPart;
}

/** `file` is where the text is from: links and images are relative to it. `id` goes before the id of every
 *  heading, so that two previews on one page do not mix. */
export function RichMarkdown({ text, file, id, onOpen, show }: { text: string; file: FileRef; id: string; onOpen: Context["open"]; show?: ShowPart }) {
  const [refused, setRefused] = useState<string | null>(null);
  const open = useRef(onOpen);
  open.current = onOpen;
  const key = fileKey(file);
  const page = useMemo(() => {
    if (text.length > LONGEST) return <p className="rmd-note">This file is too long for a preview. Its source shows everything.</p>;
    const { front, rest } = frontMatter(text);
    const context: Context = {
      file, id, show, headings: new Map(),
      open: (ref, anchor) => open.current(ref, anchor),
      visit: (url) => void window.masDesktop!.openLink(url).catch(() => false).then((ok) => setRefused(ok ? null : url)),
    };
    try {
      return <>{front !== null && <pre className="rmd-front">{front}</pre>}{all(new Lexer().lex(rest), context, 0)}</>;
    } catch {
      return <p className="rmd-note">The preview cannot show this text. Its source shows everything.</p>;
    }
  }, [text, key, id, show]); // the key stands for the file
  return (
    <div className="rmd">
      {refused && <p className="rmd-note" role="status">MAS Desktop did not open this address: {refused}</p>}
      {page}
    </div>
  );
}

/** Scrolls to a heading of the preview with this id prefix. */
export const showHeading = (id: string, anchor: string) => document.getElementById(`${id}-${anchor.toLowerCase()}`)?.scrollIntoView?.({ block: "start" });

/** Settings between two "---" lines at the start are data for other tools, not Markdown. */
export function frontMatter(text: string): { front: string | null; rest: string } {
  const m = /^---[ \t]*\n((?:#|[\w"'-][^:\n]*:(?:[ \t\n]))[^]*?)\n(?:---|\.\.\.)[ \t]*(?:\n|$)/.exec(text);
  return m ? { front: m[1], rest: text.slice(m[0].length) } : { front: null, rest: text };
}

const all = (tokens: Token[] | undefined, c: Context, depth: number): ReactNode[] => (tokens ?? []).map((t, i) => one(t as MarkedToken, i, c, depth));

/** One token with everything in it. A list item can hold blocks as well as plain text, so one function does both. */
function one(t: MarkedToken, key: number, c: Context, depth: number): ReactNode {
  const inside = (tokens?: Token[], within = c) => all(tokens, within, depth + 1);
  const shown = (part: Parameters<ShowPart>[0], text: string, usual: ReactNode, content = usual) =>
    <Fragment key={key}>{c.show?.(part, text, content) ?? usual}</Fragment>;
  if (depth > DEEPEST) return t.raw;
  switch (t.type) {
    case "text": return t.tokens ? <Fragment key={key}>{inside(t.tokens)}</Fragment> : shown("text", decode(t.text), decode(t.text));
    case "escape": return t.text;
    case "strong": return <strong key={key}>{inside(t.tokens)}</strong>;
    case "em": return <em key={key}>{inside(t.tokens)}</em>;
    case "del": return <del key={key}>{inside(t.tokens)}</del>;
    case "codespan": return shown("codespan", t.text, <code>{t.text}</code>);
    case "br": return <br key={key} />;
    case "link": {
      const href = t.autolink ? t.href : decode(t.href), content = inside(t.tokens, { ...c, show: undefined }); // no link in a link
      return shown("link", href, <MdLink to={linkTarget(href, c.file)} title={t.title && decode(t.title)} c={c}>{content}</MdLink>, content);
    }
    case "image": return <MdImage key={key} src={decode(t.href)} alt={decode(t.text)} title={t.title && decode(t.title)} file={c.file} />;
    case "html":
      if (!t.block) return /^<br\s*\/?>$/i.test(t.text) ? <br key={key} /> : null;
      return <details key={key} className="rmd-html"><summary>Embedded HTML not shown</summary><pre>{t.text.trimEnd()}</pre></details>;
    case "heading": {
      const slug = slugOf(t.tokens), n = c.headings.get(slug) ?? 0;
      c.headings.set(slug, n + 1);
      const H = `h${t.depth}` as "h1";
      return <H key={key} id={`${c.id}-${slug}${n ? `-${n}` : ""}`}>{inside(t.tokens)}</H>;
    }
    case "paragraph": return <p key={key}>{inside(t.tokens)}</p>;
    case "blockquote": return <blockquote key={key}>{inside(t.tokens)}</blockquote>;
    case "list": {
      const items = t.items.map((item, i) => <li key={i} className={item.task ? "rmd-task" : undefined}>{inside(item.tokens)}</li>);
      return t.ordered ? <ol key={key} start={t.start === "" ? undefined : t.start}>{items}</ol> : <ul key={key}>{items}</ul>;
    }
    case "checkbox": return <input key={key} type="checkbox" checked={t.checked} disabled readOnly aria-label={t.checked ? "Done" : "Not done"} />;
    case "table":
      return (
        <div key={key} className="rmd-table">
          <table>
            <thead><tr>{t.header.map((cell, i) => <th key={i} style={{ textAlign: cell.align ?? undefined }}>{inside(cell.tokens)}</th>)}</tr></thead>
            <tbody>{t.rows.map((row, r) => <tr key={r}>{row.map((cell, i) => <td key={i} style={{ textAlign: cell.align ?? undefined }}>{inside(cell.tokens)}</td>)}</tr>)}</tbody>
          </table>
        </div>
      );
    case "code": return shown("code", t.text, <pre className="rmd-code"><code>{C_FENCE.test(t.lang ?? "") ? coloured(t.text) : t.text}</code></pre>);
    case "hr": return <hr key={key} />;
    case "space": case "def": return null;
    default: return (t as Token).raw;
  }
}

const C_FENCE = /^(c|h|cc|cpp|cxx|c\+\+|hh|hpp|hxx|h\+\+|ino|arduino)(?![\w+-])/i;

/** C and C++ with the same colours as in the editor. */
function coloured(code: string): ReactNode[] {
  const parts: ReactNode[] = [];
  highlightCode(code, cppLanguage.parser.parse(code), classHighlighter,
    (text, classes) => parts.push(classes ? <span key={parts.length} className={classes}>{text}</span> : text),
    () => parts.push("\n"));
  return parts;
}

/** The anchor of a heading, made the way GitHub does: "Getting started!" -> "getting-started". */
function slugOf(tokens: Token[]): string {
  const plain = (list: Token[]): string => list.map((t) => ("tokens" in t && t.tokens ? plain(t.tokens) : t.type === "html" ? "" : decode("text" in t ? t.text : ""))).join("");
  return plain(tokens).trim().toLowerCase().replace(/[^\p{L}\p{M}\p{N}\s_-]/gu, "").replace(/\s/g, "-");
}

const known = new Map<string, string>();
/** marked leaves entities such as &copy; as they are. Each one is looked up alone, so it can only become a character. */
function decode(text: string): string {
  return text.replace(/&(?:#\d{1,7}|#x[\da-f]{1,6}|[a-z][a-z\d]{1,31});/gi, (entity) => {
    let char = known.get(entity);
    if (char === undefined) {
      if (known.size > 5000) return entity; // more than there are: made-up names
      char = new DOMParser().parseFromString(`<p>${entity}`, "text/html").body.textContent ?? entity;
      known.set(entity, char);
    }
    return char;
  });
}

// ---- links and images ----------------------------------------------------------------------

export type LinkTarget =
  | { kind: "web"; url: string }
  | { kind: "file"; file: FileRef; anchor?: string }
  | { kind: "heading"; anchor: string }
  | null;

/** Where a link leads: a web address, a file of the same folder or a heading of this file. Null for
 *  everything else (javascript:, data:, file:, network paths, paths out of the folder), which stays text. */
export function linkTarget(href: string, from: FileRef): LinkTarget {
  const s = href.trim();
  // Browsers drop control characters and read "\" as "/", so with them an address is not what it looks like.
  if (!s || /[\u0000-\u001f\u007f\\]/.test(s) || s.startsWith("//")) return null;
  const hash = s.indexOf("#");
  const anchor = hash < 0 ? undefined : unescaped(s.slice(hash + 1)) || undefined;
  if (hash === 0) return anchor ? { kind: "heading", anchor } : null;
  if (/^[a-z][a-z\d+.-]*:/i.test(s)) return webAddress(s);
  const file = inFolder(s, from);
  return file && { kind: "file", file, anchor };
}

function webAddress(s: string): LinkTarget {
  if (!/^https?:\/\//i.test(s)) return null;
  try {
    const url = new URL(s);
    // "https://bank.example@evil.example": a name in front of the host only hides where the link goes
    return url.username || url.password ? null : { kind: "web", url: url.href };
  } catch {
    return null;
  }
}

/** The file that a relative path means, seen from another file; null when it would leave the folder. */
function inFolder(href: string, from: FileRef): FileRef | null {
  const path = href.replace(/[?#][^]*$/, "");
  const parts = path.startsWith("/") ? [] : from.path.split("/").slice(0, -1);
  for (const raw of path.split("/")) {
    const part = unescaped(raw);
    // ":" would name a drive or a hidden stream of a file on Windows
    if (part === null || /[\u0000-\u001f\\/:]/.test(part)) return null;
    if (part === "..") {
      if (!parts.length) return null;
      parts.pop();
    } else if (part && part !== ".") parts.push(part);
  }
  if (!parts.length || path.endsWith("/")) return null;
  return { project_id: from.project_id, folder_id: from.folder_id, path: parts.join("/") };
}

function unescaped(s: string): string | null {
  try {
    return decodeURIComponent(s);
  } catch {
    return null;
  }
}

function MdLink({ to, title, c, children }: { to: LinkTarget; title?: string | null; c: Context; children: ReactNode }) {
  if (!to) return <span title={title ?? undefined}>{children}</span>;
  if (to.kind === "web") {
    // The desktop window opens no page itself; it hands the address to the Owner's browser.
    const visit = window.masDesktop && ((e: React.MouseEvent) => { e.preventDefault(); c.visit(to.url); });
    return <a href={to.url} target="_blank" rel="noreferrer" title={[title, to.url].filter(Boolean).join("\n")} onClick={visit}>{children}</a>;
  }
  const go = () => (to.kind === "heading" ? showHeading(c.id, to.anchor) : c.open(to.file, to.anchor));
  return (
    <a role="link" tabIndex={0} title={title ?? (to.kind === "file" ? to.file.path : undefined)} onClick={go}
      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); go(); } }}>{children}</a>
  );
}

/** An image of the same folder. An image from anywhere else is never asked for; a label stands in its place. */
function MdImage({ src, alt, title, file }: { src: string; alt: string; title?: string | null; file: FileRef }) {
  const [failed, setFailed] = useState(false);
  const target = linkTarget(src, file);
  const missing = (why: string) => <span className="rmd-noimage" title={src.slice(0, 300)}>{alt && <b>{alt}</b>} {why}</span>;
  if (target?.kind === "web") return missing(`Image from the internet, not loaded (${new URL(target.url).hostname})`);
  if (target?.kind !== "file") return missing("Image not shown: it is not a file of this folder");
  if (failed) return missing(`Image not found: ${target.file.path}`);
  return <img src={imageUrl(target.file)} alt={alt} title={title ?? undefined} loading="lazy" onError={() => setFailed(true)} />;
}
