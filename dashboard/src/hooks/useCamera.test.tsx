import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CameraView } from "../components/CameraView";
import { classifyError, openStream, useCamera } from "./useCamera";

class FakeTrack {
  stopped = false;
  listeners: Record<string, () => void> = {};
  stop() { this.stopped = true; }
  getSettings() { return { width: 640, height: 480 }; }
  addEventListener(name: string, fn: () => void) { this.listeners[name] = fn; }
}
class FakeStream {
  track = new FakeTrack();
  getTracks() { return [this.track]; }
  getVideoTracks() { return [this.track]; }
}
const err = (name: string) => Object.assign(new Error(name), { name });

let getUserMedia: ReturnType<typeof vi.fn>;
beforeEach(() => {
  getUserMedia = vi.fn();
  Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia, enumerateDevices: vi.fn().mockResolvedValue([]), addEventListener: vi.fn(), removeEventListener: vi.fn() },
  });
  localStorage.clear();
});
afterEach(() => vi.restoreAllMocks());

function Harness({ active = true }: { active?: boolean }) {
  const cam = useCamera(active);
  return <><CameraView cam={cam} /><span data-testid="res">{cam.resolution}</span></>;
}

describe("openStream", () => {
  it("falls back to smaller sizes when the camera rejects HD", async () => {
    const s = new FakeStream();
    getUserMedia.mockRejectedValueOnce(err("OverconstrainedError")).mockRejectedValueOnce(err("NotReadableError")).mockResolvedValueOnce(s);
    expect(await openStream()).toBe(s);
    expect(getUserMedia).toHaveBeenCalledTimes(3);
    expect(getUserMedia.mock.calls[2][0].video.width).toBeUndefined(); // last try: no size at all
  });

  it("stops at once when permission is denied", async () => {
    getUserMedia.mockRejectedValue(err("NotAllowedError"));
    await expect(openStream()).rejects.toThrow();
    expect(getUserMedia).toHaveBeenCalledTimes(1);
  });

  it("classifies browser errors", () => {
    expect(classifyError(err("NotAllowedError"))).toBe("denied");
    expect(classifyError(err("NotFoundError"))).toBe("not_found");
    expect(classifyError(err("NotReadableError"))).toBe("in_use");
    expect(classifyError(err("Weird"))).toBe("unknown");
  });
});

describe("useCamera", () => {
  it("explains a denied camera and offers a retry", async () => {
    getUserMedia.mockRejectedValue(err("NotAllowedError"));
    render(<Harness />);
    await screen.findByText(/Camera access was blocked/);
    expect(screen.getByText("Try again")).toBeTruthy();
  });

  it("explains an insecure page without trying the camera", async () => {
    Object.defineProperty(window, "isSecureContext", { value: false, configurable: true });
    render(<Harness />);
    await screen.findByText(/secure page/);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("stops the camera on unmount and while the tab is hidden", async () => {
    const s1 = new FakeStream();
    const s2 = new FakeStream();
    getUserMedia.mockResolvedValueOnce(s1).mockResolvedValueOnce(s2);
    const { unmount } = render(<Harness />);
    await waitFor(() => expect(screen.getByTestId("res").textContent).toBe("640×480"));
    Object.defineProperty(document, "hidden", { value: true, configurable: true });
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(s1.track.stopped).toBe(true);
    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledTimes(2));
    unmount();
    expect(s2.track.stopped).toBe(true);
  });

  it("reports an unplugged camera", async () => {
    const s = new FakeStream();
    getUserMedia.mockResolvedValue(s);
    render(<Harness />);
    await waitFor(() => expect(s.track.listeners.ended).toBeTruthy());
    act(() => s.track.listeners.ended());
    await screen.findByText(/disconnected/);
  });
});
