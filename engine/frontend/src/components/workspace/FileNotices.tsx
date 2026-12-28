import { useEffect, useState, type ReactNode } from "react";
import { ApiError } from "../../api/client";
import type { FileDocument, TextEncoding } from "../../api/types";
import { copyText } from "../../lib/copyText";
import { ENCODINGS } from "../../lib/fileFacts";
import { isChanged, isGone, type FileSnapshot, type OpenFile } from "../../lib/openFile";
import { Button, ErrorNote } from "../ui";
import { EncodingSelect } from "./FileStatus";

function Notice({ tone, actions, children }: { tone: "warn" | "bad"; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className={`notice notice--${tone}`} role={tone === "bad" ? "alert" : "status"}>
      <div className="notice__text">{children}</div>
      {actions && <div className="row">{actions}</div>}
    </div>
  );
}

/** What the Owner should know or decide about an open file, above its text. */
export function FileNotices({ file, s, onEncoding, onPlace }: {
  file: OpenFile;
  s: FileSnapshot;
  onEncoding: (encoding?: TextEncoding) => void;
  /** Shows a place of the text; both numbers start at 1. */
  onPlace: (line: number, column: number) => void;
}) {
  const { doc } = s;
  if (!doc) return null;
  return (
    <>
      {isGone(s) && (doc.kind === "text"
        ? <Notice tone="bad" actions={<CopyText file={file} />}>This file is no longer on disk. Its text is still here; copy it if you need it.</Notice>
        : <Notice tone="bad">This file is no longer on disk.</Notice>)}
      {isChanged(s) && !s.compare && (s.dirty
        ? <Notice tone="warn" actions={<Button onClick={() => void file.compare()}>Compare</Button>}>Changed on disk since you opened it. Your unsaved edits are still here.</Notice>
        : <Notice tone="warn" actions={<Button onClick={() => void file.reload()}>Reload</Button>}>Changed on disk since you opened it.</Notice>)}
      {s.unsure && !isGone(s) && !isChanged(s) && !s.compare && (
        <Notice tone="warn" actions={<Button onClick={() => void file.compare()}>Check now</Button>}>
          MAS cannot tell whether this file changed on disk: it is larger than 5 MiB now, or another program holds it open. Saving never overwrites a newer version.
        </Notice>
      )}
      <GuessedEncoding doc={doc} onEncoding={onEncoding}>The encoding of this file is a guess. Check that the text looks right.</GuessedEncoding>
      {s.problem && !isGone(s) && <Problem file={file} s={s} problem={s.problem} onPlace={onPlace} />}
    </>
  );
}

/** The service could not be sure how the text is stored: the Owner decides. */
export function GuessedEncoding({ doc, onEncoding, children }: { doc: Pick<FileDocument, "encoding" | "encoding_source">; onEncoding: (encoding?: TextEncoding) => void; children: ReactNode }) {
  const { encoding } = doc;
  if (!encoding || doc.encoding_source !== "guessed") return null;
  return (
    <Notice tone="warn" actions={<>
      <Button onClick={() => onEncoding(encoding)}>Keep {ENCODINGS[encoding]}</Button>
      <EncodingSelect first="Choose another encoding" onChange={onEncoding} />
    </>}>
      {children}
    </Notice>
  );
}

/** Why the last read or save did not work, and what can be done about it. The text is still in the tab. */
function Problem({ file, s, problem: { of, error }, onPlace }: { file: OpenFile; s: FileSnapshot; problem: NonNullable<FileSnapshot["problem"]>; onPlace: (line: number, column: number) => void }) {
  const code = error instanceof ApiError ? error.code : null;
  const dismiss = <Button variant="ghost" onClick={() => file.dismissProblem()}>Dismiss</Button>;
  if (code === "file_busy" && of === "save") {
    // While both versions are shown, the Owner had chosen to save over the one on disk.
    return (
      <Notice tone="bad" actions={<><Button onClick={() => void file.save(s.compare ?? undefined)} disabled={s.saving}>Try again</Button>{dismiss}</>}>
        Not saved: another program is holding this file open.
      </Notice>
    );
  }
  if (code === "unencodable_text") {
    const places = (error as ApiError).body?.details ?? [], encoding = (s.compare ?? s.doc)?.encoding;
    return (
      <Notice tone="bad" actions={dismiss}>
        Not saved: {encoding ? ENCODINGS[encoding] : "the encoding of this file"} has no code for some characters. Replace them, then save again.
        <ul className="notice__places">
          {places.map((p, i) => {
            const at = /(\d+)(?:\D+(\d+))?\D*$/.exec(p.location);
            return <li key={i}>{at ? <button type="button" className="linklike" onClick={() => onPlace(Number(at[1]), Number(at[2] ?? 1))}>Line {at[1]}{at[2] && `, column ${at[2]}`}</button> : p.location}: {p.message}</li>;
          })}
        </ul>
      </Notice>
    );
  }
  return <div className="notice__error">{of === "save" && <b>Not saved.</b>}<ErrorNote error={error} />{dismiss}</div>;
}

function CopyText({ file }: { file: OpenFile }) {
  const [done, setDone] = useState<boolean | null>(null);
  useEffect(() => file.onText(() => setDone(null)), [file]);
  return (
    <>
      {done === false && <span>Copying did not work. Select the text and press Ctrl+C.</span>}
      <Button onClick={async () => setDone(await copyText(file.text()))}>{done ? "Copied" : "Copy the text"}</Button>
    </>
  );
}
