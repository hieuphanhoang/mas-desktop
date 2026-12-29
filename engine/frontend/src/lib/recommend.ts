// Which model fits a request. These rules are all there is: the text of a request is sent nowhere for them. They name
// no model. Names, efforts and descriptions come from the list that the connection offers.
import type { ModelOption } from "../api/chats";
import type { AgentConfig, Connection, ConnectionStatus, FolderPreset } from "../api/types";
import { connectionName, misfit } from "./connections";

type Care = "low" | "medium" | "high";
interface Rule { label: string; writes: boolean; care: Care; why: string; words: RegExp }

/** Words that ask for a change. The second list makes something new or moves it, so it is never only a small touch. */
const FIXES = "correct|debug|fix|repair|solve", TOUCHES = `${FIXES}|change|clean up|improve|make|rename|update`;
const BUILDS = "add|build|convert|create|delete|extend|implement|migrate|move|port|refactor|remove|replace|rewrite|write";
/** "the change" and "how to add" do not ask for one. */
const asks = (verbs: string) => new RegExp(String.raw`(?<!\b(?:the|an?|my|your|our|this|that|these|those|each|every|last|latest|new|recent|of|how to)\s)\b(?:${verbs})\b`, "gi");
const LEAD_IN = String.raw`\b(?:(?:write|make|do|give|draft|propose|suggest|create|run|start) (?:me )?(?:an? |the )?(?:\w+ )?)?`;
/** The kinds of work. The words of a request decide which one it is, and the Owner can choose another one. */
export const WORK = {
  review: { label: "Review", writes: false, care: "high", why: "A review needs care more than speed.",
    words: new RegExp(LEAD_IN + String.raw`(?:review|audit|inspect|critique|second opinion|double[- ]check|(?:check|verify)\b)`, "gi") },
  plan: { label: "Plan or design", writes: false, care: "high", why: "A mistake in a plan costs more than the time to think.",
    words: new RegExp(LEAD_IN + String.raw`(?:plan|design|concept|proposal|architecture|compare|trade-?offs?)\b`, "gi") },
  question: { label: "Question", writes: false, care: "medium", why: "A question about the project needs reading more than long thinking.",
    words: /^(?:what|why|how|where|which|who|when|is|are|does|did|has|should|do (?:we|you|i|they))\b|\b(?:explain|describe|summari[sz]e|tell me|show me|find out)\b|\?\s*$/gi },
  small: { label: "Small change", writes: true, care: "low", why: "A small change does not need the strongest model.",
    words: /\b(?:typos?|spelling|wording|rename|reformat|one[- ]line|tiny|(?:small|quick|minor|simple|trivial) (?:change|fix|edit|task|update|tweak))\b/gi },
  fault: { label: "Find and fix a fault", writes: true, care: "high", why: "To find a fault needs care more than speed.",
    words: /\b(?:bugs?|faults?|crash\w*|broken|regressions?|race conditions?|deadlocks?|leaks?|errors?|fail(?:s|ing|ed|ure)?|wrong|hangs?)\b/gi },
  change: { label: "Normal change", writes: true, care: "medium", why: "This is normal work, so a middle effort is enough.", words: asks(`${TOUCHES}|${BUILDS}`) },
} satisfies Record<string, Rule>;
export type Work = keyof typeof WORK;

const READING: Work[] = ["review", "plan", "question"];
/** What can stand before the first word that counts. */
const OPENING = /^\s*(?:please|can you|could you|would you|will you|i want you to|i need you to|let's|now|and|but|also|so|then|first)\b[\s,:]*/i;
/** What an agent shall leave alone says nothing about the rest: "fix the crash, but do not change the API". */
const FORBIDDEN = /\b(?:do not|don't|never|without)\s+\w+/gi;
const has = (text: string, words: RegExp) => text.search(words) >= 0; // unlike test(), it always begins at the start
const at = (text: string, kind: Work) => text.search(WORK[kind].words);

/** What a request asks for, or null when none of the words above is in it. */
export function workOf(request: string): Work | null {
  const sentences = request.split(/(?<=[.!?;\n])\s+/).map((sentence) => {
    let text = sentence.trim();
    while (OPENING.test(text)) text = text.replace(OPENING, "");
    return text.replace(FORBIDDEN, " ");
  });
  // "How does it write the file?" only asks, but "check the tests and fix them" changes something.
  const wishes = sentences.filter((s) => at(s, "question") !== 0).map((s) => READING.reduce((rest, kind) => rest.replace(WORK[kind].words, " "), s)).join(" ");
  const text = sentences.join(" "), builds = has(wishes, asks(BUILDS));
  const kind = at(text, "small") >= 0 && !builds ? "small" : at(text, "fault") >= 0 && (!builds || has(wishes, asks(FIXES))) ? "fault" : null;
  if (at(wishes, "change") >= 0) return kind ?? "change";
  const read = READING.filter((k) => at(text, k) >= 0).sort((a, b) => at(text, a) - at(text, b))[0];
  return read ?? (/\bread[- ]only\b/i.test(text) ? "question" : kind);
}

/** An agent that checks the work of others: by its name, by how its role begins, or because only others may write. */
export const reviews = (a: Pick<AgentConfig, "id" | "name" | "role" | "owns">, team: Pick<AgentConfig, "id" | "owns">[]) =>
  /review|audit/i.test(a.name) || /^\W*(?:you )?(?:review|audit|check|verify)/i.test(a.role) || (!a.owns.length && team.some((x) => x.id !== a.id && x.owns.length > 0));

/** What the request says about the size of the team, if this team is not already right. Nobody is added or removed by it. */
export function teamAdvice(team: AgentConfig[], request: string, presets: Pick<FolderPreset, "label" | "config">[], saved: boolean): string | null {
  const other = (fits: (agents: AgentConfig[]) => boolean) => presets.find((p) => fits(p.config.agents))?.label;
  if (/\b(?:review|audit|second opinion|double[- ]check)/i.test(request) && !team.some((a) => reviews(a, team))) {
    const label = other((agents) => agents.some((a) => reviews(a, agents)));
    return `The request asks for a review, and an agent should not check its own work.${label ? ` The team "${label}" has a reviewer for that.` : " Add an agent that owns no path."}`;
  }
  if (team.length > 1 && !saved && workOf(request) === "small") {
    const label = other((agents) => agents.length === 1);
    return `This looks like a small change, and one agent is enough for it.${label ? ` You could use the team "${label}".` : ""}`;
  }
  return null;
}

// ---- the connection --------------------------------------------------------------------------

const NOT_READY: Record<Exclude<ConnectionStatus["state"], "ready">, string> = {
  sign_in_needed: "is not signed in", not_installed: "is not installed on this computer", unsupported: "cannot be used by this version of MAS",
  key_missing: "has no key any more", unclear: "did not say whether it is ready",
};
/** An address of the Owner's own without a key is stored like an API key, but nobody bills it. */
const nameOf = (c: Connection) => (c.key_hint === null ? c.name : connectionName(c));
export interface Candidate { connection: Connection; status?: ConnectionStatus }
export interface Found {
  connection: Connection | null;
  /** What stands in the way of the others, in whole sentences. */
  reasons: string[];
  /** What the Owner could do when nothing fits. */
  others: string[];
}

/** The connection in use if it is ready, else another subscription that is. An API key is never suggested in place of
 *  something else, because the provider bills each use. The same holds for opencode, whose logins can be keys. */
export function findConnection(list: Candidate[], present: string | null, agent?: AgentConfig): Found {
  const mine = (c: Connection) => !agent || c.agent_harnesses.some((h) => h === agent.harness);
  const against = ({ connection: c, status }: Candidate) =>
    !mine(c) ? `works only with agents of the type ${c.agent_harnesses.join(" or ")}` : status?.state !== "ready" ? NOT_READY[status?.state ?? "unclear"]
      : agent && misfit(c, agent) ? `does not fit the model ${agent.model}` : null;
  const subscription = (c: Connection) => c.kind === "sign_in" && c.connection_id !== "opencode";
  const say = (x: Candidate) => `${nameOf(x.connection)} ${against(x)}.`;
  const now = list.find((x) => x.connection.connection_id === present);
  if (now && !against(now)) return { connection: now.connection, reasons: [], others: [] };
  const next = list.find((x) => subscription(x.connection) && !against(x));
  if (next) return { connection: next.connection, reasons: now ? [say(now)] : [], others: [] };
  return {
    connection: null,
    reasons: list.filter((x) => against(x) && (mine(x.connection) || x.connection.kind === "api_key")).map(say),
    others: list.flatMap((x) => {
      const { connection: c, status } = x;
      const why = c.kind === "sign_in" ? "It can be billed for each use" : c.key_hint === null ? "MAS does not know what its models can do" : "The provider bills each use";
      if (!against(x)) return `${nameOf(c)} is ready. ${why}, so it is not chosen for you.`;
      return !mine(c) && subscription(c) && status?.state === "ready" ? `${c.name} is ready, for an agent of the type ${c.harness}.` : [];
    }),
  };
}

// ---- the model and its effort ----------------------------------------------------------------

/** These programs list the model that they recommend first. */
const PROGRAMS: Record<string, string> = { claude: "Claude Code", codex: "Codex", agy: "agy" };
const EFFORTS: Record<Care, string[]> = { low: ["low", "medium"], medium: ["medium", "high", "low"], high: ["high", "xhigh", "medium", "max"] };
const LIGHT = /\b(?:fast|fastest|quick|efficient|light|small|simple|simpler|easier|affordable)\b/i, OLD = /\b(?:legacy|previous)\b/i;

export interface Suggestion { model: string; label: string; effort: string | null; why: string }

/** Some lists name a model once for each effort, as in name-low and name-high. Together they are one model. */
function families(options: ModelOption[]) {
  const found = new Map<string, { of: Map<string, ModelOption>; plain: ModelOption }>();
  for (const o of options) {
    const [, name, effort] = (!o.efforts.length && /^(.+)-(low|medium|high|xhigh|max)$/.exec(o.model)) || [];
    const family = found.get(name ?? o.model) ?? { of: new Map(), plain: o };
    if (effort) family.of.set(effort, o);
    found.set(name ?? o.model, family);
  }
  return [...found.values()];
}

/** A model from the list of a connection. Null when it does not rank its models and none is chosen yet. */
export function findModel(options: ModelOption[], connection: Connection, work: Work, present: { model: string; effort: string | null }): Suggestion | null {
  const { care } = WORK[work], program = connection.kind === "sign_in" ? PROGRAMS[connection.connection_id] : undefined;
  if (!program || !options.length) {
    if (!present.model.trim()) return null;
    const known = options.find((o) => o.model === present.model);
    return {
      model: present.model, label: known?.label || present.model, effort: EFFORTS[care].find((e) => known?.efforts.includes(e)) ?? present.effort,
      why: options.length || !program ? `${nameOf(connection)} does not say which of its models fits what, so your model stays.` : "MAS could not get the list of models, so your model stays.",
    };
  }
  const all = families(options), light = care === "low" ? all.find(({ plain: { description: d } }) => d && LIGHT.test(d) && !OLD.test(d)) : undefined;
  const { of, plain } = light ?? all[0];
  const effort = EFFORTS[care].find((e) => of.has(e) || plain.efforts.includes(e)) ?? null, named = of.get(effort ?? "");
  const { model, label, description } = named ?? plain;
  return { model, label: label || model, effort: named ? null : effort, why: `${program} ${light ? "says about this model" : "lists this model first"}${description ? `: "${description.replace(/\.$/, "")}".` : "."}` };
}
