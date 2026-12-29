import { emptyConfig, newAgent } from "./projectConfig";
import { connectionOf, connectionsToSave, draftFromPreset, isPlain, sameFolder } from "./quickTask";
import { isAssigned, place, whyNot } from "./templates";

const ref = (path: string, folder_id = "root") => ({ folder_id, path });
function team() {
  const c = emptyConfig("p", "P", "D:/work/app", "UTC");
  c.folders.push({ id: "service", path: "D:/work/app/backend" }, { id: "wishes", path: "D:/work/app-wishes" });
  c.agents = [{ ...newAgent(c), id: "server", harness: "claude", owns: [ref(".", "service"), ref("src")] }];
  return c;
}

test("where a path is below the project folder", () => {
  const c = team();
  expect([ref("."), ref("src/a"), ref(".", "service"), ref("api", "service"), ref("x", "wishes"), ref("x", "none")].map((r) => place(c, r)))
    .toEqual([".", "src/a", "backend", "backend/api", null, null]);
  const row = { agent_id: "server", use: "edits", path: "backend", problem: "missing" } as const;
  expect(isAssigned(c, row)).toBe(true);
  expect(isAssigned(c, { ...row, path: "tests" })).toBe(false);
  expect(isAssigned(c, { ...row, use: "reads" })).toBe(false);
});

test("an agent may own a whole folder of a saved team", () => {
  // .git and .agents of that folder would overlap it, so only those of the project folder are added.
  expect(draftFromPreset({ config: team() }, { id: "p", name: "P", timezone: "UTC" }).guard_policy.protected_paths).toEqual([ref(".git"), ref(".agents")]);
});

test("every problem says what becomes of the assignment", () => {
  const say = (use: Parameters<typeof whyNot>[0]["use"], problem: Parameters<typeof whyNot>[0]["problem"]) => whyNot({ agent_id: "a", use, path: "x", problem }, "Builder");
  expect(say("edits", "missing")).toBe("Not in this folder. Builder gets no access to it.");
  expect(say("reads", "outside")).toBe("This was not in the project folder of the saved team.");
  expect(say("edits", "link")).toBe("This is a link here. Builder gets no access to it.");
  expect(say("edits", "protected")).toBe("Covers protected files. Choose the parts that Builder may edit.");
  expect(say("works_in", "missing")).toBe("Not in this folder. Builder works in the project folder instead.");
  expect(say("log", "missing")).toBe("Not in this folder. Builder uses a log that is here.");
  expect(say("instructions", "missing")).toBe("Not in this folder. MAS writes new instructions from the role.");
});

test("folders, plain projects and connections", () => {
  expect(sameFolder("D:/Work/App/", "d:/work/app")).toBe(true);
  expect(sameFolder("/home/App", "/home/app")).toBe(false);
  expect(isPlain({ ...emptyConfig("p", "P", "D:/p", "UTC"), logs: [] })).toBe(true);
  expect(isPlain(emptyConfig("p", "P", "D:/p", "UTC"))).toBe(false);
  const [a] = team().agents;
  expect(connectionOf(a, {}, null, undefined)).toEqual({ id: "claude", problem: null });
  expect(connectionOf(a, { server: "work" }, null, undefined)).toEqual({ id: "work", problem: null });
  expect(connectionOf(a, { server: "work" }, null, [])).toEqual({ id: "claude", problem: null }); // it does not fit this type any more
  const relay = { ...a, id: "hand", harness: "relay", launch_mode: "manual" } as const;
  expect(connectionsToSave({ ...team(), agents: [a, relay] }, (x) => x.harness, false)).toEqual({});
  expect(connectionsToSave({ ...team(), agents: [a, relay] }, (x) => x.harness, true)).toEqual({ server: "claude" });
});
