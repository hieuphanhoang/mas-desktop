// Where the app keeps its own files, and where the engine is. The MAS_DESKTOP_* variables are for
// development and tests; daily use needs none of them.
import fs from "node:fs";
import path from "node:path";

const env = process.env;

/** Settings, logs, page storage and, unless the Owner chose otherwise, the MAS data. */
export const DATA = path.resolve(env.MAS_DESKTOP_DATA ?? path.join(env.LOCALAPPDATA ?? path.join(env.USERPROFILE ?? ".", "AppData/Local"), "MAS Desktop"));
export const LOGS = path.join(DATA, "logs");

const APP = path.join(__dirname, "..");
/** MAS checkouts, best first: "engine" is the one this app is developed with. */
const CHECKOUTS = env.MAS_DESKTOP_ENGINE ? [path.resolve(env.MAS_DESKTOP_ENGINE)] : [path.join(APP, "engine"), path.join(APP, "../multi-agents-system/mas")];

export const python = (engine: string) => path.join(engine, "backend/.venv/Scripts/python.exe");
export const findEngine = () => CHECKOUTS.find((dir) => fs.existsSync(python(dir))) ?? null;

/** Every place where MAS may already have data, apart from this app's own folder. */
export const existingData = (): string[] =>
  env.MAS_DESKTOP_EXISTING ? (JSON.parse(env.MAS_DESKTOP_EXISTING) as string[])
    : [...CHECKOUTS.map((dir) => path.join(dir, "backend/state")), path.join(env.LOCALAPPDATA ?? "", "mas/state")];

/** Real agents, unless a test asks for simulated ones. */
export const engineMode = (): string[] => (env.MAS_DESKTOP_ENGINE_ARGS ? (JSON.parse(env.MAS_DESKTOP_ENGINE_ARGS) as string[]) : ["--real-adapters"]);
