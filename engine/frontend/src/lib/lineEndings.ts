// The editor counts every line break as one character and forgets which kind it was. A save must not
// touch lines the Owner did not edit, so the text to write is rebuilt from the original and the edits.
import type { ChangeSet, Text } from "@codemirror/state";

const BREAK = /\r\n?|\n/g;

/** The ending most lines of the text have; new lines get it. "\n" for a text without line breaks. */
export function mainEnding(text: string): "\n" | "\r\n" | "\r" {
  let lf = 0, crlf = 0, cr = 0;
  for (const [b] of text.matchAll(BREAK)) {
    if (b === "\n") lf++;
    else if (b === "\r") cr++;
    else crlf++;
  }
  return crlf > lf && crlf >= cr ? "\r\n" : cr > lf ? "\r" : "\n";
}

/** `original` with the edits applied. Every line ending outside the edits stays exactly as it was. */
export function withOriginalEndings(original: string, changes: ChangeSet, eol: string): string {
  const out: string[] = [];
  let loneCr = false; // the text so far ends with a "\r" that is a line break of its own
  const push = (s: string) => {
    if (!s) return;
    // An edit can remove everything between two line breaks: "\r" and "\n" side by side would be read as one.
    if (loneCr && s[0] === "\n") out.push("\r");
    out.push(s);
    loneCr = s.endsWith("\r");
  };

  // Walks along the original: `at` is where the editor's position `pos` is in it.
  let at = 0, pos = 0, crlf = original.indexOf("\r\n");
  const goTo = (target: number) => {
    while (crlf >= 0 && pos + (crlf - at) < target) {
      pos += crlf - at + 1;
      at = crlf + 2;
      crlf = original.indexOf("\r\n", at);
    }
    at += target - pos;
    pos = target;
    return at;
  };

  let kept = 0;
  changes.iterChanges((fromA, toA, _fromB, _toB, inserted) => {
    const start = goTo(fromA);
    push(original.slice(kept, start));
    kept = goTo(toA);
    insertedPieces(original.slice(start, kept), inserted, eol).forEach(push);
  });
  push(original.slice(kept));
  return out.join("");
}

/** The lines and line breaks of an inserted text. Lines that were already there at its start or end, such
 *  as deleted lines brought back by Undo, keep the ending they had. */
function insertedPieces(replaced: string, inserted: Text, eol: string): string[] {
  const lines = inserted.toJSON();
  const breaks: string[] = Array(lines.length - 1).fill(eol);
  const oldLines = replaced.split(BREAK), oldBreaks = replaced.match(BREAK) ?? [];
  const shared = Math.min(breaks.length, oldBreaks.length);
  let head = 0, tail = 0;
  while (head < shared && lines[head] === oldLines[head]) { breaks[head] = oldBreaks[head]; head++; }
  while (tail < shared - head && lines[breaks.length - tail] === oldLines[oldBreaks.length - tail]) {
    tail++;
    breaks[breaks.length - tail] = oldBreaks[oldBreaks.length - tail];
  }
  return lines.flatMap((line, i) => (i ? [breaks[i - 1], line] : [line]));
}
