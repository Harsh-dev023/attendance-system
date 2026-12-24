import { useCallback, useEffect, useRef, useState } from "react";

export type CameraError =
  | "insecure" | "unsupported" | "denied" | "not_found" | "in_use" | "ended" | "unknown";

export const CAMERA_ERROR_TEXT: Record<CameraError, string> = {
  insecure: "The camera only works on a secure page. Open the dashboard over https:// (or on localhost).",
  unsupported: "This browser can't use a camera. Try a current Chrome, Edge, Safari or Firefox.",
  denied: "Camera access was blocked. Allow the camera for this site in the browser's address bar, then try again.",
  not_found: "No camera was found. Plug one in or pick another camera.",
  in_use: "The camera is being used by another app (Zoom, Teams, another tab…). Close it and try again.",
  ended: "The camera was disconnected.",
  unknown: "The camera couldn't be started.",
};

/** Tried in order: some webcams (and many older laptops) reject HD, and some reject any size at all. */
export const CONSTRAINT_LADDER: MediaTrackConstraints[] = [
  { width: { ideal: 1280 }, height: { ideal: 720 } },
  { width: { ideal: 640 }, height: { ideal: 480 } },
  {},
];

export function classifyError(e: unknown): CameraError {
  const name = (e as { name?: string })?.name ?? "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError") return "denied";
  if (name === "SecurityError") return "insecure";
  if (name === "NotFoundError" || name === "DevicesNotFoundError" || name === "OverconstrainedError") return "not_found";
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError") return "in_use";
  return "unknown";
}

/** Opens a camera, trying smaller sizes until one works. Errors that a smaller size won't fix
 *  (permission, no device) stop the ladder at once. */
export async function openStream(deviceId?: string, facingMode = "user"): Promise<MediaStream> {
  let last: unknown;
  for (const size of CONSTRAINT_LADDER) {
    const video: MediaTrackConstraints = { ...size, ...(deviceId ? { deviceId: { exact: deviceId } } : { facingMode }) };
    try {
      return await navigator.mediaDevices.getUserMedia({ video, audio: false });
    } catch (e) {
      last = e;
      const kind = classifyError(e);
      if (kind === "denied" || kind === "insecure") throw e;
      if (kind === "not_found" && (e as { name?: string }).name !== "OverconstrainedError" && !deviceId) throw e;
    }
  }
  throw last;
}

export interface UseCamera {
  videoRef: (el: HTMLVideoElement | null) => void;
  stream: MediaStream | null;
  error: CameraError | null;
  starting: boolean;
  devices: MediaDeviceInfo[];
  deviceId: string | undefined;
  resolution: string | null;
  setDeviceId: (id: string) => void;
  start: () => void;
  stop: () => void;
  capture: (quality?: number, maxWidth?: number) => Promise<Blob | null>;
}

/** A webcam for enrolment and kiosks. Stops the camera on unmount and while the tab is hidden
 *  (so the light goes off and other apps can use it), and notices unplugging. */
export function useCamera(active = true): UseCamera {
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [error, setError] = useState<CameraError | null>(null);
  const [starting, setStarting] = useState(false);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState<string | undefined>(() => localStorage.getItem("cameraDevice") ?? undefined);
  const [resolution, setResolution] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const attempt = useRef(0);

  const stop = useCallback(() => {
    attempt.current++;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (video.current) video.current.srcObject = null;
    setStream(null);
  }, []);

  const refreshDevices = useCallback(async () => {
    try {
      const all = await navigator.mediaDevices.enumerateDevices();
      setDevices(all.filter((d) => d.kind === "videoinput"));
    } catch {
      /* not fatal */
    }
  }, []);

  const start = useCallback(async () => {
    if (typeof window !== "undefined" && window.isSecureContext === false) return setError("insecure");
    if (!navigator.mediaDevices?.getUserMedia) return setError("unsupported");
    stop();
    const id = ++attempt.current;
    setStarting(true);
    setError(null);
    try {
      let s: MediaStream;
      try {
        s = await openStream(deviceId);
      } catch (e) {
        if (!deviceId) throw e;
        localStorage.removeItem("cameraDevice"); // the saved camera is gone: fall back to the default one
        s = await openStream();
      }
      if (id !== attempt.current) {
        s.getTracks().forEach((t) => t.stop()); // a newer start() or stop() happened meanwhile
        return;
      }
      streamRef.current = s;
      const track = s.getVideoTracks()[0];
      track?.addEventListener("ended", () => {
        if (streamRef.current === s) {
          stop();
          setError("ended");
        }
      });
      const st = track?.getSettings?.();
      setResolution(st?.width ? `${st.width}×${st.height}` : null);
      if (video.current) {
        video.current.srcObject = s;
        video.current.play?.().catch(() => {});
      }
      setStream(s);
      refreshDevices(); // labels are only available after permission is granted
    } catch (e) {
      if (id === attempt.current) setError(classifyError(e));
    } finally {
      if (id === attempt.current) setStarting(false);
    }
  }, [deviceId, stop, refreshDevices]);

  useEffect(() => {
    if (!active) return;
    start();
    return stop;
  }, [active, start, stop]);

  useEffect(() => {
    if (!active) return;
    const onVis = () => (document.hidden ? stop() : start());
    document.addEventListener("visibilitychange", onVis);
    const md = navigator.mediaDevices;
    md?.addEventListener?.("devicechange", refreshDevices);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      md?.removeEventListener?.("devicechange", refreshDevices);
    };
  }, [active, start, stop, refreshDevices]);

  const videoRef = useCallback((el: HTMLVideoElement | null) => {
    video.current = el;
    if (el && streamRef.current) {
      el.srcObject = streamRef.current;
      el.play?.().catch(() => {});
    }
  }, []);

  const choose = useCallback((id: string) => {
    localStorage.setItem("cameraDevice", id);
    setDeviceId(id);
  }, []);

  const capture = useCallback(async (quality = 0.9, maxWidth = 1280): Promise<Blob | null> => {
    const v = video.current;
    if (!v || !v.videoWidth) return null;
    const scale = Math.min(1, maxWidth / v.videoWidth);
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(v.videoWidth * scale);
    canvas.height = Math.round(v.videoHeight * scale);
    canvas.getContext("2d")?.drawImage(v, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", quality));
  }, []);

  return { videoRef, stream, error, starting, devices, deviceId, resolution, setDeviceId: choose, start, stop, capture };
}
