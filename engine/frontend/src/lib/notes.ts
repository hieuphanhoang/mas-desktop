// Notes for the agents of a project: their kinds, how old they are, and what to take from a comment.
import type { NoteKind, ProjectNote } from "../api/types";

export const KINDS: Record<NoteKind, string> = { decision: "Decision", constraint: "Constraint", testing: "Testing instruction", note: "Note" };

/** As the engine counts: an emoji is one character. */
export const size = (text: string) => [...text].length;

const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
/** Whole calendar days since then. */
export const daysSince = (iso: string, now = new Date()) => Math.max(0, Math.round((midnight(now) - midnight(new Date(iso))) / 86_400_000));

export function age(iso: string, now = new Date()): string {
  const days = daysSince(iso, now);
  if (days === 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 14) return `${days} days ago`;
  if (days < 60) return `${Math.floor(days / 7)} weeks ago`;
  return days < 730 ? `${Math.floor(days / 30)} months ago` : `${Math.floor(days / 365)} years ago`;
}

/** After this many days the page asks whether a note is still right. */
export const OLD = 30;

export const sourceLink = ({ thread_ref: t, comment }: NonNullable<ProjectNote["source"]>) => `/threads/${t.project_id}/${t.log_id}/${t.thread_id}#comment-${comment}`;

/** The words that a note starts with. Of a long comment only whole lines from its start, as many as fit. */
export function startOf(body: string, most: number): string {
  const text = body.trim();
  if (size(text) <= most) return text;
  let taken = "";
  for (const line of text.split("\n")) {
    if (size(taken) + size(line) + 1 > most) break;
    taken += (taken && "\n") + line;
  }
  return taken.trim() || [...text].slice(0, most).join("").replace(/\s+\S*$/, "");
}
