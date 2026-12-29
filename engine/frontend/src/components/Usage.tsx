import { useState } from "react";
import { useUsage } from "../api/queries";
import type { Connection, Quota, UsagePeriod, UsageReport } from "../api/types";
import { amount, count, grouped, limitName, percentLeft, totalOf, type GroupBy, type UsageRow } from "../lib/usage";
import { Empty, ErrorNote, Loading, fmtTime } from "./ui";

const PERIODS: Record<UsagePeriod, string> = { today: "Today", week: "Last 7 days" };
const GROUPS: Record<GroupBy, string> = { project: "Project", connection: "Connection", model: "Model" };

/** What agents and chats used, as the CLIs and providers report it. */
export function Usage({ connections }: { connections: Connection[] }) {
  const [period, setPeriod] = useState<UsagePeriod>("today");
  const [by, setBy] = useState<GroupBy>("project");
  const { data, error, isLoading } = useUsage(period);
  return (
    <>
      <p className="muted">What agents and chats used, as the CLIs and providers report it. MAS estimates nothing and does not calculate prices.</p>
      <div className="row usage__bar">
        <Choice label="Period" options={PERIODS} value={period} onChange={setPeriod} />
        <Choice label="Group by" options={GROUPS} value={by} onChange={setBy} />
      </div>
      <ErrorNote error={error} />
      {isLoading && <Loading />}
      {data && (data.items.length ? <Table report={data} by={by} /> : <Empty>{period === "today" ? "No agent ran and nobody asked in a chat today." : "No agent ran and nobody asked in a chat in the last 7 days."}</Empty>)}
      {data && <Limits quotas={data.quotas} connections={connections} />}
    </>
  );
}

function Choice<T extends string>({ label, options, value, onChange }: { label: string; options: Record<T, string>; value: T; onChange: (v: T) => void }) {
  return (
    <div className="row" role="group" aria-label={label}>
      <span className="muted small">{label}</span>
      {(Object.keys(options) as T[]).map((v) => (
        <button key={v} type="button" className={`btn btn--toggle ${v === value ? "btn--on" : ""}`} aria-pressed={v === value} onClick={() => onChange(v)}>{options[v]}</button>
      ))}
    </div>
  );
}

function Table({ report, by }: { report: UsageReport; by: GroupBy }) {
  const rows = grouped(report.items, by), total = totalOf(report.items);
  const all = total.runs + total.chatTurns;
  const old = report.items.some((i) => i.runs > 0 && i.model === null);
  return (
    <>
      <div className="table-scroll">
        <table className="table usage" aria-label={`Usage by ${GROUPS[by].toLowerCase()}`}>
          <thead>
            <tr><th>{GROUPS[by]}</th><th>Agent runs</th><th>Chat turns</th><th>Tokens read</th><th>From cache</th><th>Tokens written</th><th>API charge</th></tr>
          </thead>
          <tbody>{rows.map((r) => <Row key={r.key} r={r} />)}</tbody>
          {rows.length > 1 && <tfoot><Row r={total} /></tfoot>}
        </table>
      </div>
      {total.running > 0 && <p className="small">{total.running === 1 ? "1 of them still works. Its numbers follow" : `${total.running} of them still work. Their numbers follow`} at the end.</p>}
      {total.without > total.running && (
        <p className="small">
          {total.without - total.running} of {all} runs and chat turns {total.without - total.running === 1 ? "has" : "have"} no complete count: no number was reported, or the work did not end normally.
          {" "}<b>Partial</b> numbers can be too low.
        </p>
      )}
      <p className="muted small">
        Tokens read include the part from the cache of the provider. Since {fmtTime(report.since)}.
        {old && " Runs from before MAS 0.2.0 have no model and no token count."}
      </p>
    </>
  );
}

function Row({ r }: { r: UsageRow }) {
  return (
    <tr>
      <th scope="row">{r.name}</th>
      <td>{count(r.runs)}</td>
      <td>{count(r.chatTurns)}</td>
      <Sum value={r.input} partial={r.without > 0} />
      <Sum value={r.cached} partial={r.cachedWithout > 0} />
      <Sum value={r.output} partial={r.without > 0} />
      <td>{r.charges.length ? <>{r.charges.map(amount).join(", ")}{r.uncharged > 0 && <Partial />}</> : <Unavailable />}</td>
    </tr>
  );
}

const Sum = ({ value, partial }: { value: number | null; partial: boolean }) => <td>{value === null ? <Unavailable /> : <>{count(value)}{partial && <Partial />}</>}</td>;
const Partial = () => <small className="usage__partial">partial</small>;
const Unavailable = () => <span className="muted">Unavailable</span>;

/** What is left of the limits of a subscription. Only what a CLI said by itself during a run or an answer. */
function Limits({ quotas, connections }: { quotas: Quota[]; connections: Connection[] }) {
  const silent = connections.filter((c) => c.kind === "sign_in" && !quotas.some((q) => q.connection.connection_id === c.connection_id));
  return (
    <>
      <h2 className="h2">Remaining quota</h2>
      {quotas.map((q) => (
        <section key={q.connection.connection_id} className="quota" aria-label={q.connection.name}>
          <p><b>{q.connection.name}</b> <span className="muted small">as reported {fmtTime(q.seen_at)}</span></p>
          {q.windows.map((w) => {
            const left = percentLeft(w.used_percent);
            return (
              <div key={w.name} className="quota__limit">
                <span>{limitName(w.name)}</span>
                <span className="meter" role="meter" aria-label={`${limitName(w.name)}, left`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={left}><i style={{ width: `${left}%` }} /></span>
                <span>{left} % left{w.resets_at && <span className="muted">, starts again {fmtTime(w.resets_at)}</span>}</span>
              </div>
            );
          })}
        </section>
      ))}
      {silent.length > 0 && <p className="small"><span className="muted">Unavailable:</span> {silent.map((c) => c.name).join(", ")}. <span className="muted">MAS shows a quota when a CLI names it during a run or an answer.</span></p>}
    </>
  );
}
