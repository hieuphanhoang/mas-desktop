// The text of the app's dialogs, apart from the code that shows them.
import type { Work } from "./engine";

export interface Question<Id extends string = string> {
  message: string;
  detail?: string;
  /** The last button is the safe way out: Escape and closing the dialog choose it. */
  buttons: { id: Id; label: string }[];
  /** What Enter chooses, if not the first button. */
  preferred?: Id;
}

export const count = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

const since = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

/** A day and time in English, like the text around it. */
export const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** How much a stop would interrupt: agents and chat answers. */
export const busy = (work: Work | null | undefined) => (work?.runs.length ?? 0) + (work?.answers?.length ?? 0);

/** Something runs, or a schedule is enabled: closing the window does not end the app. */
export const needed = (work: Work) => busy(work) > 0 || !!work.next_run;

/** "2 agents and 1 chat" */
export const workers = (work: Work) =>
  [work.runs.length && count(work.runs.length, "agent"), work.answers?.length && count(work.answers.length, "chat")].filter(Boolean).join(" and ");

/** "2 agents and 1 chat are" */
export const workersAre = (work: Work) => `${workers(work)} ${busy(work) === 1 ? "is" : "are"}`;

/** Told once for each reason, when the window is closed and the app goes on. */
export const whyInTray = (work: Work) =>
  `${busy(work) ? `${workersAre(work)} working.` : `It sends your scheduled requests, the next one on ${when(work.next_run!.planned_at)}.`} Open or quit the app with its tray icon.`;

export function describeRuns(work: Work): string {
  const all = [...work.runs.map((run) => `•  ${run.agent_name} in ${run.project_name}, since ${since(run.started_at)}`),
    ...(work.answers ?? []).map((chat) => `•  Chat "${chat.chat_title}" in ${chat.project_name}, since ${since(chat.started_at)}`)];
  const shown = all.slice(0, 8);
  if (all.length > shown.length) shown.push(`•  and ${all.length - shown.length} more`);
  return shown.join("\n");
}

/** The run that a quit can cost. */
const describeNext = (next: NonNullable<Work["next_run"]>) =>
  `The scheduled request "${next.title}" in ${next.project_name} is planned for ${when(next.planned_at)}. It is missed if MAS Desktop does not run then.`;

function describeRest(work: Work): string {
  const lines = [];
  if (work.queued_count) lines.push(`${count(work.queued_count, "waiting task")} will stay in the queue for the next start.`);
  if (work.terminals.length) lines.push(`${count(work.terminals.length, "terminal")} you opened from MAS will stay open.`);
  if (work.next_run) lines.push(describeNext(work.next_run));
  return lines.join("\n");
}

export const quitQuestion = (work: Work): Question<"finish" | "stop" | "stay"> => ({
  message: `${workersAre(work)} still working. Quit MAS Desktop?`,
  detail: [describeRuns(work), describeRest(work)].filter(Boolean).join("\n\n"),
  buttons: [
    { id: "finish", label: "Quit when they finish" },
    { id: "stop", label: "Stop them and quit" },
    { id: "stay", label: "Do not quit" },
  ],
});

/** Nothing runs, but MAS would send a request later. */
export const quitScheduleQuestion = (work: Work): Question<"finish" | "stay"> => ({
  message: "Quit MAS Desktop? It sends scheduled requests only while it runs.",
  detail: [describeRest(work), "The Inbox shows a missed request at the next start. Nothing is sent by itself then: you decide."].join("\n\n"),
  buttons: [{ id: "finish", label: "Quit" }, { id: "stay", label: "Do not quit" }],
});

export const silentQuestion: Question<"stop" | "stay"> = {
  message: "The MAS engine does not answer. Quit MAS Desktop?",
  detail: "Agents may still be working. Quitting now stops them.",
  buttons: [{ id: "stop", label: "Stop everything and quit" }, { id: "stay", label: "Do not quit" }],
  preferred: "stay",
};

/** The Owner chose to wait for the work, and now the engine is silent. */
export const stillSilentQuestion: Question<"stop" | "wait"> = {
  message: "The MAS engine does not answer, so MAS Desktop cannot tell whether the work is done.",
  detail: "MAS Desktop goes on waiting and quits when the work is finished. Quitting now stops everything.",
  buttons: [{ id: "stop", label: "Stop everything and quit" }, { id: "wait", label: "Keep waiting" }],
  preferred: "wait",
};

export const finishingQuestion = (work: Work): Question<"stop" | "wait"> => ({
  message: "MAS Desktop quits as soon as the running work is done.",
  detail: describeRuns(work),
  buttons: [{ id: "stop", label: "Stop it now and quit" }, { id: "wait", label: "Keep waiting" }],
  preferred: "wait",
});

export const unsavedQuestion: Question<"back" | "discard"> = {
  message: "Some files have changes that are not saved.",
  detail: "If you continue, these changes are lost.",
  buttons: [{ id: "discard", label: "Continue without saving" }, { id: "back", label: "Go back" }],
  preferred: "back",
};

export const crashQuestion: Question<"restart" | "logs" | "quit"> = {
  message: "The MAS engine stopped unexpectedly.",
  detail: "Open files and unsaved text in the window are still there. An agent that was running is marked \"unknown\" and waits for you.",
  buttons: [{ id: "restart", label: "Start it again" }, { id: "logs", label: "Open the log folder" }, { id: "quit", label: "Quit" }],
};

export const pageCrashQuestion: Question<"reload" | "quit"> = {
  message: "The page of MAS Desktop stopped working.",
  detail: "The engine and its agents are not affected. Text you had not saved is lost.",
  buttons: [{ id: "reload", label: "Load the page again" }, { id: "quit", label: "Quit" }],
};

export const pageFailedQuestion = (reason: string): Question<"again" | "quit"> => ({
  message: "The page of MAS Desktop could not be loaded.",
  detail: `The engine and its agents are not affected.\n${reason}`,
  buttons: [{ id: "again", label: "Load the page again" }, { id: "quit", label: "Quit" }],
});

export const startFailedQuestion = (reason: string): Question<"again" | "data" | "logs" | "quit"> => ({
  message: "The MAS engine could not start.",
  detail: reason,
  buttons: [
    { id: "again", label: "Try again" },
    { id: "data", label: "Choose the data again" },
    { id: "logs", label: "Open the log folder" },
    { id: "quit", label: "Quit" },
  ],
});

/** Another engine holds the data folder. `work` is null when it does not say what it is doing. */
export const otherEngineQuestion = (stateDir: string, work: Work | null, found: boolean): Question<"finish" | "browser" | "again" | "quit"> => {
  if (!found) return {
    message: "Another program uses the MAS data.",
    detail: `${stateDir}\n\nIt may be a MAS that is just starting or ending.`,
    buttons: [{ id: "again", label: "Try again" }, { id: "quit", label: "Quit" }],
  };
  if (!work) return {
    message: "MAS is already running on this data.",
    detail: `${stateDir}\n\nMAS Desktop cannot stop it, because it is an older version or belongs to another MAS Desktop. Stop it where you started it, then try again.`,
    buttons: [{ id: "again", label: "Try again" }, { id: "quit", label: "Quit" }],
  };
  return {
    message: "MAS is already running on this data, started with the mas command.",
    detail: [stateDir, busy(work) ? `It is still working:\n${describeRuns(work)}` : "None of its agents is working.",
      "Only one MAS can use the data at a time."].join("\n\n"),
    buttons: [
      { id: "finish", label: busy(work) ? "Stop it when they finish, then start here" : "Stop it and start here" },
      { id: "browser", label: "Open it in the browser" },
      { id: "quit", label: "Quit" },
    ],
  };
};

export const waitingForOther = (work: Work | null): Question<"wait"> => ({
  message: "Waiting for the other MAS to finish.",
  detail: `${work ? describeRuns(work) + "\n\n" : ""}MAS Desktop starts by itself afterwards. This message closes then.`,
  buttons: [{ id: "wait", label: "Hide this message" }],
});
