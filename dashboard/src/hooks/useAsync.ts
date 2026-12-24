import { useCallback, useEffect, useRef, useState } from "react";

/** Runs `fn` when `deps` change; `reload` runs it again. Only the latest call's result is kept,
 *  so a slow earlier request can't overwrite a newer one, and nothing is set after unmount. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const latest = useRef(0);
  const mounted = useRef(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(fn, deps);

  const reload = useCallback(() => {
    const id = ++latest.current;
    setLoading(true);
    return run()
      .then((d) => {
        if (mounted.current && id === latest.current) {
          setData(d);
          setError(null);
        }
      })
      .catch((e) => {
        if (mounted.current && id === latest.current) setError(e?.message ?? String(e));
      })
      .finally(() => {
        if (mounted.current && id === latest.current) setLoading(false);
      });
  }, [run]);

  useEffect(() => {
    mounted.current = true;
    reload();
    return () => {
      mounted.current = false;
    };
  }, [reload]);

  return { data, error, loading, reload, setData };
}

/** Wraps a button action: tracks busy state and turns any error into a message. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e: any) {
      setError(e?.message ?? String(e));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  /** Like run, for actions with no result: true if it worked. */
  const attempt = useCallback(async (fn: () => Promise<unknown>): Promise<boolean> => {
    let ok = false;
    await run(async () => {
      await fn();
      ok = true;
    });
    return ok;
  }, [run]);
  return { busy, error, run, attempt, setError };
}
