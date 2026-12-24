import { FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, NetworkError, type KioskReply } from "../api/client";
import { CameraView } from "../components/CameraView";
import { useCamera } from "../hooks/useCamera";
import { useOnline } from "../hooks/useOnline";
import { useAuth } from "../stores/auth";

const FRAME_INTERVAL_MS = 250; // about 4 frames a second; only one request is ever in flight
const RESULT_HOLD_MS = 3000;
const FINAL = new Set(["recognized", "already", "unknown", "spoof"]);

const newSession = () =>
  (crypto.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^a-z0-9]/gi, "").slice(0, 32);

/** Full-screen check-in point on a tablet or laptop: the browser sends frames, the server recognises. */
export function Kiosk() {
  const { cameraName = "" } = useParams();
  const cam = useCamera(true);
  const online = useOnline();
  const role = useAuth((s) => s.user?.role);
  const [reply, setReply] = useState<KioskReply | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const session = useRef(newSession());
  const holdUntil = useRef(0);

  useEffect(() => {
    if (!cam.stream) return;
    let stopped = false;
    let timer: number;
    const loop = async () => {
      if (stopped) return;
      const started = Date.now();
      if (started >= holdUntil.current) {
        const frame = await cam.capture(0.8, 640);
        if (frame && !stopped) {
          try {
            const r = await api.kioskFrame(cameraName, session.current, frame);
            if (stopped) return;
            setProblem(null);
            setReply(r);
            if (FINAL.has(r.state)) holdUntil.current = Date.now() + RESULT_HOLD_MS;
          } catch (e) {
            if (stopped) return;
            setProblem(e instanceof NetworkError
              ? "Can't reach the server, so attendance can't be marked here right now. Please sign in at the office."
              : (e as Error).message);
          }
        }
      }
      timer = window.setTimeout(loop, Math.max(0, FRAME_INTERVAL_MS - (Date.now() - started)));
    };
    loop();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [cam.stream, cam.capture, cameraName]);

  const noCamera = !cam.stream;
  const state = problem || cam.error ? "error" : reply?.state ?? "scanning";
  const message = cam.error
    ? "Camera not available: attendance can't be marked here. Please sign in at the office."
    : noCamera
      ? "Starting the camera…"
      : problem ?? (!online ? "Offline: attendance can't be marked right now." : reply?.message ?? "Look at the camera");
  const box = reply?.box && !problem ? reply.box : null;

  return (
    <div className={`kiosk state-${state}`}>
      <header className="kiosk-head">
        <span>{cameraName}</span>
        {role !== "kiosk" && <Link to="/kiosk" className="kiosk-exit">Exit kiosk</Link>}
      </header>
      <CameraView
        cam={cam}
        overlay={box && (
          <div className="face-box" style={{
            left: `${(1 - box.x - box.w) * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%`,
          }} />
        )}
      />
      <div className="kiosk-message" role="status" aria-live="polite">
        <div className="kiosk-title">{message}</div>
        {(state === "verifying" || state === "challenge") && (
          <div className="progress"><div style={{ width: `${Math.round((reply?.progress ?? 0) * 100)}%` }} /></div>
        )}
      </div>
    </div>
  );
}

export function KioskPicker() {
  const navigate = useNavigate();
  const [name, setName] = useState(localStorage.getItem("kioskName") ?? "front-desk");
  const valid = /^[A-Za-z0-9_.-]{1,120}$/.test(name);
  function go(e: FormEvent) {
    e.preventDefault();
    localStorage.setItem("kioskName", name);
    navigate(`/kiosk/${encodeURIComponent(name)}`);
  }
  return (
    <div className="login">
      <form className="card login-card" onSubmit={go}>
        <h1>Kiosk mode</h1>
        <p className="muted">
          Turns this device into a check-in point using its own camera. Name it after where it stands; the name shows up
          as the camera in reports. People must face it one at a time and will be asked to turn their head.
        </p>
        <label>Kiosk name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
        {!valid && <div className="error">Use letters, numbers, dots, dashes or underscores.</div>}
        <button className="primary" disabled={!valid}>Start kiosk</button>
      </form>
    </div>
  );
}
