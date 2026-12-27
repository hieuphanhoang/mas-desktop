// Where the app keeps its own files, and where the engine is. The MAS_DESKTOP_* variables are for
// development and tests; daily use needs none of them. An installed app has its engine in its own
// folder and never looks for a checkout.
import fs from "node:fs";
import path from "node:path";

const env = process.env;
const LOCAL = env.LOCALAPPDATA ?? path.join(env.USERPROFILE ?? ".", "AppData/Local");
const APP = path.join(__dirname, "..");

/** The installer packs the app into one archive. */
export const INSTALLED = APP.endsWith(".asar");
/** "MAS Desktop". A test build of the installer has another name, and with it other data. */
export const NAME = (JSON.parse(fs.readFileSync(path.join(APP, "package.json"), "utf8")) as { productName: string }).productName;
/** The Start menu entry carries the same id (packaging/electron-builder.cjs), so Windows sees one app. */
export const APP_ID = NAME.replaceAll(" ", ".");

/** Settings, logs, page storage and, unless the Owner chose otherwise, the MAS data. */
export const DATA = path.resolve(env.MAS_DESKTOP_DATA ?? path.join(LOCAL, NAME));
export const LOGS = path.join(DATA, "logs");

/** MAS checkouts, best first: "engine" is the one this app is developed with. */
const CHECKOUTS = INSTALLED ? [] : env.MAS_DESKTOP_ENGINE ? [path.resolve(env.MAS_DESKTOP_ENGINE)] : [path.join(APP, "engine"), path.join(APP, "../multi-agents-system/mas")];

export const python = (engine: string) => path.join(engine, INSTALLED ? "python/python.exe" : "backend/.venv/Scripts/python.exe");
export const findEngine = () => (INSTALLED ? [path.join(APP, "../engine")] : CHECKOUTS).find((dir) => fs.existsSync(python(dir))) ?? null;

/** Every place where MAS may already have data, apart from this app's own folder. */
export const existingData = (): string[] =>
  env.MAS_DESKTOP_EXISTING ? (JSON.parse(env.MAS_DESKTOP_EXISTING) as string[])
    : [...CHECKOUTS.map((dir) => path.join(dir, "backend/state")), path.join(LOCAL, "mas/state")];

/** Real agents, unless a test asks for simulated ones. */
export const engineMode = (): string[] => (env.MAS_DESKTOP_ENGINE_ARGS ? (JSON.parse(env.MAS_DESKTOP_ENGINE_ARGS) as string[]) : ["--real-adapters"]);
