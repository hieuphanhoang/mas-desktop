import type { Charge, ConnectionRef, UsageItem } from "../api/types";
import { connectionName } from "./connections";

export type GroupBy = "project" | "connection" | "model";

/** Runs and answers added up. A number of tokens is null when nobody reported it. */
export interface UsageRow {
  key: string;
  name: string;
  runs: number;
  chatTurns: number;
  running: number;
  input: number | null;
  output: number | null;
  /** How many of the runs and answers are missing in the tokens, or not completely in them. */
  without: number;
  /** The part of input that came from the cache of the provider, and how many did not name it. */
  cached: number | null;
  cachedWithout: number;
  charges: Charge[];
  /** How many may have cost something and came without a charge. */
  uncharged: number;
}

export const count = (n: number) => n.toLocaleString("en-US");
/** Sums of decimals carry rounding errors in their last digits. */
export const amount = (c: Charge) => `${c.amount.toLocaleString("en-US", { maximumFractionDigits: 6 })} ${c.unit}`;

/** A subscription bills no single use, so nothing is missing when it names no charge. */
const billedPerUse = (c: ConnectionRef | null) => !c || c.kind === "api_key" || c.connection_id === "opencode";
const plus = (a: number | null, b: number | null) => (a === null ? b : b === null ? a : a + b);

const NAMES: Record<GroupBy, (i: UsageItem) => [key: string, name: string]> = {
  project: (i) => [i.project_id, i.project_name],
  connection: (i) => (i.connection ? [i.connection.connection_id, connectionName(i.connection)] : ["", "Not recorded"]),
  model: (i) => (i.model ? [i.model, i.model] : ["", "Not recorded"]),
};

function add(row: UsageRow, i: UsageItem) {
  const all = i.runs + i.chat_turns;
  row.runs += i.runs;
  row.chatTurns += i.chat_turns;
  row.running += i.running;
  row.input = plus(row.input, i.input_tokens);
  row.output = plus(row.output, i.output_tokens);
  row.without += all - i.complete;
  row.cached = plus(row.cached, i.cached_input_tokens);
  row.cachedWithout += all - i.cached_reported;
  for (const c of i.charges) {
    const same = row.charges.find((other) => other.unit === c.unit);
    if (same) same.amount += c.amount;
    else row.charges.push({ ...c });
  }
  if (billedPerUse(i.connection)) row.uncharged += all - i.charged;
}

const empty = (key: string, name: string): UsageRow =>
  ({ key, name, runs: 0, chatTurns: 0, running: 0, input: null, output: null, without: 0, cached: null, cachedWithout: 0, charges: [], uncharged: 0 });

export function totalOf(items: UsageItem[]): UsageRow {
  const row = empty("total", "Total");
  items.forEach((i) => add(row, i));
  return row;
}

/** One row for each project, connection or model: the biggest use first, and rows without a number last. */
export function grouped(items: UsageItem[], by: GroupBy): UsageRow[] {
  const rows = new Map<string, UsageRow>();
  for (const i of items) {
    const [key, name] = NAMES[by](i);
    if (!rows.has(key)) rows.set(key, empty(key, name));
    add(rows.get(key)!, i);
  }
  const size = (r: UsageRow) => plus(r.input, r.output) ?? -1;
  return [...rows.values()].sort((a, b) => size(b) - size(a) || b.runs + b.chatTurns - a.runs - a.chatTurns || a.name.localeCompare(b.name));
}

const LIMITS: Record<string, string> = { five_hour: "5-hour limit", seven_day: "Weekly limit" };
/** The name a CLI gives a limit, in words. */
export const limitName = (name: string) => LIMITS[name] ?? name.replaceAll("_", " ");
/** Whole percent, rounded down: what is left is never shown as more than it is. */
export const percentLeft = (used: number) => Math.max(0, Math.floor(100 - used));
