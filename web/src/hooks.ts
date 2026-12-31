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

/** Read-only screens keep their last answer for a few minutes, so opening one again shows it at once
 * while the new one loads. Never positions, orders, prices, limits or anything a form starts from:
 * those must be read fresh. */
const KEEP =
  /^\/(stats\/|news|bot\/(quality|old-years|ideas|entry-tags|desk)|market\/candles|review\/weekly|reviews|checkins|positions\/closed|jarvis\/(learned|backtests))/;
const KEEP_MS = 3 * 60_000;
const KEEP_MAX = 40;
const kept = new Map<string, { at: number; data: unknown }>();
export const keepable = (path: string) => KEEP.test(path);
function remember(path: string, data: unknown): void {
  if (!keepable(path)) return;
  kept.delete(path); // the newest go last, the oldest are dropped first
  kept.set(path, { at: Date.now(), data });
  if (kept.size > KEEP_MAX) kept.delete(kept.keys().next().value!);
}
function recall<T>(path: string): T | undefined {
  const k = kept.get(path);
  return k && Date.now() - k.at < KEEP_MS ? (k.data as T) : undefined;
}
/** Signed out: nothing of the account stays in memory. */
export const forgetAll = () => kept.clear();

// first answers still on their way, for useSettled
let waiting = 0;

/** False until the screen's first answers are in (at most `maxMs`): it then appears whole instead
 * of jumping as each card fills. */
export function useSettled(maxMs = 400): boolean {
  const [ok, setOk] = useState(false);
  useEffect(() => {
    const start = performance.now();
    let quiet = 0;
    const id = setInterval(() => {
      quiet = waiting > 0 ? 0 : quiet + 1;
      if (quiet >= 2 || performance.now() - start > maxMs) {
        clearInterval(id);
        setOk(true);
      }
    }, 16);
    return () => clearInterval(id);
  }, [maxMs]);
  return ok;
}

/** GET `path` (null = skip); re-fetch when `topics` change on the live stream (debounced),
 * every `pollMs` if given, and when `path` changes. */
export function useQuery<T>(path: string | null, opts: { topics?: Topic[]; pollMs?: number } = {}): Query<T> {
  // Results are kept with the path they belong to, so data for another path (e.g. another
  // symbol) is never shown, and `loading` is derived instead of set inside the effect.
  const [res, setRes] = useState<{ path: string; data?: T; error: string | null } | null>(() => {
    const data = path ? recall<T>(path) : undefined;
    return path && data !== undefined ? { path, data, error: null } : null;
  });
  const [shown, setShown] = useState(path);
  if (shown !== path) {
    // another path (a timeframe, a tab): its last answer at once, if there is one
    setShown(path);
    const data = path ? recall<T>(path) : undefined;
    if (path && data !== undefined) setRes({ path, data, error: null });
  }
  const [tick, setTick] = useState(0);
  const topics = opts.topics ?? [];
  const version = useLive((s) => topics.reduce((a, t) => a + s.versions[t] * 1, 0));
  const debounced = useDebounced(version, 300);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  const [doneFor, setDoneFor] = useState<string>("");
  const reqKey = `${path}|${tick}|${debounced}`;

  useEffect(() => {
    if (!path) return;
    waiting += 1;
    let open = true;
    const done = () => {
      if (open) waiting -= 1;
      open = false;
    };
    const ctl = new AbortController();
    get<T>(path, { signal: ctl.signal })
      .then((d) => {
        remember(path, d);
        setRes({ path, data: d, error: null });
      })
      .catch((e: unknown) => {
        if (ctl.signal.aborted) return;
        const msg = e instanceof ApiError || e instanceof Error ? e.message : String(e);
        setRes((r) => ({ path, data: r?.path === path ? r.data : undefined, error: msg }));
      })
      .finally(() => {
        done();
        if (!ctl.signal.aborted) setDoneFor(reqKey);
      });
    return () => {
      done();
      ctl.abort();
    };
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

/** Calls `reload` when the live line is back after a drop, or the page is looked at again after
 * AWAY_MS: what came in between was never received. */
export const AWAY_MS = 30_000;
export function useCatchUp(reload: () => void): void {
  const connected = useLive((s) => s.connected);
  const was = useRef(connected); // the first connection is not a drop
  const dropped = useRef(false);
  useEffect(() => {
    if (!connected) {
      dropped.current = was.current;
      return;
    }
    was.current = true;
    if (dropped.current) reload();
    dropped.current = false;
  }, [connected, reload]);
  useEffect(() => {
    let hidden = document.hidden ? Date.now() : 0;
    const look = () => {
      if (document.hidden) hidden = Date.now();
      else if (hidden && Date.now() - hidden > AWAY_MS) reload();
    };
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, [reload]);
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
