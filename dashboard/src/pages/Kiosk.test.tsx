import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const cam = {
  videoRef: () => {}, stream: {} as MediaStream, error: null, starting: false, devices: [], deviceId: undefined,
  resolution: "640×480", setDeviceId: () => {}, start: () => {}, stop: () => {},
  capture: vi.fn().mockResolvedValue(new Blob(["x"], { type: "image/jpeg" })),
};
vi.mock("../hooks/useCamera", async (orig) => ({ ...(await orig<object>()), useCamera: () => cam }));
// A plain function rather than vi.fn: vitest reports a rejected promise returned by a vi.fn
// as a test failure even when the caller catches it.
const calls: unknown[][] = [];
let reply: (...a: unknown[]) => Promise<unknown> = async () => ({ state: "scanning", message: "Look" });
vi.mock("../api/client", async (orig) => {
  const real = await orig<typeof import("../api/client")>();
  return { ...real, api: { ...real.api, kioskFrame: (...a: unknown[]) => { calls.push(a); return reply(...a); } } };
});

import { NetworkError } from "../api/client";
import { Kiosk } from "./Kiosk";

const show = () => render(
  <MemoryRouter initialEntries={["/kiosk/front-desk"]}>
    <Routes><Route path="/kiosk/:cameraName" element={<Kiosk />} /></Routes>
  </MemoryRouter>,
);

describe("Kiosk", () => {
  beforeEach(() => { calls.length = 0; });

  it("sends frames for its camera name and shows the result", async () => {
    reply = async () => ({ state: "recognized", message: "Welcome, Asha", name: "Asha" });
    const { container } = show();
    await screen.findByText("Welcome, Asha");
    expect(calls[0][0]).toBe("front-desk");
    expect(container.querySelector(".kiosk.state-recognized")).toBeTruthy();
  });

  it("shows the head-turn challenge with progress", async () => {
    reply = async () => ({ state: "challenge", message: "Slowly turn your head to your left", progress: 0.5 });
    const { container } = show();
    await screen.findByText(/turn your head to your left/);
    expect((container.querySelector(".progress > div") as HTMLElement).style.width).toBe("50%");
  });

  it("says plainly when the server can't be reached", async () => {
    reply = async () => { throw new NetworkError(); };
    show();
    await screen.findByText(/Can't reach the server/);
  });

  it("only has one request in flight at a time", async () => {
    let release!: () => void;
    let first = true;
    reply = () => first
      ? new Promise((r) => { first = false; release = () => r({ state: "scanning", message: "Look" }); })
      : Promise.resolve({ state: "scanning", message: "Look" });
    show();
    await waitFor(() => expect(calls.length).toBe(1));
    await new Promise((r) => setTimeout(r, 400));
    expect(calls.length).toBe(1);
    release();
    await waitFor(() => expect(calls.length).toBeGreaterThan(1));
  });
});
