import { useEffect, useState } from "react";
import { api, type EnrollResult } from "../api/client";
import { useCamera } from "../hooks/useCamera";
import { CameraView } from "./CameraView";
import { Modal } from "./ui";

const STEPS = [
  "Look straight at the camera",
  "Turn your head slightly to your left",
  "Turn your head slightly to your right",
  "Look straight again, with a different expression",
  "Lift your chin slightly",
];

/** Guided capture of several angles. The server checks each photo (size, light, blur, pose)
 *  and says which ones it rejected and why. */
export function CaptureFaces({ personId, name, onClose, onDone }: {
  personId: number; name: string; onClose: () => void; onDone: (r: EnrollResult) => void;
}) {
  const cam = useCamera(true);
  const [shots, setShots] = useState<{ blob: Blob; url: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => () => shots.forEach((s) => URL.revokeObjectURL(s.url)), [shots]);

  async function take() {
    const blob = await cam.capture(0.92);
    if (blob) setShots((s) => [...s, { blob, url: URL.createObjectURL(blob) }]);
  }

  async function upload() {
    setBusy(true);
    setError(null);
    try {
      const r = await api.uploadFaces(personId, shots.map((s) => s.blob));
      cam.stop();
      onDone(r);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const step = STEPS[Math.min(shots.length, STEPS.length - 1)];
  return (
    <Modal title={`Capture ${name}`} onClose={() => { cam.stop(); onClose(); }}>
      <CameraView cam={cam} />
      <p className="capture-prompt">{shots.length < STEPS.length ? `${shots.length + 1}/${STEPS.length}: ${step}` : "That's enough photos."}</p>
      <div className="thumbs">
        {shots.map((s, i) => (
          <button key={s.url} className="thumb" title="Remove" onClick={() => setShots((all) => all.filter((_, j) => j !== i))}>
            <img src={s.url} alt={`Capture ${i + 1}`} />
          </button>
        ))}
      </div>
      {error && <div className="error">{error}</div>}
      <div className="row end">
        <button onClick={take} disabled={!cam.stream || shots.length >= 8}>Take photo</button>
        <button className="primary" onClick={upload} disabled={busy || shots.length === 0}>
          {busy ? "Checking…" : `Save ${shots.length} photo${shots.length === 1 ? "" : "s"}`}
        </button>
      </div>
    </Modal>
  );
}
