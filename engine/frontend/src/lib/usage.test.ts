import type { ConnectionRef } from "../api/types";
import { usageItem as item } from "../test/mockApi";
import { amount, grouped, limitName, percentLeft, totalOf } from "./usage";

const key: ConnectionRef = { connection_id: "router", name: "Router", kind: "api_key" };
const credits = (amount: number) => [{ amount, unit: "credits" }];

test("the same numbers can be seen by project, connection and model", () => {
  const items = [
    item({ runs: 2, chat_turns: 0, complete: 2, input_tokens: 5000, output_tokens: 100 }),
    item({ project_id: "q", project_name: "Q", connection: key, model: "acme/large", input_tokens: 9000, output_tokens: 1 }),
    item({ project_id: "q", project_name: "Q" }),
  ];
  expect(grouped(items, "project").map((r) => [r.name, r.runs, r.chatTurns, r.input, r.output])).toEqual([["Q", 0, 2, 10000, 71], ["P", 2, 0, 5000, 100]]);
  expect(grouped(items, "connection").map((r) => [r.name, r.runs, r.chatTurns, r.input])).toEqual([["Router (API key)", 0, 1, 9000], ["Claude subscription", 2, 1, 6000]]);
  expect(grouped(items, "model").map((r) => [r.name, r.input])).toEqual([["acme/large", 9000], ["opus", 6000]]);
  expect(totalOf(items)).toMatchObject({ runs: 2, chatTurns: 2, input: 15000, output: 171, without: 0 });
});

test("projects with the same name stay apart, and rows without a number come last", () => {
  const rows = grouped([
    item({ project_id: "a", project_name: "Same", runs: 9, chat_turns: 0, complete: 0, input_tokens: null, output_tokens: null }),
    item({ project_id: "b", project_name: "Same", input_tokens: 0, output_tokens: 0 }),
  ], "project");
  expect(rows.map((r) => [r.key, r.input])).toEqual([["b", 0], ["a", null]]);
});

test("a sum says how many runs and answers are missing in it, and nothing reported is not zero", () => {
  const silent = item({ runs: 1, chat_turns: 0, complete: 0, input_tokens: null, cached_input_tokens: null, cached_reported: 0, output_tokens: null });
  expect(totalOf([silent])).toMatchObject({ input: null, cached: null, output: null, without: 1 });
  expect(totalOf([silent, item()])).toMatchObject({ input: 1000, cached: 600, output: 70, without: 1, cachedWithout: 1 });
});

test("runs from before the update have no connection and no model", () => {
  const old = item({ connection: null, model: null });
  expect(grouped([old], "connection")[0].name).toBe("Not recorded");
  expect(grouped([old], "model")[0].name).toBe("Not recorded");
});

test("charges are added for each unit, and only a use that is billed can miss one", () => {
  const paid = item({ connection: key, charges: credits(0.1), charged: 1 });
  const total = totalOf([paid, { ...paid, charges: credits(0.2) }, item()]);
  expect(total.charges.map(amount)).toEqual(["0.3 credits"]);
  expect(total.uncharged).toBe(0);
  expect(totalOf([paid, item({ connection: key })]).uncharged).toBe(1);
  expect(totalOf([paid, { ...paid, charges: [{ amount: 2, unit: "USD" }] }]).charges.map(amount)).toEqual(["0.1 credits", "2 USD"]);
  expect(paid.charges).toEqual(credits(0.1));
});

test("what is left of a limit is never shown as more than it is", () => {
  expect([0, 52.4, 99.9, 100, 130].map(percentLeft)).toEqual([100, 47, 0, 0, 0]);
  expect(["five_hour", "seven_day", "seven_day_opus"].map(limitName)).toEqual(["5-hour limit", "Weekly limit", "seven day opus"]);
});
