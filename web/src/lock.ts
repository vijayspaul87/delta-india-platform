// Idle lock: after `idleMin` minutes without interaction (or that long in the background) the
// app hides everything and asks for a passkey or code to unlock (PLAN.md section 7,
// "biometric/passkey unlock"). Unlocking is a real server-side step-up, not a local check.
// The app's open tabs share the last interaction: using one keeps the others unlocked.
import { useCallback, useEffect, useRef, useState } from "react";

const EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"] as const;

const SEEN_KEY = "ta.active";
const SHARE_MS = 5_000; // write it for the other tabs at most this often

/** The newest interaction in any tab: this one's, or what another wrote (never in the future). */
export function lastSeen(own: number, shared: string | null, now: number): number {
  const v = Number(shared);
  return Number.isFinite(v) && v <= now ? Math.max(own, v) : own;
}

function readShared(): string | null {
  try {
    return localStorage.getItem(SEEN_KEY);
  } catch {
    return null;
  }
}

function share(now: number) {
  try {
    localStorage.setItem(SEEN_KEY, String(now));
  } catch {
    /* storage blocked: each tab counts for itself */
  }
}

export function shouldLock(lastActive: number, now: number, idleMin: number): boolean {
  return now - lastActive >= idleMin * 60_000;
}

export function useIdleLock(enabled: boolean, idleMin: number) {
  const [locked, setLocked] = useState(false);
  const last = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    last.current = Date.now();
    let shared = 0;
    const touch = () => {
      last.current = Date.now();
      if (last.current - shared < SHARE_MS) return;
      shared = last.current;
      share(shared);
    };
    const check = () => {
      if (shouldLock(lastSeen(last.current, readShared(), Date.now()), Date.now(), idleMin)) setLocked(true);
    };
    const onVis = () => (document.visibilityState === "visible" ? check() : undefined);
    EVENTS.forEach((e) => window.addEventListener(e, touch, { passive: true }));
    document.addEventListener("visibilitychange", onVis);
    const id = setInterval(check, 15_000);
    return () => {
      EVENTS.forEach((e) => window.removeEventListener(e, touch));
      document.removeEventListener("visibilitychange", onVis);
      clearInterval(id);
    };
  }, [enabled, idleMin]);

  const unlock = useCallback(() => {
    last.current = Date.now();
    setLocked(false);
  }, []);
  return { locked, unlock };
}
