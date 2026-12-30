// What the Owner reads about requests that MAS sends by itself.
import type { Schedule, SchedulePart, ScheduledRun } from "../api/types";
import { reasonText } from "./reasons";

export const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

/** "Every Monday at 09:00" */
export const rhythm = (s: Pick<Schedule, "weekday" | "local_time">) => `Every ${s.weekday ? DAYS[s.weekday - 1] : "day"} at ${s.local_time}`;

const local = (iso: string, timeZone?: string) =>
  new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone });

/** A time as the project has it, and also as this computer shows it where that is another one. */
export function when(iso: string, zone: string): string {
  const here = local(iso);
  try {
    const there = local(iso, zone);
    return there === here ? here : `${there} in ${zone} (${here} on this computer)`;
  } catch {
    return `${here} on this computer`; // a zone that this browser does not know
  }
}

const PARTS: Record<SchedulePart, string> = { lead: "the lead", team: "the team", role_files: "a role file", model: "a model", connection: "a connection", notes: "the notes", time_zone: "the time zone" };

/** "the lead, a model and the notes" */
export function changedParts(parts: SchedulePart[]): string {
  const names = parts.map((part) => PARTS[part]);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0] ?? "the setup";
}

/** What became of a planned time or a run that the Owner started. How its request went on is told by the request itself. */
export function runText(r: ScheduledRun, zone: string): string {
  if (!r.planned_at) return `started by you on ${when(r.at, zone)}`;
  const at = when(r.planned_at, zone);
  switch (r.state) {
    case "sent": return at;
    case "skipped": return `${at}, not sent because the request before it still waits`;
    case "missed": return `${at}, missed because MAS was closed or the computer slept${r.missed_count > 1 ? `. ${r.missed_count} planned times passed` : ""}`;
    case "not_sent": return `${at}, not sent. ${reasonText(r.reason) ?? ""}`.trim();
  }
}
