import type { AdapterCapability, Capabilities } from "../api/types";
import { Empty, Pill, fmtTime } from "./ui";

type Tone = "ok" | "warn" | "bad" | "off" | "info";
type Level = AdapterCapability["guard_coverage"]["tool_paths"];
type OwnTest = NonNullable<AdapterCapability["closed_run"]>;

const levelTone = (l: Level): Tone => (l === "verified" ? "ok" : l === "partial" ? "warn" : l === "unsupported" ? "bad" : "off");
const availTone = (a: AdapterCapability["availability"]): Tone => (a === "available" ? "ok" : a === "manual" ? "info" : a === "planned" ? "off" : "bad");
const TEST: Record<OwnTest["state"], [string, Tone]> = {
  passed: ["passed", "ok"], failed: ["failed", "bad"], checking: ["running", "warn"], not_checked: ["not run yet", "off"],
};
const yes = (b: boolean) => (b ? "yes" : "no");

/** What each agent type can do on this PC, and how far the guards actually reach. Shown as reported:
 *  "unknown" stays unknown; the page never upgrades a level the service did not verify. */
export function AgentTypes({ caps }: { caps: Capabilities }) {
  const limits = caps.adapters.flatMap((a) => a.guard_coverage.limitations.map((text) => ({ harness: a.harness, text })));
  return (
    <details className="panel">
      <summary>What each agent type can do on this computer</summary>
      <p className="muted small">
        Observed {fmtTime(caps.observed_at)}. At most {caps.global_max_parallel} agents run at once. Guards are workflow checks (tool paths,
        shell commands) plus the sandbox of the CLI where verified. They are not isolation: an agent running as your user can still reach what your user can.
      </p>
      <p className="muted small">
        MAS tests every new version of a CLI once, without a model: does it keep out servers, hooks and logins that a project folder brings along?
      </p>
      {caps.adapters.length === 0 ? <Empty>No agent type reported.</Empty> : (
        <div className="table-scroll"><table className="table">
          <thead>
            <tr><th>Type</th><th>Status</th><th>Test by MAS</th><th>Modes</th><th>Resume</th><th>Live message</th><th>Attach</th><th>Stop</th><th>Tool paths</th><th>Shell</th><th>Sandbox</th></tr>
          </thead>
          <tbody>
            {caps.adapters.map((a) => (
              <tr key={a.harness}>
                <td><strong>{a.harness}</strong> <code className="muted">{a.version ?? "-"}</code>{a.reason && <div className="muted small">{a.reason}</div>}</td>
                <td><Pill tone={availTone(a.availability)}>{a.availability}</Pill></td>
                <td>{a.closed_run ? <><Pill tone={TEST[a.closed_run.state][1]}>{TEST[a.closed_run.state][0]}</Pill><div className="muted small">{a.closed_run.detail}</div></> : "-"}</td>
                <td>{a.modes.join(", ") || "-"}</td>
                <td>{yes(a.resume)}</td><td>{yes(a.live_delivery)}</td><td>{yes(a.attach)}</td><td>{yes(a.stop)}</td>
                <td><Pill tone={levelTone(a.guard_coverage.tool_paths)}>{a.guard_coverage.tool_paths}</Pill></td>
                <td><Pill tone={levelTone(a.guard_coverage.shell_commands)}>{a.guard_coverage.shell_commands}</Pill></td>
                <td><Pill tone={levelTone(a.guard_coverage.sandbox)}>{a.guard_coverage.sandbox}</Pill></td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
      {limits.length > 0 && (
        <>
          <h3 className="h2">Known limitations</h3>
          <ul className="small">{limits.map((l, i) => <li key={i}><strong>{l.harness}:</strong> {l.text}</li>)}</ul>
        </>
      )}
      <h3 className="h2">Permission profiles</h3>
      {caps.permission_profiles.length === 0 ? <Empty>None offered.</Empty> : (
        <div className="table-scroll"><table className="table">
          <thead><tr><th>Type</th><th>Profile</th><th>What it allows</th></tr></thead>
          <tbody>
            {caps.permission_profiles.map((p) => (
              <tr key={`${p.harness}/${p.id}`}><td>{p.harness}</td><td>{p.label} <code className="muted">{p.id}</code></td><td>{p.description}</td></tr>
            ))}
          </tbody>
        </table></div>
      )}
    </details>
  );
}
