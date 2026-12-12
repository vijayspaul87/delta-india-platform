import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get } from "./api";
import { live, useLive, type Topic } from "./stream";

export interface Query<T> {
  data: T | undefined;
  error: string | null;
  loading: boolean;
  reload: () => void;
  /** Replace the data with a value the server just returned (e.g. from a PUT). */
  set: (data: T) => void;
}

/** GET `path` (null = skip); re-fetch when `topics` change on the live stream (debounced),
 * every `pollMs` if given, and when `path` changes. */
export function useQuery<T>(path: string | null, opts: { topics?: Topic[]; pollMs?: number } = {}): Query<T> {
  // Results are kept with the path they belong to, so data for another path (e.g. another
  // symbol) is never shown, and `loading` is derived instead of set inside the effect.
  const [res, setRes] = useState<{ path: string; data?: T; error: string | null } | null>(null);
  const [tick, setTick] = useState(0);
  const topics = opts.topics ?? [];
  const version = useLive((s) => topics.reduce((a, t) => a + s.versions[t] * 1, 0));
  const debounced = useDebounced(version, 300);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  const [doneFor, setDoneFor] = useState<string>("");
  const reqKey = `${path}|${tick}|${debounced}`;

  useEffect(() => {
    if (!path) return;
    const ctl = new AbortController();
    get<T>(path, { signal: ctl.signal })
      .then((d) => setRes({ path, data: d, error: null }))
      .catch((e: unknown) => {
        if (ctl.signal.aborted) return;
        const msg = e instanceof ApiError || e instanceof Error ? e.message : String(e);
        setRes((r) => ({ path, data: r?.path === path ? r.data : undefined, error: msg }));
      })
      .finally(() => !ctl.signal.aborted && setDoneFor(reqKey));
    return () => ctl.abort();
  }, [path, reqKey]);
  const data = res?.path === path ? res.data : undefined;
  const error = res?.path === path ? res.error : null;
  const loading = !!path && doneFor !== reqKey;

  // A change signal can arrive before the agent that stores the change has written it (the
  // UI and Reconciliation read the same stream), so read once more shortly after.
  useEffect(() => {
    if (!debounced || !path) return;
    const id = setTimeout(reload, 1500);
    return () => clearTimeout(id);
  }, [debounced, path, reload]);

  useEffect(() => {
    if (!opts.pollMs || !path) return;
    const id = setInterval(reload, opts.pollMs);
    return () => clearInterval(id);
  }, [opts.pollMs, path, reload]);

  const set = useCallback((d: T) => path && setRes({ path, data: d, error: null }), [path]);

  return { data, error, loading, reload, set };
}

export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

/** Re-render every `ms` (for "x seconds ago" labels). */
export function useNow(ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}

export function useMark(symbol: string | undefined): number | undefined {
  return useLive((s) => (symbol ? s.marks[symbol]?.price : undefined));
}

/** Run an async action with busy/error state. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const run = useCallback(async <R,>(fn: () => Promise<R>): Promise<R | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      if (mounted.current) setError(e instanceof Error ? e.message : String(e));
      return undefined;
    } finally {
      if (mounted.current) setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

export { live };
