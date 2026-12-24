import { useState } from "react";
import { api } from "../api/client";
import { Empty, ErrorNote, GroupSelect, PageHeader, StatCard } from "../components/ui";
import { useAction, useAsync } from "../hooks/useAsync";
import { addDays, download, today } from "../utils";

const pct = (r: number | null) => (r === null ? "—" : `${Math.round(r * 100)}%`);

export function Reports() {
  const [start, setStart] = useState(addDays(today(), -29));
  const [end, setEnd] = useState(today());
  const [groupId, setGroupId] = useState<number | null>(null);
  const [below, setBelow] = useState(0.75);
  const [month, setMonth] = useState(today().slice(0, 7));
  const groups = useAsync(() => api.groups(), []);
  const valid = start <= end;
  const summary = useAsync(() => (valid ? api.reportSummary(start, end, groupId) : Promise.resolve(null)), [start, end, groupId]);
  const absentees = useAsync(() => (valid ? api.absentees(start, end, below, groupId) : Promise.resolve([])), [start, end, groupId, below]);
  const act = useAction();
  const s = summary.data;
  const maxDay = Math.max(1, ...(s?.by_day.map((d) => d.expected) ?? [1]));

  return (
    <>
      <PageHeader title="Reports">
        <GroupSelect groups={groups.data} value={groupId} onChange={setGroupId} />
        <input type="date" value={start} max={end} onChange={(e) => e.target.value && setStart(e.target.value)} aria-label="From" />
        <span className="muted">to</span>
        <input type="date" value={end} max={today()} onChange={(e) => e.target.value && setEnd(e.target.value)} aria-label="To" />
      </PageHeader>
      {!valid && <div className="error">The start date must be before the end date.</div>}
      <ErrorNote error={summary.error ?? act.error} />

      <section className="stats">
        <StatCard label="Attendance rate" value={pct(s?.overall.rate ?? null)} tone="good"
          sub={s ? `${s.overall.present} of ${s.overall.expected} expected days` : undefined} />
        <StatCard label="Late arrivals" value={s?.overall.late ?? "–"} tone="warn" />
        <StatCard label="Absences" value={s?.overall.absent ?? "–"} tone="bad" />
        <StatCard label="Excused" value={s?.overall.excused ?? "–"} />
      </section>

      <div className="grid-2">
        <section className="card">
          <h2>Day by day</h2>
          {!s?.by_day.some((d) => d.expected) ? <Empty>No school days with attendance in this range.</Empty> : (
            <div className="bars">
              {s.by_day.filter((d) => d.expected).map((d) => (
                <div key={d.day} className="bar-row wide">
                  <span className="bar-label">{d.day.slice(5)}</span>
                  <div className="bar" title={`${d.present}/${d.expected} present, ${d.late} late`}>
                    <div style={{ width: `${(d.present / maxDay) * 100}%` }} />
                  </div>
                  <span className="bar-value">{pct(d.rate)}</span>
                </div>
              ))}
            </div>
          )}
        </section>
        <div className="stack">
          <section className="card">
            <h2>By class</h2>
            {!s?.by_group.length ? <Empty>No data.</Empty> : (
              <table className="compact">
                <thead><tr><th>Class</th><th>Rate</th><th>Late</th><th>Absent</th></tr></thead>
                <tbody>{s.by_group.map((g) => <tr key={g.group}><td>{g.group}</td><td>{pct(g.rate)}</td><td>{g.late}</td><td>{g.absent}</td></tr>)}</tbody>
              </table>
            )}
          </section>
          <section className="card">
            <h2>Downloads</h2>
            <div className="row">
              <button disabled={!valid || act.busy} onClick={() => act.run(async () => download(await api.exportReport(start, end, "xlsx", groupId), `attendance_${start}_${end}.xlsx`))}>Excel</button>
              <button disabled={!valid || act.busy} onClick={() => act.run(async () => download(await api.exportReport(start, end, "csv", groupId), `attendance_${start}_${end}.csv`))}>CSV</button>
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} aria-label="Register month" />
              <button disabled={act.busy || !month} onClick={() => act.run(async () => download(await api.registerPdf(month, groupId), `register_${month}.pdf`))}>Monthly register (PDF)</button>
            </div>
          </section>
        </div>
      </div>

      <section className="card flush">
        <div className="card-head">
          <h2>Below {Math.round(below * 100)}% attendance</h2>
          <select value={below} onChange={(e) => setBelow(Number(e.target.value))} aria-label="Threshold">
            {[0.5, 0.6, 0.75, 0.85, 0.9].map((b) => <option key={b} value={b}>{Math.round(b * 100)}%</option>)}
          </select>
        </div>
        {!absentees.data?.length ? <Empty>{absentees.loading ? "Loading…" : "No one below this level."}</Empty> : (
          <table>
            <thead><tr><th>Name</th><th>ID</th><th>Class</th><th>Rate</th><th>Present</th><th>Absent</th><th>Late</th></tr></thead>
            <tbody>
              {absentees.data.map((a) => (
                <tr key={a.person_id}>
                  <td><strong>{a.name}</strong></td><td>{a.employee_code}</td><td>{a.group ?? "—"}</td>
                  <td><span className="badge absent">{pct(a.rate)}</span></td>
                  <td>{a.present}/{a.expected}</td><td>{a.absent}</td><td>{a.late}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
