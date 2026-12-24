import { useEffect } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Badge, Empty, ErrorNote, PageHeader, StatCard } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../stores/auth";
import { useLive } from "../stores/live";
import { fmtAgo, fmtTime } from "../utils";

export function Overview() {
  const tick = useLive((s) => s.tick);
  const events = useLive((s) => s.events);
  const summary = useAsync(() => api.summary(), []);
  const admin = useAuth((st) => st.user?.role === "admin");
  const cameras = useAsync(() => (admin ? api.cameras() : Promise.resolve([])), [admin]);

  useEffect(() => {
    if (tick) summary.reload();
  }, [tick]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const t = setInterval(() => cameras.reload(), 20000);
    return () => clearInterval(t);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const s = summary.data;
  const hours = s ? Object.entries(s.arrivals_by_hour) : [];
  const maxH = Math.max(1, ...hours.map(([, n]) => n));
  const rate = s && s.expected ? Math.round(((s.present + s.late) / s.expected) * 100) : 0;

  return (
    <>
      <PageHeader title="Today" />
      <ErrorNote error={summary.error} />
      <section className="stats">
        <StatCard label="Present" value={s?.present ?? "–"} sub={s ? `${rate}% of ${s.expected} expected` : undefined} tone="good" />
        <StatCard label="Late" value={s?.late ?? "–"} tone="warn" />
        <StatCard label={s?.pending ? "Not in yet" : "Absent"} value={s ? (s.pending || s.absent) : "–"} tone="bad"
          sub={s?.excused ? `${s.excused} excused` : undefined} />
        <StatCard label="Unknown faces" value={s?.unknown_faces ?? "–"} />
        {!!s?.liveness_flags && <StatCard label="Liveness flags" value={s.liveness_flags} tone="warn" sub="check these check-ins" />}
        <StatCard label="Cameras online" value={s ? `${s.cameras_online}/${s.cameras_total}` : "–"} />
      </section>

      <div className="grid-2">
        <section className="card">
          <h2>Live feed</h2>
          {events.length === 0 ? (
            <Empty>No one recognised yet. Start a camera worker and stand in front of it.</Empty>
          ) : (
            <ul className="feed">
              {events.filter((e) => e.result !== "duplicate").map((e) => (
                <li key={e.id}>
                  <span className="feed-time">{fmtTime(e.timestamp)}</span>
                  <span className="feed-name">{e.name ?? "Unknown person"}</span>
                  <Badge status={e.result} />
                  {e.liveness === "suspected" && <Badge status="suspected" />}
                  <span className="muted small">{e.camera}{e.name ? ` · ${(e.similarity * 100).toFixed(0)}% match` : ""}</span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="stack">
          <section className="card">
            <h2>Arrivals by hour</h2>
            {hours.length === 0 ? (
              <Empty>No check-ins yet today.</Empty>
            ) : (
              <div className="bars">
                {hours.map(([h, n]) => (
                  <div key={h} className="bar-row">
                    <span className="bar-label">{h.padStart(2, "0")}:00</span>
                    <div className="bar"><div style={{ width: `${(n / maxH) * 100}%` }} /></div>
                    <span className="bar-value">{n}</span>
                  </div>
                ))}
              </div>
            )}
          </section>
          {admin && <section className="card">
            <h2>Cameras</h2>
            {cameras.data?.length ? (
              <ul className="plain">
                {cameras.data.map((c) => (
                  <li key={c.id}>
                    <span className={`dot ${c.online ? "on" : "off"}`} /> <strong>{c.name}</strong>
                    <span className="muted small"> {c.location ?? ""} · {c.online ? "online" : `last seen ${fmtAgo(c.last_seen)}`}
                      {c.stats?.last_error ? ` · ${c.stats.last_error}` : ""}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty>No camera has connected yet. See <Link to="/cameras">Cameras</Link>.</Empty>
            )}
          </section>}
        </div>
      </div>
    </>
  );
}
