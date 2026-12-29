// A thread at a glance: the request, the latest reply, and what its members wrote about changes, tests and review.
// The log has no fields for these, so this file only finds and quotes their words, each with the comment it is from.
// It judges nothing: "tests pass" stays a report, and a verdict counts only from a member who did not write the change.
import type { AgentConfig, ProjectConfig } from "../api/types";

export interface Comment {
  /** 1 for the first comment. */
  n: number;
  name: string;
  /** "29-12 11:43", as the log writes it. */
  time: string;
  body: string;
  /** The Markdown of the whole comment, with its signature. */
  source: string;
}
export interface Quote { n: number; name: string; time: string; text: string }
export interface Change extends Quote {
  /** Where the file is, when the text names a file in a folder of this project. */
  file?: { folder_id: string; path: string };
  href?: string;
}
export interface Review extends Quote {
  /** Null when the words are neither clearly a yes nor clearly a no. */
  result: "approved" | "changes" | null;
  /** Somebody else reported work after this verdict. */
  old: boolean;
  /** Why it does not count as an independent verdict. */
  problem: "own" | "unknown" | null;
}
export interface Summary {
  request: Quote;
  reply: Quote | null;
  /** What the Owner wrote after the latest reply. */
  owner: Quote | null;
  changes: Change[];
  evidence: Change[];
  /** Somebody reported work after the newest evidence. */
  evidenceOld: boolean;
  claims: Quote[];
  review: Review | null;
}

const SIGNED = /^\*\*\[([^,\]]+),\s*(\d\d)(\d\d),\s*(\d\d)(\d\d)\]\*\*\s*$/;

/** Runs over the lines and says for each whether it is inside a code block. The fences themselves count as inside. */
function eachLine(text: string, visit: (line: string, fenced: boolean) => void) {
  let fence: string | null = null;
  for (const line of text.split("\n")) {
    const mark = /^\s*(`{3,}|~{3,})/.exec(line)?.[1][0];
    const inside = fence !== null || !!mark;
    if (mark) fence = fence === mark ? null : fence ?? mark;
    visit(line, inside);
  }
}

/** What is above the first comment, and the comments. Together they are the whole text again. */
export function splitThread(markdown: string): { head: string; comments: Comment[] } {
  const head: string[] = [];
  const found: { name: string; time: string; lines: string[] }[] = [];
  eachLine(markdown.replace(/\r\n?/g, "\n"), (line, fenced) => {
    const s = fenced ? null : SIGNED.exec(line);
    if (s) found.push({ name: s[1].trim(), time: `${s[2]}-${s[3]} ${s[4]}:${s[5]}`, lines: [line] });
    else (found.length ? found[found.length - 1].lines : head).push(line);
  });
  return {
    head: head.join("\n"),
    comments: found.map(({ name, time, lines }, i) => {
      const source = lines.join("\n");
      return { n: i + 1, name, time, source, body: lines.slice(1).join("\n").trim().replace(/\n\s*-{3,}$/, "").trim() };
    }),
  };
}

/** The text without code blocks, quoted words of others and Markdown signs, line by line. */
function prose(body: string): string[] {
  const out: string[] = [];
  eachLine(body, (line, fenced) => {
    if (fenced || /^\s*>/.test(line)) return;
    const text = line.replace(/^\s*(?:[-*+]\s+|\d+[.)]\s+|#{1,6}\s+)?/, "").replace(/\*\*/g, "").replace(/\s*\|\s*/g, " ").trim();
    if (text && !/^[-:\s|]*$/.test(text)) out.push(text);
  });
  return out;
}
const sentences = (body: string) => prose(body).flatMap((line) => line.split(/(?<=[.!?])\s+/));

/** The start of a comment on one line. */
export function excerpt(body: string, most = 320): string {
  const text = prose(body).join(" ").replace(/`/g, "") || (body.trim() ? "(only code or a quote)" : "(empty)");
  return text.length <= most ? text : `${text.slice(0, most).replace(/\s+\S*$/, "")} ...`;
}

// ---- files, commits and links

const KNOWN = /\.(?:pyi?|[cm]?[jt]sx?|jsonl?|mdx?|txt|rst|s?css|less|html?|xml|svg|ya?ml|toml|ini|cfg|conf|sh|ps1|bat|cmd|c|h|cc|cpp|cxx|hpp|ino|cs|java|kts?|go|rs|rb|php|lua|swift|sql|proto|vue|svelte|ipynb|csv|lock|log|cmake|png|jpe?g|gif|webp)$/i;
const BARE = /^(?:Makefile|Dockerfile|LICENSE|CMakeLists\.txt|Kconfig)$/;

/** The file that a text names, or null when it is something else, such as a command. */
export function namedFile(text: string, author: AgentConfig | undefined, config: ProjectConfig | undefined): { folder_id: string; path: string } | null {
  const folders = config?.folders ?? [];
  let path = text.trim().replace(/\\/g, "/").replace(/(?:#L\d+(?:-L?\d+)?|:\d+(?:[-:]\d+)*)$/, "").replace(/^\.\//, "");
  let folder = author?.cwd_folder_id ?? folders[0]?.id;
  const inside = folders.find((f) => path.toLowerCase().startsWith(`${f.path.replace(/\/$/, "").toLowerCase()}/`));
  const at = path.indexOf(":");
  if (inside) { folder = inside.id; path = path.slice(inside.path.replace(/\/$/, "").length + 1); }
  else if (at > 1 && folders.some((f) => f.id === path.slice(0, at))) { folder = path.slice(0, at); path = path.slice(at + 1); }
  if (!folder || /[\s:*?"<>|()=,;$]/.test(path) || path.startsWith("/") || path.split("/").some((s) => s === "" || s === "." || s === "..")) return null;
  // The log itself and the file that an agent writes its answer into are no part of the work.
  if (path.startsWith(".handoff/") || /(?:^|\/)reply\.md$/.test(path)) return null;
  const name = path.slice(path.lastIndexOf("/") + 1);
  const file = path.includes("/") ? /[^.]\.[A-Za-z][A-Za-z0-9]{0,9}$/.test(name) || BARE.test(name) : KNOWN.test(name) || BARE.test(name);
  return file ? { folder_id: folder, path } : null;
}

const TOKENS = /\[([^\]]+)\]\(([^)\s]+)\)|`([^`]+)`|(https?:\/\/[^\s<>)\]"'`]+)|\bcommits?\b[\s:(]*([0-9a-f]{7,40})\b|(?<![^\s(,;:])((?:[\w.@+-]+\/)+[\w.@+-]*\w)/gi;
const isCommit = (s: string) => /^[0-9a-f]{7,40}$/.test(s) && /\d/.test(s) && /[a-f]/.test(s);
const CHANGE_LINK = /\/(?:pull|pulls|merge_requests|commit|commits|compare)\/[\w.-]/;
const TEST_LINK = /\/(?:actions\/runs|pipelines?|builds?|jobs?|checks)\/\w/;
const TEST_FILE = /(?:^|[-_./])(?:logs?|outputs?|reports?|results?|junit|coverage|tests?)(?:[-_.][\w.-]*)?\.(?:log|txt|xml|html?|json|md|csv|tap|trx|out)$/i;

/** The files, commits and links that a sentence names. */
function named(sentence: string, author: AgentConfig | undefined, config: ProjectConfig | undefined) {
  const out: { text: string; file?: Change["file"]; href?: string; commit?: boolean }[] = [];
  for (const [, label, target, code, url, commit, path] of sentence.matchAll(TOKENS)) {
    const link = (url ?? (/^https?:\/\//.test(target ?? "") ? target : ""))?.replace(/[.,;:]+$/, "");
    if (link) { out.push({ text: label ?? link, href: link }); continue; }
    const text = target ?? code ?? commit ?? path;
    if (isCommit(text)) { out.push({ text, commit: true }); continue; }
    const file = namedFile(text, author, config);
    if (file) out.push({ text: file.path, file });
  }
  return out;
}

// ---- tests

const TESTS = /\b(?:tests?|untested|pytest|vitest|jest|mocha|unittest|ctest|CI)\b/i;
const RESULT = /\b(?:pass(?:es|ed|ing)?|fail(?:s|ed|ing|ures?)?|green|ok|succeed(?:s|ed)?|success(?:ful|fully)?|broken|skipped|run|ran|untested|none)\b/i;
/** "Make sure the tests pass" asks for something; it reports nothing. */
const ASKS = /^(?:run|use|start|execute)\b|\b(?:please|must|should|make sure|ensure|need to|needs to|until|if|when|once|let me know)\b|\?$/i;
/** Lines with which test programs end. */
const OUTPUT = new RegExp([
  /\b\d+\s+(?:(?:tests?|specs?|examples?)\s+)?(?:passed|failed|passing|failing|skipped)\b/, // pytest, Vitest, Jest, Mocha
  /\btest result: (?:ok|failed)\b/, // cargo
  /^\s*(?:# |\u2139 )?(?:tests|pass|fail) \d+\s*$/, // node --test
  /^\s*(?:not )?ok \d+\b/, // TAP
  /^\s*(?:--- )?(?:PASS|FAIL|ok)(?::|\s).*\d/, // go test
  /\bRan \d+ tests? in\b|\bTests run: ?\d+|\b\d+% tests passed\b|\bTotal tests: ?\d+|\[\s*(?:PASSED|FAILED)\s*\]\s*\d+ test/, // unittest, JUnit, CTest, .NET, GoogleTest
  /\b(?:Passed|Failed)!\s|\b\d+ Tests? \d+ Failures?\b/, // .NET, Unity
].map((r) => r.source).join("|"), "i");

/** The lines of a pasted test output that say how it ended, or null. */
function outcome(body: string): string | null {
  const found: string[] = [];
  eachLine(body, (line, fenced) => { if (fenced && OUTPUT.test(line)) found.push(line.trim().replace(/^=+\s*|\s*=+$/g, "").replace(/\s+/g, " ")); });
  return found.length ? found.slice(-3).join(" - ") : null;
}

// ---- review

const VERDICT = /^(?:(?:my|final|review)\s+)*(?:verdict|review result)\s*[:=-]\s*(.+)$/i;
const SPOKEN = /^(?:i\s+(?:do not |don't |cannot |can't )?approve\b|(?:not\s+)?approved\b(?!\s+(?:by|in|at)\b)|lgtm\b|looks good to me\b|(?:changes requested|requesting changes|i request changes|rejected)\b)/i;
const NO = /\b(?:not|cannot|can't|don't|never)\b.{0,12}\b(?:approved?|accept(?:ed)?|pass(?:ed)?)\b|\bchanges? (?:are |is )?(?:requested|required|needed)\b|\brequest(?:ing|s)? changes\b|\breject(?:ed)?\b|\bneeds? (?:work|changes|fix)|\bfail(?:ed)?\b/i;
/** "No changes needed" is no request for changes. */
const NONE = /\b(?:no|without)\s+(?:\w+\s+)?(?:changes?|fix(?:es)?|failures?|objections?)\b[^.,;]*/gi;
const YES = /\bapproved?\b|\blgtm\b|\blooks good\b|\baccept(?:ed)?\b|\bpass(?:ed)?\b/i;

/** The words of a verdict in this comment, or null. */
function verdict(body: string): { text: string; result: Review["result"] } | null {
  for (const text of sentences(body)) {
    const words = VERDICT.exec(text)?.[1] ?? (SPOKEN.test(text) ? text : null);
    if (words) return { text, result: NO.test(words.replace(NONE, "")) ? "changes" : YES.test(words) ? "approved" : null };
  }
  return null;
}

const VERBS = "implemented|fixed|added|changed|created|removed|deleted|renamed|refactored|updated|wrote|rewrote|moved|committed|applied|migrated|replaced|extended|corrected|adjusted|introduced|ported";
/** "I added ...", "Fixed ...", "Changed files: ...": the author says that they changed something. */
const WROTE = new RegExp(`^(?:(?:(?:i|we)(?:['\u2019]ve| have)? (?:now |also |then |just )?)?(?:${VERBS})\\b(?! by\\b)|(?:changed files|files changed|changes made|what (?:i )?changed)\\b)`, "i");
const DID = /^(?:done|finished|completed|ready)\b/i;
/** "Please review my change": the asker brings work that is done. */
const FOR_REVIEW = /^(?:(?:please|can you|could you|kindly)\s+)?(?:do an? |make an? )?(?:independent(?:ly)?\s+)?review\b|\b(?:needs?|want|request(?:ing)?)\s+(?:an?\s+|your\s+)?(?:\w+\s+)?review\b/i;

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();
const quote = ({ n, name, time }: Comment, text: string): Quote => ({ n, name, time, text });
const cut = (words: string, s = words.replace(/`/g, "")) => (s.length <= 240 ? s : `${s.slice(0, 240).replace(/\s+\S*$/, "")} ...`);

export function summarize(comments: Comment[], config: ProjectConfig | undefined): Summary | null {
  if (!comments.length) return null;
  const member = (name: string) => config?.agents.find((a) => same(a.name, name));
  const isOwner = (c: Comment) => same(c.name, "Owner");
  const [first] = comments;
  const agents = comments.filter((c) => !isOwner(c));
  const reply = [...agents].reverse().find((c) => !same(c.name, first.name)) ?? null;
  const owner = [...comments].reverse().find((c) => isOwner(c) && c.n > (reply?.n ?? comments.length)) ?? null;

  const changes: Change[] = [], evidence: Change[] = [], claims: Quote[] = [];
  const worked = new Set<number>(), wrote = new Set<number>();
  for (const c of agents) {
    const proof: Change[] = [], said: Quote[] = [];
    const reviews = c !== first && !!verdict(c.body); // the files in a review are what somebody read
    const output = outcome(c.body);
    if (output) proof.push(quote(c, cut(output)));
    for (const line of sentences(c.body)) {
      if (WROTE.test(line)) wrote.add(c.n);
      if (WROTE.test(line) || DID.test(line) || (c === first && FOR_REVIEW.test(line))) worked.add(c.n);
      const about = TESTS.test(line);
      let linked = false;
      for (const { text, file, href, commit } of named(line, member(c.name), config)) {
        if (href ? TEST_LINK.test(href) || (about && !CHANGE_LINK.test(href)) : about && file && TEST_FILE.test(file.path)) {
          proof.push({ ...quote(c, text), file, href });
          linked = true;
        } else if (!reviews && (file || commit || (href && CHANGE_LINK.test(href)))) {
          // A request can name a file that is still to be changed.
          if (c !== first || !file) worked.add(c.n);
          if (!changes.some((x) => x.text === text && x.file?.folder_id === file?.folder_id)) changes.push({ ...quote(c, text), file, href });
        }
      }
      if (about && !linked && RESULT.test(line) && !ASKS.test(line)) said.push(quote(c, cut(line)));
    }
    // Only the newest comment that says something about tests counts: older results are about older work.
    if (proof.length) evidence.splice(0, evidence.length, ...proof.slice(0, 3));
    if (said.length) claims.splice(0, claims.length, ...said.slice(0, 2));
  }

  /** Somebody reported work after this comment. */
  const workAfter = (n: number) => agents.some((c) => c.n > n && worked.has(c.n) && !verdict(c.body));
  let review: Review | null = null;
  for (const c of [...agents].reverse()) {
    const v = c === first ? null : verdict(c.body);
    if (!v) continue;
    const own = agents.some((x) => wrote.has(x.n) && same(x.name, c.name));
    const other = agents.some((x) => x.n < c.n && worked.has(x.n) && !same(x.name, c.name));
    const problem = own ? "own" : other || member(c.name)?.owns.length === 0 ? null : "unknown";
    const found: Review = { ...quote(c, cut(v.text)), result: v.result, old: workAfter(c.n), problem };
    review ??= found;
    // An independent verdict goes before what somebody said about their own work later.
    if (!problem) { review = found; break; }
  }
  return {
    request: quote(first, excerpt(first.body)),
    reply: reply && quote(reply, excerpt(reply.body)),
    owner: owner && quote(owner, excerpt(owner.body)),
    changes, evidence, review,
    evidenceOld: evidence.length > 0 && workAfter(evidence[0].n),
    claims: claims.filter((c) => !evidence.length || c.n > evidence[0].n),
  };
}
