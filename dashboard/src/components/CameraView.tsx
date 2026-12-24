import type { ReactNode } from "react";
import { CAMERA_ERROR_TEXT, type UseCamera } from "../hooks/useCamera";

/** The live preview with camera picker and error/retry states, shared by enrolment and kiosk. */
export function CameraView({ cam, mirror = true, overlay, compact }: {
  cam: UseCamera; mirror?: boolean; overlay?: ReactNode; compact?: boolean;
}) {
  return (
    <div className={`camera ${compact ? "compact" : ""}`}>
      <div className="camera-frame">
        <video ref={cam.videoRef} autoPlay playsInline muted className={mirror ? "mirror" : ""} />
        {overlay}
        {!cam.stream && (
          <div className="camera-state" role="status">
            {cam.error ? (
              <>
                <p>{CAMERA_ERROR_TEXT[cam.error]}</p>
                {cam.error !== "insecure" && cam.error !== "unsupported" && (
                  <button className="primary" onClick={cam.start}>Try again</button>
                )}
              </>
            ) : (
              <p>{cam.starting ? "Starting camera… (allow access if the browser asks)" : "Camera off"}</p>
            )}
          </div>
        )}
      </div>
      {cam.devices.length > 1 && (
        <label className="camera-pick">
          Camera
          <select value={cam.deviceId ?? ""} onChange={(e) => cam.setDeviceId(e.target.value)}>
            {!cam.deviceId && <option value="">Default</option>}
            {cam.devices.map((d, i) => (
              <option key={d.deviceId} value={d.deviceId}>{d.label || `Camera ${i + 1}`}</option>
            ))}
          </select>
        </label>
      )}
    </div>
  );
}
