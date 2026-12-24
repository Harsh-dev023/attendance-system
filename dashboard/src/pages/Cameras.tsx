import { FormEvent, useEffect, useState } from "react";
import { api, type Camera, type CameraInput } from "../api/client";
import { Empty, ErrorNote, Modal, PageHeader } from "../components/ui";
import { useAction, useAsync } from "../hooks/useAsync";
import { fmtAgo } from "../utils";

const ROLE_TEXT = { entry: "Entry (check-in)", exit: "Exit (check-out)", both: "Both" };

export function Cameras() {
  const cams = useAsync(() => api.cameras(), []);
  const [editing, setEditing] = useState<Camera | "new" | null>(null);
  const [key, setKey] = useState<{ camera: string; key: string } | null>(null);
  const act = useAction();

  useEffect(() => {
    const t = setInterval(() => cams.reload(), 15000);
    return () => clearInterval(t);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      <PageHeader title="Cameras">
        <button className="primary" onClick={() => setEditing("new")}>Add camera</button>
      </PageHeader>
      <ErrorNote error={cams.error ?? act.error} />
      <section className="card flush">
        {!cams.data?.length ? (
          <Empty>{cams.loading ? "Loading…" : "No cameras yet. Add one here, or just start a worker: it registers itself."}</Empty>
        ) : (
          <table>
            <thead>
              <tr><th>Camera</th><th>Role</th><th>Status</th><th>Health</th><th>Key</th><th /></tr>
            </thead>
            <tbody>
              {cams.data.map((c) => (
                <tr key={c.id}>
                  <td>
                    <strong>{c.name}</strong> {c.kind === "kiosk" && <span className="tag">kiosk</span>}
                    <div className="muted small">{c.location ?? ""}{c.source ? ` · ${c.source}` : ""}</div>
                  </td>
                  <td>{ROLE_TEXT[c.role]}{c.match_threshold ? <div className="muted small">threshold {c.match_threshold}</div> : null}</td>
                  <td><span className={`dot ${c.online ? "on" : "off"}`} /> {c.online ? "Online" : `Last seen ${fmtAgo(c.last_seen)}`}</td>
                  <td className="small">
                    {c.stats ? (
                      <>
                        {c.stats.processed_fps ?? "?"} fps{c.stats.resolution ? ` · ${c.stats.resolution}` : ""}
                        {c.stats.detect_ms ? ` · detect ${c.stats.detect_ms} ms` : ""}
                        {!!c.stats.reconnects && <div className="warn-text">{c.stats.reconnects} reconnect(s)</div>}
                        {!!c.stats.queued_events && <div className="warn-text">{c.stats.queued_events} event(s) waiting to send</div>}
                        {c.stats.last_error && <div className="bad-text">{c.stats.last_error}</div>}
                      </>
                    ) : <span className="muted">—</span>}
                  </td>
                  <td className="small">
                    {c.api_key_prefix ? <code>{c.api_key_prefix}…</code> : <span className="muted">shared key</span>}
                    <div className="row">
                      <button className="link" onClick={() => act.run(async () => {
                        if (c.api_key_prefix && !confirm(`Replace ${c.name}'s key? The worker will stop until you give it the new one.`)) return;
                        const r = await api.issueCameraKey(c.id);
                        setKey({ camera: c.name, key: r.api_key });
                        cams.reload();
                      })}>{c.api_key_prefix ? "Rotate" : "Issue key"}</button>
                      {c.api_key_prefix && (
                        <button className="link danger" onClick={() => confirm(`Revoke ${c.name}'s key?`) &&
                          act.run(async () => { await api.revokeCameraKey(c.id); cams.reload(); })}>Revoke</button>
                      )}
                    </div>
                  </td>
                  <td className="right">
                    <button className="link" onClick={() => setEditing(c)}>Edit</button>{" "}
                    <button className="link danger" onClick={() => confirm(`Delete camera ${c.name}? Its past events are kept.`) &&
                      act.run(async () => { await api.deleteCamera(c.id); cams.reload(); })}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card help">
        <h2>Connecting a camera</h2>
        <p>Run the camera worker on any computer that can reach the camera (a mini-PC by the NVR is ideal). Find and test the camera first:</p>
        <pre>{`cd camera-worker
python -m worker download-models
python -m worker cameras                     # list webcams
python -m worker cameras --preset hikvision --host 192.168.1.64 --user admin   # test an IP camera / NVR`}</pre>
        <p>Then start it with this camera's name and key (Issue key above):</p>
        <pre>{`export API_URL=http://<this server>:8000 WORKER_API_KEY=<camera key>
python -m worker --mode api --camera-name gate --preset hikvision --host 192.168.1.64 --user admin --channel 1 --stream sub run`}</pre>
        <p className="muted small">
          Presets: hikvision, dahua, cpplus, uniview, tplink, axis, generic, or pass any <code>--source rtsp://…</code>.
          The worker keeps events on disk while the server is unreachable and sends them later.
          For a tablet or laptop at a door, use <strong>Kiosk mode</strong> instead.
        </p>
      </section>

      {editing && (
        <CameraForm camera={editing === "new" ? null : editing} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); cams.reload(); }} />
      )}
      {key && (
        <Modal title={`Key for ${key.camera}`} onClose={() => setKey(null)}>
          <p>Copy it now: it is shown only once. Give it to the worker as <code>WORKER_API_KEY</code>.</p>
          <pre className="selectable">{key.key}</pre>
          <div className="row end">
            <button onClick={() => navigator.clipboard?.writeText(key.key)}>Copy</button>
            <button className="primary" onClick={() => setKey(null)}>Done</button>
          </div>
        </Modal>
      )}
    </>
  );
}

function CameraForm({ camera, onClose, onSaved }: { camera: Camera | null; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<CameraInput>({
    name: camera?.name ?? "", location: camera?.location ?? "", source: camera?.source ?? "",
    role: camera?.role ?? "both", kind: camera?.kind ?? "worker", match_threshold: camera?.match_threshold ?? null,
  });
  const act = useAction();
  const set = (p: Partial<CameraInput>) => setF((x) => ({ ...x, ...p }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    const body = { ...f, location: f.location || null, source: f.source || null };
    const ok = await act.run(() => (camera ? api.updateCamera(camera.id, body) : api.createCamera(body)));
    if (ok) onSaved();
  }

  return (
    <Modal title={camera ? `Edit ${camera.name}` : "Add camera"} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label>Name (used by the worker's --camera-name)
          <input required pattern="[A-Za-z0-9_.\-]+" value={f.name} onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label>Location<input value={f.location ?? ""} onChange={(e) => set({ location: e.target.value })} placeholder="Main gate" /></label>
        <label>Description of the source (optional, don't put passwords here)
          <input value={f.source ?? ""} onChange={(e) => set({ source: e.target.value })} placeholder="NVR channel 3" />
        </label>
        <div className="row">
          <label>Role
            <select value={f.role} onChange={(e) => set({ role: e.target.value as CameraInput["role"] })}>
              <option value="both">Both: first sighting checks in, later ones check out</option>
              <option value="entry">Entry: only checks in</option>
              <option value="exit">Exit: only checks out</option>
            </select>
          </label>
          <label>Type
            <select value={f.kind} onChange={(e) => set({ kind: e.target.value as CameraInput["kind"] })}>
              <option value="worker">Camera worker</option><option value="kiosk">Browser kiosk</option>
            </select>
          </label>
        </div>
        <label>Match threshold (blank = server default; calibrate with scripts/calibrate_threshold.py)
          <input type="number" step="0.01" min="0.2" max="0.9" value={f.match_threshold ?? ""}
            onChange={(e) => set({ match_threshold: e.target.value ? Number(e.target.value) : null })} />
        </label>
        <ErrorNote error={act.error} />
        <div className="row end">
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={act.busy}>Save</button>
        </div>
      </form>
    </Modal>
  );
}
