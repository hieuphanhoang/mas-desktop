// What the Owner reads about work that stopped. The engine says what happened, the words are here.
import { threadKey, type AttentionItem } from "../api/types";
import { reasonText } from "./reasons";

const requests = (n: number, more = "") => (n === 1 ? `1 ${more}request waits` : `${n} ${more}requests wait`);

/** One line for the list. */
export function attentionTitle(e: AttentionItem): string {
  switch (e.kind) {
    case "missing_reply": return `${e.agent_name} did not reply`;
    case "run_failed": return e.run_id ? `A run of ${e.agent_name} failed` : `A request for ${e.agent_name} did not start`;
    case "run_unknown": return `MAS cannot tell whether ${e.agent_name} still works`;
    case "queue_paused": return `The queue of ${e.agent_name} is paused`;
    case "log_unavailable": return `The log ${e.log_id} cannot be read`;
    case "lead_missing": return "This project needs a new lead";
  }
}

/** What happened and what it means for the work. */
export function attentionText(e: AttentionItem): string {
  const why = reasonText(e.reason);
  switch (e.kind) {
    case "missing_reply": return `The run ended, but ${e.agent_name} wrote no reply. The thread still waits for it.`;
    case "run_failed": return `${why ?? "The run failed."} ${e.run_id ? "" : "No model was asked. "}The request still has no answer.`;
    case "run_unknown": return `${why ?? ""} Its queue is paused until you say that it has stopped.${e.waiting_count ? ` ${requests(e.waiting_count)}.` : ""}`.trim();
    case "queue_paused": return why
      ? `${why} The queue was paused so that no other request is lost.${e.waiting_count ? ` ${requests(e.waiting_count, "more ")}.` : ""}`
      : `${requests(e.waiting_count)} until you resume it.`;
    case "log_unavailable": return `${why ?? ""} Threads and questions of this project may be missing or old.`.trim();
    case "lead_missing": return why ?? "Choose who gets your requests.";
  }
}

/** The entry of the same problem now. A new try, a resumed queue or more waiting work gives it another ID. */
export function sameProblem(items: AttentionItem[], was: AttentionItem): AttentionItem | undefined {
  const lane = items.filter((e) => e.project_id === was.project_id && !!e.agent_id && e.agent_id === was.agent_id);
  return items.find((e) => e.attention_id === was.attention_id)
    ?? lane.find((e) => !!e.delivery_id && e.delivery_id === was.delivery_id)
    ?? lane.find((e) => !!e.thread_ref && !!was.thread_ref && threadKey(e.thread_ref) === threadKey(was.thread_ref))
    ?? lane.find((e) => e.kind === was.kind && (e.kind === "queue_paused" || e.kind === "run_unknown"));
}

/** The page that shows the agent of this entry, and its run when there is one. */
export function agentLink(e: Pick<AttentionItem, "project_id" | "agent_id" | "run_id">, run = false): string {
  const q = new URLSearchParams({ ...(e.agent_id ? { agent: e.agent_id } : {}), ...(run && e.run_id ? { run: e.run_id } : {}) });
  return `/agents/${encodeURIComponent(e.project_id)}?${q}`;
}
