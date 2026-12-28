// The text of a question exactly as the model gets it. The page shows this same text before it is sent.
import type { ChatAttachment, ChatMessage, Question } from "../../../api/chats";

/** Limits of the service for one question. */
export const MOST_CHARACTERS = 1_000_000;
export const MOST_ATTACHMENTS = 50;
/** From here on a question is slow and costly enough to say so. */
export const LARGE = 100_000;

type Place = Pick<ChatAttachment, "path" | "first_line" | "last_line">;
export interface Part extends Place {
  text: string;
  /** The editor has changes of this file that are not on disk. */
  unsaved: boolean;
}

/** "src/main.c", "src/main.c, line 3" or "src/main.c, lines 3-9". */
export const placeName = ({ path, first_line: a, last_line: b }: Place) => (a === null ? path : `${path}, ${a === (b ?? a) ? `line ${a}` : `lines ${a}-${b}`}`);

/** The question first, then every part as a fenced block under the place it is from. */
export function compose(question: string, parts: Part[]): Question & { attachments: ChatAttachment[] } {
  let text = question.replace(/^(?:[^\S\n]*\n)+/, "").trimEnd();
  const attachments = parts.map(({ text: code, unsaved, ...place }) => {
    const start = text ? text.length + 2 : 0;
    // Longer than every run of backticks inside, so nothing in a file can end its block.
    let fence = "```";
    for (const [run] of code.matchAll(/`{3,}/g)) if (run.length >= fence.length) fence = `${run}\``;
    const language = /\.([a-z\d+]{1,10})$/i.exec(place.path)?.[1].toLowerCase() ?? "";
    text += `${text ? "\n\n" : ""}${placeName(place)}${unsaved ? " (from the editor, not saved yet)" : ""}:\n${fence}${language}\n${code}${!code || code.endsWith("\n") ? "" : "\n"}${fence}`;
    return { path: place.path, first_line: place.first_line, last_line: place.last_line, start, end: text.length };
  });
  return { text, attachments };
}

/** A sent question taken apart again: what the Owner wrote, and what came from files. */
export function takeApart({ text, attachments }: Pick<ChatMessage, "text" | "attachments">): { words: string; parts: { place: string; text: string }[] } {
  let words = "", at = 0;
  const parts: { place: string; text: string }[] = [];
  for (const a of [...attachments].sort((x, y) => x.start - y.start)) {
    if (a.start < at || a.end <= a.start || a.end > text.length) continue; // not marks of this text
    words += text.slice(at, a.start);
    parts.push({ place: placeName(a), text: text.slice(a.start, a.end) });
    at = a.end;
  }
  return { words: (words + text.slice(at)).trim(), parts };
}
