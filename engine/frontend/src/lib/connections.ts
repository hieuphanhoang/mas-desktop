import type { AgentConfig, AgentConnection, Connection } from "../api/types";

export type Provider = NonNullable<Connection["provider"]>;

export const PROVIDERS: Record<Provider, string> = {
  anthropic: "Anthropic", openai: "OpenAI", google: "Google Gemini", openai_compatible: "OpenAI-compatible",
};

/** How the model of an opencode agent starts when it uses a key of this provider. */
export const OPENCODE_MODEL: Record<Provider, string> = {
  anthropic: "anthropic/", openai: "openai/", google: "google/", openai_compatible: "compatible/",
};

/** What kind of account pays. The logins in opencode can be subscriptions and keys alike. */
export const paidBy = (c: Pick<AgentConnection, "connection_id" | "kind">) =>
  c.kind === "api_key" ? "API key" : c.connection_id === "opencode" ? "CLI login" : "Subscription";

/** What pays with a connection, in words. */
export const billing = ({ connection_id, kind, key_hint }: Pick<Connection, "connection_id" | "kind" | "key_hint">) =>
  connection_id === "opencode" ? "A login stored in opencode: a subscription, or a key that is billed per use"
    : kind === "sign_in" ? "Subscription" : key_hint === null ? "Own address, without a key" : "API key, billed by the provider";

/** What the Owner should know before runs that nobody watches. */
export const runCost = (c: Pick<Connection, "connection_id" | "kind">) =>
  c.kind === "api_key" ? "It is no subscription: its provider can bill every run."
    : c.connection_id === "opencode" ? "They can be a subscription, or a key whose provider bills every run." : "Every run uses its quota.";

/** Agents that MAS starts itself. Only these use a connection. */
export const usesConnection = (a: Pick<AgentConfig, "harness" | "launch_mode">) =>
  a.launch_mode === "managed" && ["claude", "codex", "agy", "opencode"].includes(a.harness);

/** Why an agent cannot run with a connection of its type; the engine has the last word. */
export const misfit = (c: Connection, a: Pick<AgentConfig, "harness" | "model">) =>
  a.harness === "opencode" && c.provider && !a.model.startsWith(OPENCODE_MODEL[c.provider])
    ? `With ${c.name} the model must start with ${OPENCODE_MODEL[c.provider]}` : null;

/** The name with its kind, where the name alone could hide that a key is billed per use. */
export const connectionName = (c: Pick<AgentConnection, "name" | "kind">) => (c.kind === "api_key" ? `${c.name} (API key)` : c.name);
