import type { AgentView } from "../api/types";
import { agentView } from "../test/mockApi";
import { wakeBlock } from "./wake";

test("an agent whose connection cannot be used is not offered for waking", () => {
  const a = agentView("a", "A") as unknown as AgentView;
  expect(wakeBlock(a, undefined)).toBeNull();
  expect(wakeBlock({ ...a, connection: null }, undefined)).toBeNull();
  expect(wakeBlock({ ...a, connection: { ...a.connection!, problem: "Deleted." } }, undefined)).toMatch(/choose another one on the Agents page/);
});
