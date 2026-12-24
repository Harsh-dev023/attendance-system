import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuth } from "../stores/auth";
import { api, NetworkError } from "./client";

const user = { id: 1, username: "admin", role: "admin" as const, email: null, active: true, group_ids: [] };
const res = (status: number, body?: unknown) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  useAuth.setState({ token: "old", user });
});
afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("refreshes an expired token once and retries", async () => {
    fetchMock
      .mockResolvedValueOnce(res(401, { detail: "expired" }))
      .mockResolvedValueOnce(res(200, { access_token: "new", expires_at: "", user }))
      .mockResolvedValueOnce(res(200, []));
    expect(await api.groups()).toEqual([]);
    expect(fetchMock.mock.calls[1][0]).toBe("/api/auth/refresh");
    expect((fetchMock.mock.calls[2][1].headers as Headers).get("Authorization")).toBe("Bearer new");
    expect(useAuth.getState().token).toBe("new");
  });

  it("signs out when the refresh fails", async () => {
    fetchMock.mockResolvedValueOnce(res(401, { detail: "expired" })).mockResolvedValueOnce(res(401, { detail: "no" }));
    await expect(api.groups()).rejects.toThrow("expired");
    expect(useAuth.getState().token).toBeNull();
  });

  it("turns validation errors into readable text", async () => {
    fetchMock.mockResolvedValueOnce(res(422, { detail: [{ loc: ["body", "reason"], msg: "too short" }] }));
    await expect(api.groups()).rejects.toThrow("reason: too short");
  });

  it("reports a network failure distinctly", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(api.groups()).rejects.toBeInstanceOf(NetworkError);
  });
});
