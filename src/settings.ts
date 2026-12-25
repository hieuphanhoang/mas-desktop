// The app's own small settings file. What the page remembers stays in the page's storage.
import fs from "node:fs";
import path from "node:path";

export interface WindowPlace { x?: number; y?: number; width: number; height: number; maximized?: boolean }

export interface Settings {
  /** Chosen at the first start; without it, the app asks. */
  stateDir?: string;
  /** Kept, because the page's saved view belongs to this address. */
  port?: number;
  window?: WindowPlace;
}

const whole = (v: unknown): v is number => Number.isInteger(v);

/** Keeps only what is usable: a damaged file must never stop the app. */
export function clean(raw: unknown): Settings {
  const from = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const out: Settings = {};
  if (typeof from.stateDir === "string" && path.isAbsolute(from.stateDir)) out.stateDir = from.stateDir;
  if (whole(from.port) && from.port >= 1024 && from.port <= 65535) out.port = from.port;
  const w = from.window as Partial<WindowPlace> | undefined;
  if (w && whole(w.width) && whole(w.height)) {
    out.window = { width: Math.max(w.width, 400), height: Math.max(w.height, 300), maximized: w.maximized === true };
    if (whole(w.x) && whole(w.y)) Object.assign(out.window, { x: w.x, y: w.y });
  }
  return out;
}

export class SettingsFile {
  constructor(private readonly file: string) {}

  read(): Settings {
    try {
      return clean(JSON.parse(fs.readFileSync(this.file, "utf8")));
    } catch {
      return {};
    }
  }

  update(change: Settings): Settings {
    const next = { ...this.read(), ...change };
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    fs.writeFileSync(this.file + ".tmp", JSON.stringify(next, null, 2) + "\n");
    fs.renameSync(this.file + ".tmp", this.file);
    return next;
  }
}
