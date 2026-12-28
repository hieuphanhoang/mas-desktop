/** What the desktop window offers its page. A browser has no such object. */
interface MasDesktop {
  /** The folders chosen in the Windows dialog; empty when it was cancelled. */
  pickFolders(): Promise<string[]>;
  /** Opens an address in the Owner's browser; false when the window refused it. */
  openLink(url: string): Promise<boolean>;
  engineStatus(): Promise<{ state: "running" | "stopping" | "stopped" }>;
  quit(): Promise<void>;
}

interface Window {
  masDesktop?: MasDesktop;
}
