// The one window. Its page may only talk to the app's own engine and gets no other rights.
import { BrowserWindow, Menu, screen, session, shell, type MenuItemConstructorOptions, type OnBeforeSendHeadersListenerDetails, type WebContents } from "electron";
import path from "node:path";
import type { WindowPlace } from "./settings";

const SECRET_HEADER = "X-MAS-Owner-Secret";

export interface EngineAccess { origin: string; secret: string }

/** Only https, and never with a user name in it, which could hide the real host. */
export function webLink(url: unknown): string | null {
  try {
    const link = new URL(String(url));
    return link.protocol === "https:" && !link.username && !link.password ? link.href : null;
  } catch {
    return null;
  }
}

export async function openLink(url: unknown): Promise<boolean> {
  const link = webLink(url);
  if (link) await shell.openExternal(link);
  return link !== null;
}

/** Adds the secret to one request only: the main frame of our window asks our engine for a session. */
export function withSecret(headers: Record<string, string>, url: string, mainFrame: boolean, engine: EngineAccess | null): Record<string, string> {
  const out = Object.fromEntries(Object.entries(headers).filter(([name]) => name.toLowerCase() !== SECRET_HEADER.toLowerCase()));
  const target = new URL(url);
  if (engine && mainFrame && target.origin === engine.origin && target.pathname === "/api/v1/session") out[SECRET_HEADER] = engine.secret;
  return out;
}

/** The page has no business outside its engine; developer tools load their own files. */
export function mayRequest(url: string, engine: EngineAccess | null): boolean {
  if (!URL.canParse(url)) return false;
  const target = new URL(url);
  return ["devtools:", "data:", "blob:"].includes(target.protocol) || (engine !== null && target.origin === engine.origin);
}

export function lockSession(engine: () => EngineAccess | null, main: () => WebContents | null): void {
  const s = session.defaultSession;
  s.setPermissionRequestHandler((_contents, _permission, done) => done(false));
  s.setPermissionCheckHandler(() => false);
  s.on("will-download", (event) => event.preventDefault());
  s.webRequest.onBeforeRequest((details, done) => done({ cancel: !mayRequest(details.url, engine()) }));
  s.webRequest.onBeforeSendHeaders((details: OnBeforeSendHeadersListenerDetails, done) => {
    const contents = main();
    const mainFrame = contents !== null && details.webContentsId === contents.id && !!details.frame && details.frame === contents.mainFrame;
    done({ requestHeaders: withSecret(details.requestHeaders, details.url, mainFrame, engine()) });
  });
}

/** For every page the app could ever hold: stay on the engine's address, open nothing. */
export function lockContents(contents: WebContents, engine: () => EngineAccess | null): void {
  contents.setWindowOpenHandler(({ url }) => {
    void openLink(url).catch(() => undefined); // a clicked https link opens in the browser; anything else does nothing
    return { action: "deny" };
  });
  const stay = (event: { url: string; preventDefault(): void }) => {
    if (!engine() || new URL(event.url).origin !== engine()!.origin) event.preventDefault();
  };
  contents.on("will-navigate", stay);
  contents.on("will-frame-navigate", stay);
  contents.on("will-redirect", stay);
  contents.on("will-attach-webview", (event) => event.preventDefault());
  contents.on("context-menu", (_event, params) => {
    const items: MenuItemConstructorOptions[] = [];
    if (params.isEditable) items.push({ role: "cut", enabled: params.editFlags.canCut }, { role: "paste", enabled: params.editFlags.canPaste });
    if (params.selectionText.trim()) items.unshift({ role: "copy" });
    if (items.length) Menu.buildFromTemplate([...items, { role: "selectAll" }]).popup();
  });
}

/** The saved place, unless that screen is gone. */
export function visiblePlace(place: WindowPlace | undefined): WindowPlace {
  const { width, height, x, y } = place ?? { width: 1440, height: 900 };
  if (x === undefined || y === undefined) return { width, height };
  const area = screen.getDisplayMatching({ x, y, width, height }).workArea;
  const onScreen = x < area.x + area.width - 80 && x + width > area.x + 80 && y >= area.y - 10 && y < area.y + area.height - 40;
  return onScreen ? { width, height, x, y } : { width, height };
}

/** Created hidden: showing it is the caller's decision. */
export function createWindow(place: WindowPlace | undefined, icon: string): BrowserWindow {
  return new BrowserWindow({
    ...visiblePlace(place), minWidth: 640, minHeight: 400, show: false, title: "MAS Desktop", icon, backgroundColor: "#0b1020", autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false, webviewTag: false,
      spellcheck: false, // it could fetch dictionaries from the internet
    },
  });
}

export const currentPlace = (window: BrowserWindow): WindowPlace => ({ ...window.getNormalBounds(), maximized: window.isMaximized() });
