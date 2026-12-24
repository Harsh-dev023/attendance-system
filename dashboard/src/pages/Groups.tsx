import { FormEvent, useState } from "react";
import { api, type Group } from "../api/client";
import { Empty, ErrorNote, Modal, PageHeader } from "../components/ui";
import { useAction, useAsync } from "../hooks/useAsync";
import { today } from "../utils";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
type GroupInput = Omit<Group, "id" | "member_count">;

export function Groups() {
  const groups = useAsync(() => api.groups(), []);
  const holidays = useAsync(() => api.holidays(), []);
  const [editing, setEditing] = useState<Group | "new" | null>(null);
  const [hDay, setHDay] = useState(today());
  const [hName, setHName] = useState("");
  const act = useAction();

  return (
    <>
      <PageHeader title="Classes & holidays">
        <button className="primary" onClick={() => setEditing("new")}>Add class</button>
      </PageHeader>
      <ErrorNote error={groups.error ?? act.error} />
      <section className="card flush">
        {!groups.data?.length ? (
          <Empty>{groups.loading ? "Loading…" : "No classes yet. Each class has its own timetable for on-time and late."}</Empty>
        ) : (
          <table>
            <thead><tr><th>Name</th><th>On time until</th><th>Late until</th><th>School days</th><th>People</th><th /></tr></thead>
            <tbody>
              {groups.data.map((g) => (
                <tr key={g.id}>
                  <td><strong>{g.name}</strong> <span className="muted small">{g.kind}</span></td>
                  <td>{g.on_time_until}</td>
                  <td>{g.late_until}</td>
                  <td>{g.weekdays.split("").map((d) => DAYS[Number(d)]).join(", ")}</td>
                  <td>{g.member_count}</td>
                  <td className="right">
                    <button className="link" onClick={() => setEditing(g)}>Edit</button>{" "}
                    <button className="link danger" onClick={() => confirm(`Delete ${g.name}? Its people are kept but lose their class.`) &&
                      act.run(async () => { await api.deleteGroup(g.id); groups.reload(); })}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <p className="muted small">
        Arriving after "late until" counts as absent for the day (a staff member can still mark the person by hand).
        People without a class use the server's default times.
      </p>

      <section className="card">
        <h2>Holidays</h2>
        <form className="row" onSubmit={(e) => { e.preventDefault(); act.run(async () => { await api.createHoliday({ day: hDay, name: hName }); setHName(""); holidays.reload(); }); }}>
          <input type="date" value={hDay} onChange={(e) => setHDay(e.target.value)} />
          <input required placeholder="e.g. Diwali" value={hName} onChange={(e) => setHName(e.target.value)} />
          <button className="primary">Add holiday</button>
        </form>
        {holidays.data?.length ? (
          <ul className="plain" style={{ marginTop: 12 }}>
            {holidays.data.map((h) => (
              <li key={h.id}>
                <strong>{h.day}</strong> {h.name}{" "}
                <button className="link danger" onClick={() => act.run(async () => { await api.deleteHoliday(h.id); holidays.reload(); })}>Remove</button>
              </li>
            ))}
          </ul>
        ) : <p className="muted small">No holidays added. On a holiday nobody is counted absent.</p>}
      </section>

      {editing && (
        <GroupForm group={editing === "new" ? null : editing} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); groups.reload(); }} />
      )}
    </>
  );
}

function GroupForm({ group, onClose, onSaved }: { group: Group | null; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<GroupInput>({
    name: group?.name ?? "", kind: group?.kind ?? "class", on_time_until: group?.on_time_until ?? "09:00",
    late_until: group?.late_until ?? "11:00", weekdays: group?.weekdays ?? "01234",
  });
  const act = useAction();
  const set = (p: Partial<GroupInput>) => setF((x) => ({ ...x, ...p }));
  const toggleDay = (d: number) => {
    const s = new Set(f.weekdays.split(""));
    s.has(String(d)) ? s.delete(String(d)) : s.add(String(d));
    set({ weekdays: [...s].sort().join("") });
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await act.run(() => (group ? api.updateGroup(group.id, f) : api.createGroup(f)));
    if (ok) onSaved();
  }

  return (
    <Modal title={group ? `Edit ${group.name}` : "Add class"} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label>Name<input required value={f.name} onChange={(e) => set({ name: e.target.value })} placeholder="Class 7A" /></label>
        <label>Kind
          <select value={f.kind} onChange={(e) => set({ kind: e.target.value as GroupInput["kind"] })}>
            <option value="class">Class</option><option value="department">Department (staff)</option>
          </select>
        </label>
        <div className="row">
          <label>On time until<input type="time" required value={f.on_time_until} onChange={(e) => set({ on_time_until: e.target.value })} /></label>
          <label>Late until<input type="time" required value={f.late_until} onChange={(e) => set({ late_until: e.target.value })} /></label>
        </div>
        <div className="days">
          {DAYS.map((d, i) => (
            <label key={d} className="check"><input type="checkbox" checked={f.weekdays.includes(String(i))} onChange={() => toggleDay(i)} />{d}</label>
          ))}
        </div>
        {f.late_until <= f.on_time_until && <div className="error">"Late until" must be after "on time until".</div>}
        <ErrorNote error={act.error} />
        <div className="row end">
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={act.busy || !f.weekdays || f.late_until <= f.on_time_until}>Save</button>
        </div>
      </form>
    </Modal>
  );
}
