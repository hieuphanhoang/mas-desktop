import type { AgentConnection, Connection } from "../api/types";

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

/** The name with its kind, where the name alone could hide that a key is billed per use. */
export const connectionName = (c: Pick<AgentConnection, "name" | "kind">) => (c.kind === "api_key" ? `${c.name} (API key)` : c.name);
