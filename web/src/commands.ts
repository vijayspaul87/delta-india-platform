import { BASE, navigate } from "./router";
import { canSpeak, speak } from "./voice";

// Jarvis screen commands: "open BTC 7 minute chart full screen with trendlines",
// "go to positions". Read in the browser (no AI, instant), before a question goes to Jarvis.
// Only clear commands match: a verb (open / show / bring / go to ...) and a target (a chart,
// a timeframe or a page). Questions ("why no BTC trades today?") are never commands.

export type Overlays = { trend?: boolean; zones?: boolean; va?: boolean; ob?: boolean };

export type Command =
  | {
      kind: "chart";
      symbol: string;
      res: string | null;
      full: boolean;
      overlays: Overlays;
      /** Jarvis draws its own trend lines (saved drawings) */
      draw: boolean;
      say: string;
    }
  | { kind: "page"; path: string; say: string };

/** The chart page's own switches (Charts.tsx), set before the chart opens. */
export const OVERLAY_KEYS: Record<keyof Overlays, string> = {
  trend: "ta.chart.trendlines",
  zones: "ta.chart.zones",
  va: "ta.chart.va",
  ob: "ta.chart.ob",
};

const RESOLUTIONS = ["1m", "3m", "5m", "7m", "10m", "15m", "30m", "1h", "2h", "4h", "1d"];

const SYMBOLS: [RegExp, string][] = [
  [/\b(btc|bitcoin|btcusd|bit coin)\b/, "BTCUSD"],
  [/\b(gold|xau|xaut|xautusd|xauusd)\b/, "XAUTUSD"],
];

const PAGES: [RegExp, string, string][] = [
  [/\b(dashboard|home)\b/, "/", "dashboard"],
  [/\bpositions?\b/, "/positions", "positions"],
  [/\borders?\b/, "/orders", "orders"],
  [/\bnews\b/, "/news", "news"],
  [/\bhistory\b/, "/history", "history"],
  [/\bjournal\b/, "/journal", "journal"],
  [/\bstrateg(y|ies)\b/, "/strategies", "strategies"],
  [/\bmulti ?charts?\b/, "/multichart", "multi chart"],
  [/\brisk\b/, "/risk", "risk"],
  [/\bsettings\b/, "/settings", "settings"],
  [/\b(bot|autopilot)\b/, "/bot", "bot"],
];

const VERB = /\b(open|show|bring|display|pull up|go to|goto|take me to|switch to|load|plot|draw|put|navigate to)\b/;
const QUESTION = /^(why|what|how|when|where|who|should|is|are|can|could|would|do|does|did|will|explain|tell)\b/;

const NUM: Record<string, number> = {
  one: 1, a: 1, an: 1, two: 2, three: 3, four: 4, five: 5, seven: 7, ten: 10, fifteen: 15, thirty: 30,
};

/** "7 minute", "7 mins", "7m", "seven minute", "1 hour", "4h", "daily" -> "7m" / "1h" / "1d". */
export function timeframeOf(t: string): string | null {
  if (/\b(daily|1 ?day|one day|1d)\b/.test(t)) return "1d";
  const m = t.match(
    /\b(\d{1,2}|one|a|an|two|three|four|five|seven|ten|fifteen|thirty)[ -]?(m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b/,
  );
  if (!m) return null;
  const n = /^\d+$/.test(m[1]!) ? Number(m[1]) : (NUM[m[1]!] ?? 0);
  const res = `${n}${m[2]!.startsWith("h") ? "h" : "m"}`;
  return RESOLUTIONS.includes(res) ? res : null;
}

function wants(t: string, word: RegExp): boolean | undefined {
  if (!word.test(t)) return undefined;
  const hide = new RegExp(`\\b(hide|remove|without|no|turn off|switch off)\\b[\\w\\s]{0,12}${word.source}`);
  return !hide.test(t);
}

/** A screen command in what was typed or said, or null for a question for Jarvis. */
export function parseCommand(raw: string): Command | null {
  const t = raw
    .toLowerCase()
    .replace(/[.,!?।"“”]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^(jarvis|please|hey|ok|okay)\s+/, "")
    .replace(/^(please|can you|could you)\s+/, "");
  if (!t || t.split(" ").length > 16) return null;
  if (QUESTION.test(t) || !VERB.test(t)) return null;

  const res = timeframeOf(t);
  const full = /\b(full ?screen|maximi[sz]e|big chart)\b|\bfull\b(?=(?: \S+){0,3} (?:chart|graph)\b)/.test(t);
  const overlays: Overlays = {};
  const trend = wants(t, /(trend ?lines?|auto ?trend|trend)/);
  const zones = wants(t, /(zones?|supply|demand)/);
  const va = wants(t, /(value area|vah|poc)/);
  const ob = wants(t, /(order ?blocks?|ob signals?)/);
  // "plot / draw trendlines": Jarvis draws its own lines (kept as drawings); "show trendlines"
  // or "auto trend": the chart's automatic lines
  const draw = !!trend && /\b(plot|draw|put)\b/.test(t) && !/auto ?trend/.test(t);
  if (trend !== undefined && !draw) overlays.trend = trend;
  if (zones !== undefined) overlays.zones = zones;
  if (va !== undefined) overlays.va = va;
  if (ob !== undefined) overlays.ob = ob;
  const symbol = SYMBOLS.find(([re]) => re.test(t))?.[1] ?? null;
  const chartWord = /\b(chart|charts|graph|candles?)\b/.test(t) && !/\bmulti ?charts?\b/.test(t);

  if (chartWord || res || full || draw || Object.keys(overlays).length > 0) {
    const sym = symbol ?? "BTCUSD";
    const name = sym === "XAUTUSD" ? "gold" : "BTC";
    const bits = [
      `Opening the ${name}${res ? ` ${res}` : ""} chart${full ? " full screen" : ""}`,
      ...(draw ? ["drawing trendlines"] : []),
      ...Object.entries(overlays).map(
        ([k, on]) => `${on ? "with" : "without"} ${{ trend: "trendlines", zones: "zones", va: "value area", ob: "order blocks" }[k]}`,
      ),
    ];
    return { kind: "chart", symbol: sym, res, full, overlays, draw, say: bits.join(", ") };
  }
  const page = PAGES.find(([re]) => re.test(t));
  if (page) return { kind: "page", path: page[1], say: `Opening ${page[2]}` };
  return null;
}

/** Where a chart command goes: the Trade screen, or the chart's own full-screen page. */
export function chartPath(c: { symbol: string; res: string | null; full: boolean }): string {
  const sym = encodeURIComponent(c.symbol);
  const q = c.res ? `?res=${encodeURIComponent(c.res)}` : "";
  return c.full ? `/chart/${sym}${q}` : `/trade/${sym}${q}`;
}

/** Turn the chart switches on / off the way the command asked (the chart reads them on open). */
export function applyOverlays(o: Overlays, store: Pick<Storage, "setItem"> = localStorage): void {
  for (const [k, on] of Object.entries(o) as [keyof Overlays, boolean][]) {
    try {
      store.setItem(OVERLAY_KEYS[k], on ? "1" : "0");
    } catch {
      /* storage blocked */
    }
  }
}

// ---- handing a command to the chart: it may be open already (the event) or about to open
// (it reads the stored command when it starts). Whichever chart of that symbol takes it first
// uses it up.
export const CHART_CMD_KEY = "ta.chart.cmd";
export const CHART_CMD_EVENT = "ta:chart-cmd";
const CMD_TTL_MS = 20_000;

export type ChartCmd = { symbol: string; res: string | null; overlays: Overlays; draw: boolean; at: number };

export function sendChartCommand(
  c: { symbol: string; res: string | null; overlays: Overlays; draw: boolean },
  now = Date.now(),
): void {
  try {
    const cmd: ChartCmd = { symbol: c.symbol, res: c.res, overlays: c.overlays, draw: c.draw, at: now };
    localStorage.setItem(CHART_CMD_KEY, JSON.stringify(cmd));
  } catch {
    /* storage blocked */
  }
  if (typeof window !== "undefined") window.dispatchEvent(new Event(CHART_CMD_EVENT));
}

/** The waiting command for this chart's symbol (used up), or null. */
export function takeChartCommand(
  symbol: string,
  now = Date.now(),
  store: Pick<Storage, "getItem" | "removeItem"> = localStorage,
): ChartCmd | null {
  try {
    const raw = store.getItem(CHART_CMD_KEY);
    if (!raw) return null;
    const c = JSON.parse(raw) as ChartCmd;
    if (now - c.at > CMD_TTL_MS) {
      store.removeItem(CHART_CMD_KEY);
      return null;
    }
    if (c.symbol !== symbol) return null;
    store.removeItem(CHART_CMD_KEY);
    return c;
  } catch {
    return null;
  }
}

/** Do a screen command: hand chart settings to the chart, say "Opening …" (when asked by
 * voice and reading aloud is on), and open the page. The full-screen chart is its own page (a
 * reload): it opens once "Opening …" has been said. */
export function runCommand(
  c: Command,
  opts: { speakIt: boolean; lang: string; onBlocked?: () => void },
): void {
  if (c.kind === "chart") sendChartCommand(c);
  const to = c.kind === "chart" ? chartPath(c) : c.path;
  const full = c.kind === "chart" && c.full;
  let gone = false;
  const go = () => {
    if (gone) return;
    gone = true;
    if (full) window.location.assign(BASE + to);
    else if (window.location.pathname + window.location.search !== BASE + to) navigate(to);
  };
  const talk = opts.speakIt && canSpeak();
  if (talk && full) {
    speak(c.say, { lang: opts.lang, onEnd: go, onBlocked: opts.onBlocked });
    setTimeout(go, 3000);
    return;
  }
  if (talk) speak(c.say, { lang: opts.lang, onBlocked: opts.onBlocked });
  go();
}
