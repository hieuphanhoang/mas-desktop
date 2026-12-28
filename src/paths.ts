// Where the app keeps its own files, and where the engine is. The MAS_DESKTOP_* variables are for
// development and tests; daily use needs none of them. The engine is always the app's own: in the install
// folder, or in this repository. The app never looks for another copy of MAS.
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

const ENGINE = INSTALLED ? path.join(APP, "../engine") : path.resolve(env.MAS_DESKTOP_ENGINE ?? path.join(APP, "engine"));

export const python = (engine: string) => path.join(engine, INSTALLED ? "python/python.exe" : "backend/.venv/Scripts/python.exe");
export const findEngine = () => (fs.existsSync(python(ENGINE)) ? ENGINE : null);

/** Every place where MAS may already have data, apart from this app's own folder: the one that the mas
 *  command of this repository uses, and the one of an installed mas command. */
export const existingData = (): string[] =>
  env.MAS_DESKTOP_EXISTING ? (JSON.parse(env.MAS_DESKTOP_EXISTING) as string[])
    : [...(INSTALLED ? [] : [path.join(ENGINE, "backend/state")]), path.join(LOCAL, "mas/state")];

/** Real agents, unless a test asks for simulated ones. */
export const engineMode = (): string[] => (env.MAS_DESKTOP_ENGINE_ARGS ? (JSON.parse(env.MAS_DESKTOP_ENGINE_ARGS) as string[]) : ["--real-adapters"]);
