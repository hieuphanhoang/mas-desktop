// What the service knows about a file, in words the Owner can use.
import type { FileWriter, LineEndings, ReadOnlyReason, TextEncoding } from "../api/types";

export const ENCODINGS: Record<TextEncoding, string> = {
  "utf-8": "UTF-8",
  "utf-16-le": "UTF-16 LE",
  "utf-16-be": "UTF-16 BE",
  "windows-1252": "Western European (Windows-1252)",
  "windows-1250": "Central European (Windows-1250)",
  "windows-1251": "Cyrillic (Windows-1251)",
  "windows-1253": "Greek (Windows-1253)",
  "windows-1254": "Turkish (Windows-1254)",
  "windows-1255": "Hebrew (Windows-1255)",
  "windows-1256": "Arabic (Windows-1256)",
  "windows-1257": "Baltic (Windows-1257)",
  "windows-1258": "Vietnamese (Windows-1258)",
  "windows-874": "Thai (Windows-874)",
  "shift_jis": "Japanese (Shift_JIS)",
  "euc-jp": "Japanese (EUC-JP)",
  "gb18030": "Chinese, simplified (GB18030)",
  "big5": "Chinese, traditional (Big5)",
  "euc-kr": "Korean (EUC-KR)",
};

export const LINE_ENDINGS: Record<LineEndings, string> = {
  none: "No line breaks",
  lf: "LF line endings",
  crlf: "CRLF line endings (Windows)",
  cr: "CR line endings (old Mac)",
  mixed: "Mixed line endings",
};

export const READ_ONLY: Record<ReadOnlyReason, string> = {
  binary: "Read-only: this is a binary file",
  too_large: "Read-only: this file is larger than 5 MiB",
  lfs_pointer: "Read-only: this is a Git LFS pointer; the real file is not in this folder",
  encoding_uncertain: "Read-only until you choose the encoding",
  encoding_lossy: "Read-only: saving would change characters you did not edit",
  protected: "Read-only: Git data, agent logs and prompts, and paths your project protects are not edited here",
  read_only_file: "Read-only: this file is marked read-only in Windows",
  hard_linked: "Read-only: this file has other names (hard links) that would keep the old text",
  unsupported_platform: "Read-only: saving files works only on Windows",
};

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  const kib = bytes / 1024;
  return kib < 1024 ? `${kib.toFixed(1)} KiB` : `${(kib / 1024).toFixed(1)} MiB`;
}

/** Who could change the file right now, one sentence per kind of access; empty when nobody can. */
export function writerWarnings(writers: FileWriter[]): string[] {
  const names = (state: FileWriter["state"]) => [...new Set(writers.filter((w) => w.state === state).map((w) => w.agent_name))];
  const list = (n: string[]) => (n.length < 2 ? n.join("") : `${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`);
  const running = names("running"), unknown = names("unknown"), terminal = names("terminal");
  return [
    running.length && `${list(running)} ${running.length > 1 ? "are" : "is"} running and could change this file.`,
    unknown.length && `${list(unknown)} may still be running and could change this file.`,
    terminal.length && `The open terminal of ${list(terminal)} could change this file.`,
  ].filter((s) => typeof s === "string");
}

const C_FILE = /\.(c|h|cc|cpp|cxx|hh|hpp|hxx|inl|ino)$/i;
export const isCFile = (path: string) => C_FILE.test(path);
export const isMarkdown = (path: string) => /\.(md|markdown)$/i.test(path);

/** "src/main.c" -> "main.c"; "D:/work/firmware/" -> "firmware"; a drive such as "D:/" stays. */
export const baseName = (path: string) => /([^/:]+)\/*$/.exec(path)?.[1] ?? path;
/** "src/main.c" -> "src"; "main.c" -> "". */
export const dirName = (path: string) => path.slice(0, Math.max(0, path.lastIndexOf("/")));
