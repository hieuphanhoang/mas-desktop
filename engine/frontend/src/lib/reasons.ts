// Why work waits or failed. The engine stores a sentence, "code: Sentence." or a bare code.
const SENTENCES: Record<string, string> = {
  missing_reply: "The run ended without an answer in the thread.",
  provider_error: "The provider reported an error. The output of the run says more.",
  process_failed: "The CLI ended with an error. The output of the run says more.",
  session_or_result_missing: "The CLI ended without a result.",
  invalid_structured_output: "The CLI wrote something that MAS cannot read.",
  protocol_line_limit: "The CLI wrote a longer line than MAS accepts.",
  stderr_line_limit: "The CLI wrote a longer line than MAS accepts.",
  output_limit: "The run wrote more than MAS accepts, so MAS stopped it.",
  session_mismatch: "The CLI continued another session than the one of this agent.",
  invalid_session_id: "The session of this agent has an ID that MAS cannot use.",
  run_timeout: "The run took longer than the project allows, so MAS stopped it.",
  cancelled: "The run was stopped.",
  cancelled_before_dispatch: "Cancelled before it started.",
  cancellation_requested: "The run is being stopped.",
  spawn_or_io_failed: "MAS could not start the CLI or lost contact with it.",
  launch_validation_failed: "MAS could not prepare the run. Check the agent's folders in its project.",
  process_tree_unavailable: "MAS could not take control of the started process.",
  unsupported_configuration: "The agent's model, effort or permission profile does not fit its CLI.",
  unsupported_capability: "MAS cannot start this type of agent here. The Connections page says why.",
  command_too_long: "The start command is longer than Windows allows. The agent owns too many paths.",
  prompt_unavailable: "The agent's role text is missing. Apply the project setup again.",
  revision_conflict: "The project's setup changed while this request waited.",
  config_not_applied: "The project's setup was changed, but not applied yet.",
  not_found: "The agent or the thread is gone.",
  invalid_brief: "The brief of this helper is missing or too large.",
  cli_check_failed: "This version of the CLI failed the test that MAS makes before it uses one.",
  service_restarted: "MAS was restarted during this run.",
  owner_confirmed_stopped: "You confirmed that it had stopped.",
  supervisor_error: "MAS itself had an error during this run.",
  uncertain: "MAS is not sure how earlier work ended. Open the agent on the Agents page and look at its threads.",
  queue_limit: "The queue of the agent is full.",
  log_unavailable: "The log of the project cannot be read. Is its folder still there?",
  not_queued: "The request is in a new thread, but its agent did not get it. Look at the thread before you send it again.",
  no_lead: "This project has no lead that can get requests.",
  manual_lead: "MAS does not start the lead by itself, so a schedule cannot use it. Choose another lead.",
  schedule_changed: "Its schedule waits for your approval, because the setup changed.",
  schedule_stopped: "Its schedule was paused, changed or deleted before it started.",
};

/** What the Owner reads: always words, never only a code. */
export function reasonText(reason: string | null | undefined): string | null {
  if (!reason) return null;
  const sentence = /^[a-z][a-z0-9_]*: ([^]+)$/.exec(reason);
  if (sentence) return sentence[1];
  if (Object.hasOwn(SENTENCES, reason)) return SENTENCES[reason];
  if (!/^[a-z][a-z0-9]*(_[a-z0-9]+)*$/.test(reason)) return reason;
  const words = reason.replace(/_/g, " ");
  return `${words[0].toUpperCase()}${words.slice(1)}.`;
}
