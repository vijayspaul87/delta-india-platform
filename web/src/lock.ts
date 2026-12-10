// Idle lock: after `idleMin` minutes without interaction (or that long in the background) the
// app hides everything and asks for a passkey or code to unlock (PLAN.md section 7,
// "biometric/passkey unlock"). Unlocking is a real server-side step-up, not a local check.
import { useCallback, useEffect, useRef, useState } from "react";

const EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"] as const;

export function shouldLock(lastActive: number, now: number, idleMin: number): boolean {
  return now - lastActive >= idleMin * 60_000;
}

export function useIdleLock(enabled: boolean, idleMin: number) {
  const [locked, setLocked] = useState(false);
  const last = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    last.current = Date.now();
    const touch = () => {
      last.current = Date.now();
    };
    const check = () => {
      if (shouldLock(last.current, Date.now(), idleMin)) setLocked(true);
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
