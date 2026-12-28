// Places in files, as models write them in an answer: src/main.c:42, src\main.c:42-50, D:/p/src/main.c#L42 or
// "src/main.c, line 42". Whether the folder has such a file is asked from the service.

export interface FilePlace { path: string; line?: number }

const IN_WORDS = String.raw`lines? (\d+)(?:(?:-|–| to | and )\d+)?`;
const LINE = String.raw`(?::(\d+)(?:[-–:]\d+)?|#L(\d+)(?:-L?\d+)?|,? ${IN_WORDS}| \(${IN_WORDS}\))`;
const WHOLE = new RegExp(`^(.+?)${LINE}?$`, "i");
/** In running text only a path with an extension and a line is taken for a place. It starts where a word starts,
 *  which also keeps the search quick in a long text without spaces. */
const NOT_IN_PATH = "\\s:*?\"<>|()[\\]{},;'`";
const IN_TEXT = new RegExp(`(?<![^${NOT_IN_PATH}])(?:[a-z]:[\\\\/])?[^${NOT_IN_PATH}]+\\.[a-z][a-z\\d+]{0,9}${LINE}(?![\\w/\\\\])`, "gi");

/** What this text means when all of it is one place; null when it cannot be a file of the folder in `root`. */
export function placeOf(written: string, root: string): FilePlace | null {
  const m = written.length < 1100 ? WHOLE.exec(written.trim()) : null;
  if (!m) return null;
  const base = `${root.replace(/\/+$/, "")}/`, line = Number(m[2] ?? m[3] ?? m[4] ?? m[5]) || undefined;
  let path = m[1].replaceAll("\\", "/");
  if (path.toLowerCase().startsWith(base.toLowerCase())) path = path.slice(base.length);
  path = path.replace(/^(\.\/)+/, "");
  if (!line && !/\.[a-z\d+]{1,10}$/i.test(path)) return null;
  // The service refuses a whole list of names for a single one that no file can have.
  if (/[\u0000-\u001f:*?"<>|]/.test(path) || path.split("/").some((part) => !part || /^(\.\.?|\.git)$/i.test(part))) return null;
  return { path, line };
}

/** Running text cut into words and places. */
export function placesIn(text: string, root: string): (string | { written: string; place: FilePlace })[] {
  const cut: ReturnType<typeof placesIn> = [];
  let at = 0;
  for (const m of text.matchAll(IN_TEXT)) {
    const place = placeOf(m[0], root);
    if (!place) continue;
    if (m.index > at) cut.push(text.slice(at, m.index));
    cut.push({ written: m[0], place });
    at = m.index + m[0].length;
  }
  if (at < text.length) cut.push(text.slice(at));
  return cut;
}

/** The files that an answer could mean: in code marks, in links and in running text. */
export function filesNamed(markdown: string, root: string): string[] {
  const found = new Set<string>();
  const add = (written: string) => {
    const place = placeOf(written, root);
    if (place) found.add(place.path);
  };
  for (const m of markdown.matchAll(/`([^`\n]+)`/g)) add(m[1]);
  for (const m of markdown.matchAll(/\]\(<?([^()<>\n]+)>?\)/g)) add(unescaped(m[1]));
  for (const part of placesIn(markdown, root)) if (typeof part !== "string") found.add(part.place.path);
  return [...found];
}

/** The path a link means; "%20" stands for a space there. */
export function unescaped(href: string): string {
  try {
    return decodeURIComponent(href);
  } catch {
    return href;
  }
}
