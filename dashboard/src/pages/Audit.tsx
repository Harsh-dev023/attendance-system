import { useState } from "react";
import { api } from "../api/client";
import { Empty, ErrorNote, PageHeader } from "../components/ui";
import { useAsync } from "../hooks/useAsync";

const show = (v: Record<string, unknown> | null) =>
  v ? Object.entries(v).map(([k, x]) => `${k}: ${typeof x === "string" ? x.replace(/T(\d\d:\d\d).*/, " $1") : JSON.stringify(x)}`).join(", ") : "";

export function Audit() {
  const [source, setSource] = useState("");
  const rows = useAsync(() => api.audit({ source: source || undefined, limit: 300 }), [source]);
  return (
    <>
      <PageHeader title="Audit log">
        <select value={source} onChange={(e) => setSource(e.target.value)} aria-label="Source">
          <option value="">Everything</option>
          <option value="manual">Changes by staff</option>
          <option value="auto">Camera check-ins</option>
          <option value="import">Imports</option>
          <option value="system">System (retention clean-up)</option>
        </select>
      </PageHeader>
      <p className="muted small">Every manual mark, correction, deletion and setting change, with who did it and why. Entries can't be edited.</p>
      <ErrorNote error={rows.error} />
      <section className="card flush">
        {!rows.data?.length ? <Empty>{rows.loading ? "Loading…" : "Nothing recorded yet."}</Empty> : (
          <table>
            <thead><tr><th>When</th><th>Who</th><th>Action</th><th>Person / day</th><th>Change</th><th>Reason</th></tr></thead>
            <tbody>
              {rows.data.map((a) => (
                <tr key={a.id}>
                  <td className="nowrap">{a.timestamp.slice(0, 16).replace("T", " ")}</td>
                  <td>{a.actor}<div className="muted small">{a.source}</div></td>
                  <td>{a.action.replace(/_/g, " ")}</td>
                  <td>{a.person_name ?? (a.person_id ? `#${a.person_id}` : "—")}{a.day ? <div className="muted small">{a.day}</div> : null}</td>
                  <td className="small">
                    {a.old && <div className="muted">was {show(a.old)}</div>}
                    {a.new && <div>now {show(a.new)}</div>}
                  </td>
                  <td className="small">{a.reason ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
