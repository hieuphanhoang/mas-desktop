// What a saved team says about folders, and how that fits the folder it is used for.
import type { ProjectConfig, TemplateDraft } from "../api/types";

export type Assignment = TemplateDraft["folders"][number];
type Ref = ProjectConfig["guard_policy"]["protected_paths"][number];

export const USE: Record<Assignment["use"], string> = {
  edits: "may edit", reads: "reads", works_in: "works in", log: "writes its log in", instructions: "takes its instructions from",
};

/** Where a path of the configuration is below the project folder; null for one somewhere else. */
export function place(c: ProjectConfig, r: Ref): string | null {
  const root = c.project.root.replace(/\/$/, ""), folder = c.folders.find((f) => f.id === r.folder_id)?.path.replace(/\/$/, "");
  if (folder === undefined || (folder !== root && !folder.startsWith(`${root}/`))) return null;
  return [folder.slice(root.length + 1), r.path === "." ? "" : r.path].filter(Boolean).join("/") || ".";
}

/** The Owner gave this path to the agent after all. */
export const isAssigned = (c: ProjectConfig, r: Assignment) =>
  r.use === "edits" && !!c.agents.find((a) => a.id === r.agent_id)?.owns.some((o) => place(c, o) === r.path);

/** What becomes of an assignment that has no place in this folder. */
export function whyNot({ use, problem }: Assignment, name: string): string {
  if (problem === "protected") return `Covers protected files. Choose the parts that ${name} may edit.`;
  const where = problem === "outside" ? "This was not in the project folder of the saved team." : problem === "link" ? "This is a link here." : "Not in this folder.";
  if (use === "edits") return `${where} ${name} gets no access to it.`;
  if (use === "works_in") return `${where} ${name} works in the project folder instead.`;
  if (use === "log") return `${where} ${name} uses a log that is here.`;
  if (use === "instructions") return `${where} MAS writes new instructions from the role.`;
  return where;
}
