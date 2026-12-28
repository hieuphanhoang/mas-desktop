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
  service_restarted: "MAS was restarted during this run.",
  owner_confirmed_stopped: "You confirmed that it had stopped.",
  supervisor_error: "MAS itself had an error during this run.",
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
