/** Sounds and vibration for order events (placed, changed, cancelled, filled, closed,
 * rejected, kill switch).
 *
 * They follow the live stream, so orders from the bot, Mattermost, TradingView and orders
 * placed on Delta's own app sound too, while TradeArena is open. Tones are made with Web
 * Audio (no files). Vibration works on Android; iPhones ignore it (no Vibration API).
 * Per device: Settings -> Alerts -> Sounds & vibration.
 */
import type { LiveEvent } from "./stream";

export type SoundKind =
  | "placed"
  | "modified"
  | "cancelled"
  | "filled"
  | "profit"
  | "loss"
  | "closed"
  | "rejected"
  | "kill"
  | "alert"
  | "urgent";

export const SOUND_LABELS: Record<SoundKind, string> = {
  placed: "Order placed",
  modified: "Order changed",
  cancelled: "Order cancelled",
  filled: "Order filled",
  profit: "Closed in profit",
  loss: "Closed at a loss",
  closed: "Position closed",
  rejected: "Order rejected / failed",
  kill: "Kill switch",
  alert: "Alert pop-up",
  urgent: "Critical alert pop-up",
};

/** Higher wins when several events arrive together (a bracket order is three orders). */
const PRIORITY: Record<SoundKind, number> = {
  kill: 9,
  urgent: 9,
  alert: 1,
  rejected: 8,
  loss: 7,
  profit: 7,
  closed: 6,
  filled: 5,
  placed: 4,
  cancelled: 3,
  modified: 2,
};

const VIBRATION: Record<SoundKind, number[]> = {
  placed: [35],
  modified: [20],
  cancelled: [20, 60, 20],
  filled: [60, 40, 60],
  profit: [80, 50, 80, 50, 120],
  loss: [250],
  closed: [80, 50, 80],
  rejected: [250, 80, 250],
  kill: [400, 100, 400, 100, 400],
  alert: [120, 80, 120],
  urgent: [300, 100, 300, 100, 300],
};

type Note = [freq: number, ms: number];
const TONES: Record<
  SoundKind,
  { wave: OscillatorType; notes: Note[]; gain: number }
> = {
  placed: {
    wave: "sine",
    notes: [
      [660, 70],
      [880, 90],
    ],
    gain: 0.25,
  },
  modified: { wave: "sine", notes: [[740, 60]], gain: 0.2 },
  cancelled: {
    wave: "sine",
    notes: [
      [600, 80],
      [400, 110],
    ],
    gain: 0.2,
  },
  filled: {
    wave: "triangle",
    notes: [
      [523, 80],
      [659, 80],
      [784, 140],
    ],
    gain: 0.3,
  },
  profit: {
    wave: "triangle",
    notes: [
      [659, 90],
      [784, 90],
      [1047, 200],
    ],
    gain: 0.3,
  },
  loss: {
    wave: "triangle",
    notes: [
      [440, 140],
      [330, 240],
    ],
    gain: 0.3,
  },
  closed: {
    wave: "triangle",
    notes: [
      [784, 90],
      [659, 160],
    ],
    gain: 0.3,
  },
  rejected: {
    wave: "square",
    notes: [
      [180, 160],
      [0, 60],
      [180, 160],
    ],
    gain: 0.12,
  },
  alert: {
    wave: "sine",
    notes: [
      [880, 110],
      [1175, 160],
    ],
    gain: 0.3,
  },
  urgent: {
    wave: "triangle",
    notes: [
      [988, 140],
      [0, 60],
      [988, 140],
      [0, 60],
      [1319, 260],
    ],
    gain: 0.35,
  },
  kill: {
    wave: "square",
    notes: [
      [880, 150],
      [0, 80],
      [880, 150],
      [0, 80],
      [880, 150],
    ],
    gain: 0.12,
  },
};

/** Which alerts pop up in the app (with a sound / vibration): critical only, important and
 * critical (default), or every alert. */
export type PopupLevel = "critical" | "important" | "all";

export interface SoundPrefs {
  sound: boolean;
  vibrate: boolean;
  popups?: PopupLevel; // default "important"
}
const KEY = "ta.sounds";

export function loadPrefs(): SoundPrefs {
  try {
    const p = JSON.parse(
      localStorage.getItem(KEY) ?? "{}",
    ) as Partial<SoundPrefs>;
    const popups: PopupLevel =
      p.popups === "critical" || p.popups === "all" ? p.popups : "important";
    return { sound: p.sound ?? true, vibrate: p.vibrate ?? true, popups };
  } catch {
    return { sound: true, vibrate: true, popups: "important" };
  }
}

export function savePrefs(p: SoundPrefs): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(p));
  } catch {
    /* storage blocked: the choice lasts for this visit */
  }
}

const num = (v: unknown): number => {
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
};

/** Last known position per symbol: size, and the side / entry of the last open position. */
export interface PosMemo {
  size: number;
  side: number; // +1 long, -1 short, 0 unknown
  entry: number;
}

/** Which sound a live event makes (null: none). `pos` remembers positions so a close can be
 * told apart from an open, and in profit from at a loss. Pure apart from `pos` (tests). */
export function classify(
  e: LiveEvent,
  pos: Map<string, PosMemo>,
): SoundKind | null {
  const d = e.data;
  const sym = String(d.symbol ?? "");
  switch (e.stream) {
    case "acct.orders": {
      const action = String(d.action ?? "");
      const state = String(d.state ?? "");
      if (action === "create") return "placed";
      if (action === "delete")
        return state === "cancelled" ? "cancelled" : null; // filled: the fill sounds
      if (action === "update")
        return state === "open" || state === "pending" ? "modified" : null;
      return null;
    }
    case "acct.fills": {
      const p = pos.get(sym);
      if (
        d.position_after === undefined ||
        d.position_after === null ||
        num(d.position_after) !== 0
      )
        return "filled";
      if (!p || !p.side || !p.entry) return "closed";
      const diff = (num(d.price) - p.entry) * p.side;
      return diff > 0 ? "profit" : diff < 0 ? "loss" : "closed";
    }
    case "acct.positions": {
      const size = num(d.size);
      const prev = pos.get(sym);
      const entry = num(d.entry_price);
      pos.set(sym, {
        size,
        side: size !== 0 ? Math.sign(size) : (prev?.side ?? 0),
        entry: size !== 0 && entry ? entry : (prev?.entry ?? 0),
      });
      // opens and resizes: the fill sounds; a close without a fill event still sounds
      return prev && prev.size !== 0 && size === 0 ? "closed" : null;
    }
    case "snapshot": {
      // positions open when the app (re)connects
      for (const r of (d.positions as Record<string, unknown>[] | undefined) ??
        []) {
        const size = num(r.size);
        pos.set(String(r.symbol), {
          size,
          side: Math.sign(size),
          entry: num(r.entry_price),
        });
      }
      return null;
    }
    case "trade.outcomes": {
      const status = String(d.status ?? "");
      return status === "rejected" || status === "failed" ? "rejected" : null;
    }
    case "alerts":
      return e.kind === "kill.manual" || e.kind === "kill.auto" ? "kill" : null;
    default:
      return null;
  }
}

/** The one sound to play for a burst of events. */
export function strongest(kinds: SoundKind[]): SoundKind | null {
  let best: SoundKind | null = null;
  for (const k of kinds) if (!best || PRIORITY[k] > PRIORITY[best]) best = k;
  return best;
}

let ctx: AudioContext | null = null;
function audio(): AudioContext | null {
  if (typeof window === "undefined" || !("AudioContext" in window)) return null;
  ctx ??= new AudioContext();
  return ctx;
}

/** Browsers start audio muted until the person taps once: unlock on the first tap. */
export function unlockOnFirstTap(): void {
  const unlock = () => {
    void audio()?.resume();
    window.removeEventListener("pointerdown", unlock);
  };
  window.addEventListener("pointerdown", unlock);
}

export function play(kind: SoundKind, prefs: SoundPrefs = loadPrefs()): void {
  if (
    prefs.vibrate &&
    typeof navigator !== "undefined" &&
    "vibrate" in navigator
  ) {
    navigator.vibrate(VIBRATION[kind]);
  }
  if (!prefs.sound) return;
  const ac = audio();
  if (!ac) return;
  if (ac.state === "suspended") void ac.resume();
  const tone = TONES[kind];
  let t = ac.currentTime + 0.01;
  for (const [freq, ms] of tone.notes) {
    const dur = ms / 1000;
    if (freq > 0) {
      const osc = ac.createOscillator();
      const g = ac.createGain();
      osc.type = tone.wave;
      osc.frequency.value = freq;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(tone.gain, t + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      osc.connect(g).connect(ac.destination);
      osc.start(t);
      osc.stop(t + dur + 0.02);
    }
    t += dur;
  }
}

/** Listen to the live stream: events within 300 ms make one sound (the strongest). */
export function soundsFor(
  onEvent: (cb: (e: LiveEvent) => void) => () => void,
): () => void {
  const pos = new Map<string, PosMemo>();
  let pending: SoundKind[] = [];
  let timer: ReturnType<typeof setTimeout> | null = null;
  const off = onEvent((e) => {
    const k = classify(e, pos);
    if (!k) return;
    pending.push(k);
    timer ??= setTimeout(() => {
      const best = strongest(pending);
      pending = [];
      timer = null;
      if (best) play(best);
    }, 300);
  });
  unlockOnFirstTap();
  return () => {
    off();
    if (timer) clearTimeout(timer);
  };
}
