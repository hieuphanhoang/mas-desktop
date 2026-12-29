import { agentLink, attentionText, attentionTitle, sameProblem } from "./attention";
import { attentionItem } from "../test/mockApi";

test("each kind says what happened and what it means, in words", () => {
  const say = (over: Parameters<typeof attentionItem>[0]) => [attentionTitle(attentionItem(over)), attentionText(attentionItem(over))];
  expect(say({})).toEqual(["Alpha did not reply", "The run ended, but Alpha wrote no reply. The thread still waits for it."]);
  expect(say({ kind: "run_failed", reason: "run_timeout" })).toEqual(["A run of Alpha failed", "The run took longer than the project allows, so MAS stopped it. The request still has no answer."]);
  expect(say({ kind: "run_failed", reason: "revision_conflict", run_id: null }))
    .toEqual(["A request for Alpha did not start", "The project's setup changed while this request waited. No model was asked. The request still has no answer."]);
  expect(say({ kind: "run_unknown", reason: "service_restarted", waiting_count: 1 }))
    .toEqual(["MAS cannot tell whether Alpha still works", "MAS was restarted during this run. Its queue is paused until you say that it has stopped. 1 request waits."]);
  expect(say({ kind: "queue_paused", reason: "sign_in_needed: Sign in to Claude.", waiting_count: 2 }))
    .toEqual(["The queue of Alpha is paused", "Sign in to Claude. The queue was paused so that no other request is lost. 2 more requests wait."]);
  expect(say({ kind: "queue_paused", reason: null, waiting_count: 2 })[1]).toBe("2 requests wait until you resume it.");
  expect(say({ kind: "log_unavailable", log_id: "main", reason: "Its file INDEX.md is missing." }))
    .toEqual(["The log main cannot be read", "Its file INDEX.md is missing. Threads and questions of this project may be missing or old."]);
  expect(say({ kind: "lead_missing", reason: "Alpha is no longer in this team. Choose a new lead." })[1]).toBe("Alpha is no longer in this team. Choose a new lead.");
});

test("a problem is found again under another ID, and never taken for another one", () => {
  const thread = (id: string) => ({ project_id: "p", log_id: "main", thread_id: id });
  const was = attentionItem();
  const again = attentionItem({ attention_id: "e2", delivery_id: "d2", kind: "run_failed" });
  const other = attentionItem({ attention_id: "e3", delivery_id: "d3", thread_ref: thread("AGENT-002") });
  expect(sameProblem([other, again, was], was)).toBe(was);
  expect(sameProblem([other, again], was)).toBe(again);
  expect(sameProblem([other], was)).toBeUndefined();
  expect(sameProblem([{ ...again, agent_id: "beta" }, { ...again, project_id: "q" }], was)).toBeUndefined();
  const paused = attentionItem({ kind: "queue_paused", thread_ref: null, delivery_id: null, run_id: null });
  expect(sameProblem([other, { ...paused, attention_id: "e4" }], paused)?.attention_id).toBe("e4");
  expect(sameProblem([other], paused)).toBeUndefined();
  // Resumed after a sign-in problem: what is left is the request that was lost.
  expect(sameProblem([other, again], { ...paused, attention_id: "e5", delivery_id: "d2" })).toBe(again);
  const log = attentionItem({ kind: "log_unavailable", agent_id: null, thread_ref: null, delivery_id: null });
  expect(sameProblem([{ ...log, attention_id: "e6" }], log)).toBeUndefined();
});

test("the links lead to the agent, and to its run when there is one", () => {
  expect(agentLink(attentionItem())).toBe("/agents/p?agent=alpha");
  expect(agentLink(attentionItem(), true)).toBe("/agents/p?agent=alpha&run=run-1");
  expect(agentLink(attentionItem({ run_id: null }), true)).toBe("/agents/p?agent=alpha");
});
