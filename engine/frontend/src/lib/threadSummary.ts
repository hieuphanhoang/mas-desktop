// A thread at a glance: the request, the latest reply, and what its members wrote about changes, tests and review.
// The log has no fields for these, so this file finds and quotes their words, each with the comment it is from. It
// judges as little as it can: "tests pass" stays a report, only a plain verdict line gets a label, and a verdict
// counts only from a member who did not write the change. In doubt the words are shown and nothing is claimed.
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
  /** Null when the words are neither plainly a yes nor plainly a no. */
  result: "approved" | "changes" | null;
  /** Why it does not count as an independent verdict. A stranger is nobody in the team of this project. */
  problem: "own" | "unknown" | "stranger" | null;
  /** Another member who wrote after this verdict. */
  later: string | null;
}
export interface Summary {
  request: Quote;
  reply: Quote | null;
  /** What the Owner wrote after the latest reply. */
  owner: Quote | null;
  changes: Change[];
  /** Pasted test output and linked test reports, from the newest comment that has some. */
  evidence: Change[];
  /** Who wrote after the evidence. */
  evidenceLater: string | null;
  claims: Quote[];
  /** The newest independent verdict of each member; without any, the newest one that does not count. */
  reviews: Review[];
}

const SIGNED = /^\*\*\[([^,\]]+),\s*(\d\d)(\d\d),\s*(\d\d)(\d\d)\]\*\*\s*$/;

/** For each line whether it is in a code block. A block that is never closed is none: it would hide what comes after it. */
function inCode(lines: string[]): boolean[] {
  const inside = lines.map(() => false);
  for (let i = 0; i < lines.length; i++) {
    const open = /^\s*(?:(`{3,})[^`]*|(~{3,}).*)$/.exec(lines[i]);
    if (!open) continue;
    const mark = open[1] ?? open[2];
    const end = lines.findIndex((line, j) => {
      const close = j > i ? /^\s*(`{3,}|~{3,})\s*$/.exec(line)?.[1] : undefined;
      return !!close && close[0] === mark[0] && close.length >= mark.length;
    });
    if (end < 0) continue;
    inside.fill(true, i, end + 1);
    i = end;
  }
  return inside;
}

/** What is above the first comment, and the comments. Together they are the whole text again. `hidden` counts the
 *  signatures inside code blocks: usually a quoted thread, but a block that was not closed hides real comments. */
export function splitThread(markdown: string): { head: string; comments: Comment[]; hidden: number } {
  const lines = markdown.replace(/\r\n?/g, "\n").split("\n"), code = inCode(lines);
  const head: string[] = [];
  const found: { name: string; time: string; lines: string[] }[] = [];
  let hidden = 0;
  lines.forEach((line, i) => {
    const s = SIGNED.exec(line);
    if (s && code[i]) hidden++;
    if (s && !code[i]) found.push({ name: s[1].trim(), time: `${s[2]}-${s[3]} ${s[4]}:${s[5]}`, lines: [line] });
    else (found.length ? found[found.length - 1].lines : head).push(line);
  });
  return {
    head: head.join("\n"),
    hidden,
    comments: found.map((c, i) => ({
      n: i + 1, name: c.name, time: c.time, source: c.lines.join("\n"),
      body: c.lines.slice(1).join("\n").trim().replace(/\n\s*-{3,}$/, "").trim(),
    })),
  };
}

/** The text without code blocks, quoted words of others and Markdown signs, line by line. */
function prose(body: string): string[] {
  const lines = body.split("\n"), code = inCode(lines);
  return lines.filter((line, i) => !code[i] && !/^\s*>/.test(line))
    .map((line) => line.replace(/^\s*(?:[-*+]\s+|\d+[.)]\s+|#{1,6}\s+)?/, "").replace(/\*\*/g, "").replace(/\s*\|\s*/g, " ").trim())
    .filter((line) => line && !/^[-:\s|]*$/.test(line));
}
const sentences = (body: string) => prose(body).flatMap((line) => line.split(/(?<=[.!?])\s+/));

const shorten = (text: string, most: number) => (text.length <= most ? text : `${text.slice(0, most).replace(/\s+\S*$/, "")} ...`);
/** The start of a comment on one line. */
export const excerpt = (body: string, most = 320) =>
  shorten(prose(body).join(" ").replace(/`/g, ""), most) || (body.trim() ? "(only code or a quote)" : "(empty)");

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
const TEST_FILE = /(?:^|[-_./])(?:logs?|outputs?|reports?|results?|junit|coverage)(?:[-_.][\w.-]*)?(?:\/[\w.-]+)*\.(?:log|txt|xml|html?|json|md|csv|tap|trx|out)$/i;

interface Named { text: string; file?: Change["file"]; href?: string }
/** The files, commits and links that a sentence names. */
function named(sentence: string, author: AgentConfig | undefined, config: ProjectConfig | undefined): Named[] {
  return [...sentence.matchAll(TOKENS)].flatMap(([, label, target, code, url, commit, path]): Named[] => {
    const link = (url ?? (/^https?:\/\//.test(target ?? "") ? target : ""))?.replace(/[.,;:]+$/, "");
    if (link) return [{ text: label ?? link, href: link }];
    const text = target ?? code ?? commit ?? path;
    if (isCommit(text)) return [{ text }];
    const file = namedFile(text, author, config);
    return file ? [{ text: file.path, file }] : [];
  });
}
/** "I read a.c" and "I did not change a.c" name files that are no change. */
const READ = /^(?:(?:i|we)(?:['\u2019]ve| have)? )?(?:also |just )?(?:read|checked|looked|reviewed|inspected|opened|compared)\b/i;
const LEFT_ALONE = /(?:\b(?:not|never|no|without)\b[^.]*|\b\w+n['\u2019]t )\b(?:chang|touch|edit|modif)\w*.*/i;

// ---- tests

const TESTS = /\b(?:tests?|untested|pytest|vitest|jest|mocha|unittest|ctest|CI)\b/i;
const RESULT = /\b(?:pass(?:es|ed|ing)?|fail(?:s|ed|ing|ures?)?|green|ok|succeed(?:s|ed)?|success(?:ful|fully)?|broken|skipped|run|ran|untested|none)\b/i;
const FAILS = /\bfail|\bbroken\b|\bnot (?:run|pass)|n['\u2019]t (?:run|pass)|\buntested\b|\bskipped\b/i;
/** "Make sure the tests pass" asks for something; it reports nothing. */
const ASKS = /^(?:run|use|start|execute|if|when|once|until|let me know)\b|\b(?:please|make sure|ensure)\b|\?$/i;
const WISHES = /\b(?:must|should|needs? to)\b/i;

/** The lines with which test programs say how a run ended. */
const OUTPUT = [
  /\b\d+ (?:(?:tests?|specs?|examples?) )?(?:passed|failed|passing|failing|skipped)\b/i, // pytest, Vitest, Jest, Mocha
  /\btest result: (?:ok|FAILED)\b/, // cargo
  /^(?:# |\u2139 )(?:tests|pass|fail) \d+$/, // node --test
  /^(?:not )?ok \d+ - /, // TAP
  /^(?:ok|FAIL) \S+ (?:\d[\d.]*s|\(cached\)|\[build failed\])|^--- (?:PASS|FAIL): /, // go test
  /^Ran \d+ tests? in\b|\bTests run: ?\d+|\b\d+% tests passed\b|^Total tests: ?\d+|\[ *(?:PASSED|FAILED) *\] \d+ test/, // unittest, JUnit, CTest, .NET, GoogleTest
  /^(?:Passed|Failed)! |\b\d+ Tests? \d+ Failures?\b/, // .NET, Unity
];
const BAD = /\b[1-9]\d* (?:\w+ )?(?:failed|failing|[Ff]ailures?|errors?)\b|^(?:not ok|FAIL|--- FAIL)\b|FAILED|\bfail [1-9]/;

/** How a pasted test output ended, with its failures first in mind; null when there is no such output. */
function outcome(body: string): string | null {
  const lines = body.split("\n"), code = inCode(lines);
  const found = lines.filter((_, i) => code[i]).map((line) => line.trim().replace(/^=+\s*|\s*=+$/g, "").replace(/\s+/g, " "))
    .filter((line) => OUTPUT.some((o) => o.test(line)));
  const bad = found.filter((line) => BAD.test(line)).slice(0, 2);
  const kept = new Set([...bad, ...found.slice(-3)]);
  return found.length ? [...kept].sort((a, b) => found.indexOf(a) - found.indexOf(b)).join(" - ") : null;
}

// ---- review

const VERDICT = /^(?:(?:my|final|review) )*(?:verdict|review result)\s*[:=-]\s*(.+)$/i;
/** The whole sentence is a verdict: "Approved, nice work.", but not "Approved parts: ..." or "Approved by the Owner". */
const SHORT = /^(?:i approve|approved|lgtm|looks good to me|changes requested|not approved|rejected)\s*(?:[.!,:;-].*)?$/i;
const YES = /^(?:i approve|approved?|accept(?:ed)?|pass(?:ed)?|lgtm|looks good(?: to me)?|ok(?:ay)?)\b/i;
const NO = /^(?:changes? (?:are )?(?:requested|required|needed)|request(?:ing)? changes|not (?:approved|accepted)|reject(?:ed)?|fail(?:ed)?|needs? (?:work|changes))\b/i;
/** "Approved once the timer is fixed" is no approval yet. */
const BUT = /\b(?:once|after|if|when|unless|until|except|provided|but|however|pending|or|not|cannot)\b|n['\u2019]t\b/i;

/** Words behind an approval that ask for something or tell of a failure: "Approved. Changes requested in led.c." */
const AGAINST = new RegExp([
  String.raw`(?<!\bno (?:\w+ )?)\bchanges? (?:are |is )?(?:requested|required|needed)\b`,
  String.raw`(?<!\b(?:0|no|zero|without|never) (?:\w+ )?)\b(?:fail(?:s|ed|ing|ures?)?|errors?)\b`,
  String.raw`\b(?:not approved|reject(?:ed)?|broken|but|however|once|unless|until|except|provided|pending|still|must|should|please|cannot|not yet|do not|needs?)\b|n['\u2019]t\b`,
].join("|"), "i");
/** "5 of 8", which is not all of them. */
const PART = /\b(\d+) ?(?:of|out of|\/) ?(?:the )?(\d+)\b/gi;
/** "Passed" alone is a verdict; "Passed 8 tests" is the result of a test. */
const RAN = /^pass(?:ed)?\b(?!\W*$)/i;
/** The start of a sentence that asks for changes, wherever it is in a review. */
const WANTS = /^(?:changes? (?:are |is )?(?:requested|required|needed)|request(?:ing)? changes|not approved|needs? (?:work|changes))\b/i;

/** The verdict that a comment gives, or null. A line "Verdict: ..." goes before every other word. It is quoted up to the end
 *  of its line, and it is an approval only when nothing there and no other verdict of the comment says something else. */
function verdict(body: string): { text: string; result: Review["result"] } | null {
  const all = prose(body).flatMap((line) => {
    const parts = line.split(/(?<=[.!?])\s+/).map((s) => s.replace(/^[`_\s]+|[`_\s]+$/g, ""));
    return parts.map((first, i) => ({ first, text: parts.slice(i).join(" ") }));
  });
  const last = (test: (s: string) => boolean) => all.filter((s) => test(s.first)).pop();
  const found = last((s) => VERDICT.test(s)) ?? last((s) => SHORT.test(s));
  if (!found) return null;
  const { first, text } = found, plain = (s: string) => VERDICT.exec(s)?.[1] ?? s, words = plain(first);
  if (NO.test(words)) return { text, result: "changes" };
  const other = all.find((s) => s !== found && !text.includes(s.first) && ((VERDICT.test(s.first) && !YES.test(plain(s.first))) || WANTS.test(s.first)));
  const clear = YES.test(words) && !BUT.test(words) && !RAN.test(words) && !AGAINST.test(text) && [...text.matchAll(PART)].every(([, a, b]) => a === b);
  return { text: other ? (all.indexOf(other) < all.indexOf(found) ? `${other.text} ... ${text}` : `${text} ... ${other.text}`) : text, result: clear && !other ? "approved" : null };
}

const EDITS = "implemented|fixed|added|changed|edited|modified|patched|created|removed|deleted|renamed|refactored|reworked|updated|wrote|rewrote|moved|committed|replaced|extended|corrected|adjusted|reverted|introduced|ported";
const VERBS = `${EDITS}|applied|migrated|done|finished|completed`;
const I_DID = new RegExp(`^(?:i|we)(?:['\u2019]ve| have)? (?:now |also |then |just )?(?:${VERBS})\\b(?! (?:nothing|none|no)\\b)`
  // Anywhere in a sentence: "The timer was wrong, so I edited led.c."
  + `|\\b(?:i|we)(?:['\u2019]ve| have)? (?:(?:now|also|then|just|already|even|\\w+ly) ){0,2}(?:(?:${EDITS})|made (?:\\w+ ){0,3}(?:changes?|edits?|fix(?:es)?|corrections?))\\b(?! (?:nothing|none|no)\\b)`
  + `|\\b(?:${EDITS}|written) by me\\b`, "i");
const DID = new RegExp(`^(?:(?:${VERBS})\\b(?! by\\b)|(?:changed files|files changed|changes made|what (?:i )?changed)\\s*:)`, "i");
/** "Please review my change": the asker brings work that is done. */
const FOR_REVIEW = /^(?:(?:please|can you|could you|kindly)\s+)?(?:do an? |make an? )?(?:independent(?:ly)?\s+)?review\b|\b(?:needs?|want|request(?:ing)?)\s+(?:an?\s+|your\s+)?(?:\w+\s+)?review\b/i;

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

/** `to` is the member that the thread was written to. */
export function summarize(comments: Comment[], to: string | null | undefined, config: ProjectConfig | undefined): Summary | null {
  if (!comments.length) return null;
  const [first] = comments;
  const member = (name: string) => config?.agents.find((a) => same(a.name, name));
  const quote = ({ n, name, time }: Comment, text: string, most = 240): Quote => ({ n, name, time, text: shorten(text.replace(/`/g, ""), most) });
  const isOwner = (c: Comment) => same(c.name, "Owner");
  const agents = comments.filter((c) => !isOwner(c));
  const verdicts = new Map(agents.filter((c) => c !== first).map((c) => [c.n, verdict(c.body)]));
  const forReview = sentences(first.body).some((s) => FOR_REVIEW.test(s));
  /** This member was asked to do the work, not to look at it. */
  const asked = (name: string) => !forReview && (to ?? "").split(",").some((t) => same(t.trim(), name));
  /** The author says that they did something. In a review, "Fixed ..." can be about the work of somebody else. */
  const reports = (c: Comment) => sentences(c.body).map((s) => s.replace(LEFT_ALONE, "")).some((s) => (I_DID.test(s)
    || (DID.test(s) && (!verdicts.get(c.n) || asked(c.name) || named(s, member(c.name), config).length > 0))));
  const worked = new Set(agents.filter(reports).map((c) => c.n));

  const changes: Change[] = [];
  let evidence: Change[] = [], claims: Quote[] = [];
  for (const c of agents) {
    const output = outcome(c.body);
    const proof: Change[] = output ? [quote(c, output)] : [], said: string[] = [];
    for (const s of sentences(c.body)) {
      const about = TESTS.test(s);
      for (const { text, file, href } of READ.test(s) ? [] : named(s.replace(LEFT_ALONE, ""), member(c.name), config)) {
        if (href ? TEST_LINK.test(href) : about && file && TEST_FILE.test(file.path)) proof.push({ ...quote(c, text), file, href });
        else if ((!href || CHANGE_LINK.test(href)) && (!verdicts.get(c.n) || worked.has(c.n))
          && !changes.some((x) => x.text === text && x.href === href && x.file?.folder_id === file?.folder_id)) changes.push({ ...quote(c, text), file, href });
      }
      if (about && RESULT.test(s) && !ASKS.test(s) && (FAILS.test(s) || !WISHES.test(s))) said.push(s);
    }
    // Only the newest comment that says something about tests counts: older results are about older work.
    if (proof.length) evidence = proof.slice(0, 3);
    if (said.length) claims = [...said.filter((s) => FAILS.test(s)), ...said.filter((s) => !FAILS.test(s))].slice(0, 3).map((s) => quote(c, s));
  }

  const reviews: Review[] = [];
  for (const c of [...agents].reverse()) {
    const v = verdicts.get(c.n);
    if (!v || reviews.some((r) => same(r.name, c.name))) continue;
    const others = agents.filter((x) => x.n < c.n && !same(x.name, c.name));
    const own = agents.some((x) => worked.has(x.n) && same(x.name, c.name));
    const other = others.some((x) => worked.has(x.n) || asked(x.name) || (x === first && forReview));
    const problem = !member(c.name) ? "stranger" : own || (asked(c.name) && !other) ? "own" : other || member(c.name)?.owns.length === 0 ? null : "unknown";
    const later = agents.filter((x) => x.n > c.n && !same(x.name, c.name)).pop()?.name ?? null;
    reviews.push({ ...quote(c, v.text, 800), result: v.result, problem, later });
  }
  const independent = reviews.filter((r) => !r.problem);
  const reply = agents.filter((c) => !same(c.name, first.name)).pop();
  const owner = reply && comments.filter((c) => isOwner(c) && c.n > reply.n).pop();
  return {
    request: { ...quote(first, ""), text: excerpt(first.body) },
    reply: reply ? { ...quote(reply, ""), text: excerpt(reply.body) } : null,
    owner: owner ? { ...quote(owner, ""), text: excerpt(owner.body) } : null,
    changes, evidence,
    evidenceLater: (evidence.length && agents.filter((c) => c.n > evidence[0].n && (!verdicts.get(c.n) || worked.has(c.n))).pop()?.name) || null,
    claims: claims.filter((c) => !evidence.length || c.n >= evidence[0].n),
    reviews: independent.length ? independent : reviews.slice(0, 1),
  };
}
