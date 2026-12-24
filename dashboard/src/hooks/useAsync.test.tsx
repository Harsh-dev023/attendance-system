import { act, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { useAsync } from "./useAsync";

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

describe("useAsync", () => {
  it("keeps the newest result when an older request finishes last", async () => {
    const calls: Record<string, ReturnType<typeof deferred<string>>> = { a: deferred(), b: deferred() };
    let setKey!: (k: string) => void;
    function View() {
      const [key, set] = useState("a");
      setKey = set;
      const r = useAsync(() => calls[key].promise, [key]);
      return <div data-testid="out">{r.data ?? "none"}</div>;
    }
    render(<View />);
    act(() => setKey("b"));
    await act(async () => calls.b.resolve("result b"));
    await act(async () => calls.a.resolve("stale a"));
    expect(screen.getByTestId("out").textContent).toBe("result b");
  });

  it("does not update after unmount", async () => {
    const d = deferred<string>();
    function View() {
      const r = useAsync(() => d.promise, []);
      return <div>{r.data}</div>;
    }
    const { unmount } = render(<View />);
    unmount();
    await act(async () => d.resolve("late")); // would warn / throw if state were set
  });

  it("shows errors", async () => {
    function View() {
      const r = useAsync(() => Promise.reject(new Error("boom")), []);
      return <div data-testid="err">{r.error}</div>;
    }
    render(<View />);
    await waitFor(() => expect(screen.getByTestId("err").textContent).toBe("boom"));
  });
});
