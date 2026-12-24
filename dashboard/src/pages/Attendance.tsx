import { FormEvent, useEffect, useMemo, useState } from "react";
import { api, type AttendanceRow, type Status } from "../api/client";
import { Badge, Empty, ErrorNote, GroupSelect, Modal, PageHeader } from "../components/ui";
import { useAction, useAsync } from "../hooks/useAsync";
import { can, useAuth } from "../stores/auth";
import { useLive } from "../stores/live";
import { addDays, fmtTime, today } from "../utils";

const FILTERS = ["all", "present", "late", "absent", "excused", "pending"] as const;
type Filter = (typeof FILTERS)[number];

export function Attendance() {
  const user = useAuth((s) => s.user);
  const [day, setDay] = useState(today());
  const [groupId, setGroupId] = useState<number | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<AttendanceRow | null>(null);
  const tick = useLive((s) => s.tick);
  const rows = useAsync(() => api.day(day, groupId), [day, groupId]);
  const groups = useAsync(() => api.groups(), []);

  useEffect(() => {
    if (tick && day === today()) rows.reload();
  }, [tick]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = useMemo(() => {
    const q = search.toLowerCase();
    return (rows.data ?? []).filter(
      (r) => (filter === "all" || r.status === filter) &&
        (!q || r.name.toLowerCase().includes(q) || r.employee_code.toLowerCase().includes(q)),
    );
  }, [rows.data, filter, search]);

  const counts = useMemo(() => {
    const c: Record<string, number> = { all: 0 };
    for (const r of rows.data ?? []) {
      c.all++;
      c[r.status] = (c[r.status] ?? 0) + 1;
    }
    return c;
  }, [rows.data]);

  const dayStatus = rows.data?.[0]?.status;
  const closed = rows.data?.length && rows.data.every((r) => r.status === "holiday" || r.status === "off");

  return (
    <>
      <PageHeader title="Attendance">
        <GroupSelect groups={groups.data} value={groupId} onChange={setGroupId} />
        <button onClick={() => setDay(addDays(day, -1))} aria-label="Previous day">‹</button>
        <input type="date" value={day} max={today()} onChange={(e) => e.target.value && setDay(e.target.value)} />
        <button onClick={() => setDay(addDays(day, 1))} disabled={day >= today()} aria-label="Next day">›</button>
      </PageHeader>

      {closed ? (
        <div className="banner">{dayStatus === "holiday" ? "This day is a holiday." : "No school on this day."}</div>
      ) : (
        <div className="toolbar">
          <div className="tabs">
            {FILTERS.map((s) => (
              <button key={s} className={filter === s ? "active" : ""} onClick={() => setFilter(s)}>
                {s === "pending" ? "Not in yet" : s[0].toUpperCase() + s.slice(1)} <span className="count">{counts[s] ?? 0}</span>
              </button>
            ))}
          </div>
          <input placeholder="Search name or ID" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
      )}

      <ErrorNote error={rows.error} />
      <section className="card flush">
        {shown.length === 0 ? (
          <Empty>{rows.loading ? "Loading…" : counts.all === 0 ? "No one is enrolled yet. Add people first." : "No one matches."}</Empty>
        ) : (
          <table>
            <thead>
              <tr><th>Name</th><th>ID</th><th>Class</th><th>Status</th><th>In</th><th>Out</th><th>Hours</th><th>Camera</th>{can.mark(user) && <th />}</tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.person_id}>
                  <td><strong>{r.name}</strong></td>
                  <td>{r.employee_code}</td>
                  <td>{r.group ?? "—"}</td>
                  <td>
                    <Badge status={r.status} />
                    {r.source === "manual" && <span className="tag" title={r.note ?? ""}>manual</span>}
                  </td>
                  <td>{fmtTime(r.check_in)}</td>
                  <td>{r.missing_check_out ? <span className="muted" title="Checked in but never seen leaving">missing</span> : fmtTime(r.check_out)}</td>
                  <td>{r.hours ?? "—"}</td>
                  <td>{r.camera ?? "—"}{r.confidence ? <span className="muted small"> {(r.confidence * 100).toFixed(0)}%</span> : null}</td>
                  {can.mark(user) && (
                    <td className="right">
                      {r.status !== "holiday" && r.status !== "off" && <button className="link" onClick={() => setEditing(r)}>Mark</button>}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {editing && <ManualMark row={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); rows.reload(); }} />}
    </>
  );
}

function ManualMark({ row, onClose, onSaved }: { row: AttendanceRow; onClose: () => void; onSaved: () => void }) {
  const [status, setStatus] = useState<Status>(["present", "late", "absent", "excused"].includes(row.status) ? row.status : "present");
  const [inTime, setIn] = useState(row.check_in?.slice(11, 16) ?? "");
  const [outTime, setOut] = useState(row.check_out?.slice(11, 16) ?? "");
  const [reason, setReason] = useState("");
  const act = useAction();
  const at = (t: string) => (t ? `${row.day}T${t}:00` : null);

  async function save(e: FormEvent) {
    e.preventDefault();
    const ok = await act.attempt(() => api.setManual({
      person_id: row.person_id, day: row.day, status, reason,
      check_in: status === "absent" || status === "excused" ? null : at(inTime),
      check_out: status === "absent" || status === "excused" ? null : at(outTime),
    }));
    if (ok) onSaved();
  }

  return (
    <Modal title={`${row.name} on ${row.day}`} onClose={onClose}>
      <form className="form" onSubmit={save}>
        <label>Status
          <select value={status} onChange={(e) => setStatus(e.target.value as Status)}>
            <option value="present">Present</option><option value="late">Late</option>
            <option value="absent">Absent</option><option value="excused">Excused (leave, sick…)</option>
          </select>
        </label>
        {(status === "present" || status === "late") && (
          <div className="row">
            <label>In<input type="time" required value={inTime} onChange={(e) => setIn(e.target.value)} /></label>
            <label>Out<input type="time" value={outTime} onChange={(e) => setOut(e.target.value)} /></label>
          </div>
        )}
        <label>Reason (kept in the audit log)<input required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Camera missed her; teacher saw her in class" /></label>
        <p className="muted small">A manual mark is kept even if a camera sees the person later.</p>
        <ErrorNote error={act.error} />
        <div className="row space">
          {row.source ? (
            <button type="button" className="danger" disabled={reason.length < 3 || act.busy}
              onClick={async () => { if (await act.attempt(() => api.clearRecord({ person_id: row.person_id, day: row.day, reason }))) onSaved(); }}>
              Clear record
            </button>
          ) : <span />}
          <button className="primary" disabled={act.busy}>Save</button>
        </div>
      </form>
    </Modal>
  );
}
