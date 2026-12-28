// First start: use the MAS data that is already on this computer, move it, or start fresh. It runs
// before the engine, because a running engine blocks the move and would start waiting tasks.
import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import { python } from "./paths";
import { count, type Question } from "./words";

/** One entry of `mas state-info`. The numbers are null while another MAS uses the folder. */
export interface StateInfo {
  path: string;
  registry: boolean;
  in_use: boolean;
  projects: number | null;
  queued: number | null;
  unfinished: number | null;
  terminals: number | null;
  problem: string | null;
}

export type Ask = <Id extends string>(question: Question<Id>) => Promise<Id>;

const run = promisify(execFile);

async function mas(engine: string, ...args: string[]): Promise<string> {
  const { stdout } = await run(python(engine), ["-I", "-X", "utf8", "-m", "mas_backend", ...args], { windowsHide: true, timeout: 120_000, maxBuffer: 1024 * 1024 });
  return stdout;
}

export const readStates = async (engine: string, folders: string[]) => JSON.parse(await mas(engine, "state-info", ...folders)) as StateInfo[];

/** Why the data cannot be moved now, or null. The same rules as `mas state-import`. */
export function moveBlocker(info: StateInfo): string | null {
  if (info.in_use) return "MAS is using it now";
  const work = [info.queued && count(info.queued, "waiting task"), info.unfinished && count(info.unfinished, "unfinished run"),
    info.terminals && count(info.terminals, "open terminal")].filter(Boolean);
  return work.length ? `it still has ${work.join(", ")}` : null;
}

function describe(info: StateInfo): string {
  if (info.in_use) return `${info.path}\nMAS is running on it now.`;
  const lines = [info.path, count(info.projects ?? 0, "project")];
  if (info.queued) lines.push(`${count(info.queued, "task is", "tasks are")} waiting. If you use this data, they start as soon as MAS starts and use your model quota.`);
  return lines.join("\n");
}

export type Choice = "use" | "move" | "fresh" | "other" | "quit";

export function dataQuestion(info: StateInfo, more: boolean): Question<Choice> {
  const blocker = moveBlocker(info);
  return {
    message: "MAS data is already on this computer. What should MAS Desktop do with it?",
    detail: [describe(info),
      "Use it: MAS Desktop and the mas command share this data. Only one of them can run at a time.",
      blocker ? `Moving is not possible now, because ${blocker}.` : "Move it: the data goes to MAS Desktop's own folder. The mas command then no longer starts on the old folder.",
      "Start fresh: the old data stays where it is, unchanged."].join("\n\n"),
    buttons: [
      { id: "use", label: "Use it" },
      ...(blocker ? [] : [{ id: "move" as const, label: "Move it" }]),
      { id: "fresh", label: "Start fresh" },
      ...(more ? [{ id: "other" as const, label: "Show the next data" }] : []),
      { id: "quit", label: "Quit" },
    ],
  };
}

/** An unused folder for a fresh start, never one that already holds data. */
export function freshFolder(data: string): string {
  for (let n = 1; ; n++) {
    const folder = path.join(data, n === 1 ? "state" : `state-${n}`);
    if (!fs.existsSync(path.join(folder, "registry.sqlite3")) && !fs.existsSync(path.join(folder, "migrated.json"))) return folder;
  }
}

/** The app's own data folders, the latest first: each fresh start beside old data makes a new one. */
export function ownFolders(data: string): string[] {
  const number = (name: string) => Number(/^state(?:-(\d+))?$/.exec(name)?.[1] ?? 1);
  const names = fs.existsSync(data) ? fs.readdirSync(data).filter((name) => /^state(-\d+)?$/.test(name)) : [];
  return (names.length ? names.sort((a, b) => number(b) - number(a)) : ["state"]).map((name) => path.join(data, name));
}

/** The folder with the MAS data to use, or null to quit. Changes nothing before the Owner chose. */
export async function chooseData(engine: string, data: string, places: string[], ask: Ask): Promise<string | null> {
  for (let at = 0; ;) {
    const seen = new Set<string>();
    const found = (await readStates(engine, [...ownFolders(data), ...places])).filter((info) => {
      const key = info.path.toLowerCase();
      return info.registry && !info.problem && !seen.has(key) && seen.add(key);
    });
    if (!found.length) return freshFolder(data);
    const info = found[at % found.length];
    const choice = await ask(dataQuestion(info, found.length > 1));
    if (choice === "quit") return null;
    if (choice === "use") return info.path;
    if (choice === "fresh") return freshFolder(data);
    if (choice === "other") { at++; continue; }
    const target = freshFolder(data);
    try {
      await mas(engine, "state-import", "--from", info.path, "--to", target);
      return target;
    } catch (error) {
      const reason = ((error as { stderr?: string }).stderr ?? String(error)).split("error: ").at(-1)!.trim();
      await ask({ message: "The data was not moved. It is still in its old place.", detail: reason, buttons: [{ id: "back", label: "Back" }] });
    }
  }
}
