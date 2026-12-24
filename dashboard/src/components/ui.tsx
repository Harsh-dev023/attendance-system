import type { ReactNode } from "react";
import type { Group, Status } from "../api/client";

export function StatCard({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: string; tone?: string }) {
  return (
    <div className={`card stat ${tone ?? ""}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

const STATUS_LABEL: Record<string, string> = {
  present: "Present", late: "Late", absent: "Absent", excused: "Excused", holiday: "Holiday", off: "No school",
  pending: "Not in yet", checked_in: "Checked in", checked_out: "Checked out", unknown: "Unknown face",
  ignored: "Inactive person", duplicate: "Seen again", manual_locked: "Marked by staff",
  spoof_suspected: "Blocked: not live", suspected: "Liveness flag",
};

export function Badge({ status }: { status: Status | string }) {
  return <span className={`badge ${status}`}>{STATUS_LABEL[status] ?? status}</span>;
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="page-header">
      <h1>{title}</h1>
      <div className="actions">{children}</div>
    </header>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  return error ? <div className="error">{error}</div> : null;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="link" onClick={onClose} aria-label="Close">✕</button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function GroupSelect({ groups, value, onChange, none = "All classes" }: {
  groups: Group[] | null | undefined; value: number | null; onChange: (id: number | null) => void; none?: string;
}) {
  return (
    <select value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} aria-label="Class">
      <option value="">{none}</option>
      {groups?.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
    </select>
  );
}
