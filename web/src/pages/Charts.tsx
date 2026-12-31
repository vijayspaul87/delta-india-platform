import { LabelSlots, onChart, thinLabels } from "../indicator/labels";
import {
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type TickMarkType,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  get,
  patch,
  qs,
  type AppConfig,
  type IntentResult,
  type Candle,
  type Fill,
  type Order,
  type Position,
  type Product,
  type Quote,
  type Dec,
} from "../api";
import { baseResolution, bucketStart, mergeBase, RES_MIN } from "../chartTime";
import { trendWords, type Way } from "../trendBox";
import { NOISE, setOne, startOne } from "../oneSignal";
import { IndicatorPanel } from "../components/IndicatorPanel";
import { BandsPrimitive, bandFor } from "../indicator/bands";
import {
  chartColors,
  getTheme,
  useTheme,
  isLight,
  THEMES,
  setTheme,
  type Theme,
} from "../theme";
import { setDockChart } from "../components/Dock";
import { TEXT_SIZES, setTextSize, textScale, useTextSize } from "../textSize";
import {
  DRAW_COLORS,
  DrawingsPrimitive,
  loadDrawings,
  saveDrawings,
  type Anchor,
  type Drawing,
  type Tool,
} from "../indicator/drawings";
import {
  RSI_COLORS,
  RSI_HIGH,
  RSI_LOW,
  RsiZonesPrimitive,
  rsiState,
  rsiZone,
} from "../indicator/rsiZones";
import {
  TradeLinesPrimitive,
  tradeOverlay,
  type ChartTrade,
} from "../indicator/trades";
import {
  EMAS,
  MACD_COLORS,
  RSI_LEN,
  macd,
  ema,
  loadStudies,
  rsi,
  saveStudies,
  type StudyPrefs,
} from "../indicator/studies";
import { bigMarkers, wallLines, type BigFlow } from "../bigflow";
import { obLines, obMarkers, type ObSignals } from "../obSignals";
import { strongLines, strongMarkers, type StrongBoard } from "../strongSignals";
import { TradeBoxPrimitive } from "../indicator/tradeBox";
import { BOX_GREEN, BOX_RED, boxShape, headline, secondChance, type TradeBox } from "../tradeBox";
import { confirmLine, confirmMarkers, type ConfirmBoard } from "../confirmTest";
import { ConfirmSettings } from "../components/ConfirmSettings";
import {
  patternDrawings,
  patternLines,
  patternMarkers,
  patternNote,
  pickPatterns,
  type PatternBoard,
} from "../patterns";
import {
  SMC_GUIDE,
  smcLines,
  smcMarkers,
  smcMinutes,
  type SmcData,
} from "../smc";
import { crosshairLabel, tickLabel } from "../axisTime";
import {
  autoTrendLines,
  forTone,
  jarvisLinesNote,
  jarvisTrendLines,
  JV_PREFIX,
} from "../indicator/trendlines";
import { CHART_CMD_EVENT, takeChartCommand } from "../commands";
import { Card, Dropdown, ErrorText } from "../components/ui";
import { decimalsOf, num, pct, price } from "../format";
import { KillSwitch } from "../components/KillSwitch";
import { useCatchUp, useMark, useQuery } from "../hooks";
import { Clock } from "../components/Clock";
import { DockSlot } from "../components/DockSlot";
import { ChartOrderCard, PositionPnl, TodayPnl } from "../components/ChartOrderCard";
import { useIsPhone } from "./QuickTrade";
import { collectLevels, type Level } from "../levels";
import { ChartRail, RailFly } from "../components/ChartRail";
import { WindowBrand } from "../components/Logo";
import {
  cleanSettings,
  computeBayes,
  STRATEGY_NAME,
  upDown,
  type BayesBar,
  warmupBars,
  type BayesResult,
  type BayesSettings,
} from "../indicator/bayes";
import { BASE, Link, navigate } from "../router";
import {
  lineAt,
  orderLines,
  roundToTick,
  type LineSpec,
  type OrderWithBracket,
} from "../orderLines";
import { toast } from "../components/ui";
import { AiSpend } from "../components/AiSpend";
import { live } from "../stream";

const LIMIT = 3000; // the indicator needs ~1500 bars of history before it matches TradingView

export function toBar(c: Candle) {
  return {
    time: c.time as UTCTimestamp,
    open: Number(c.open),
    high: Number(c.high),
    low: Number(c.low),
    close: Number(c.close),
  };
}

const TOOL_LABEL: Record<Tool, string> = {
  cursor: "Select",
  trend: "Trend line",
  hline: "Horizontal line",
  box: "Box",
  frvp: "Volume profile (FRVP)",
};
const TOOL_GLYPH: Record<Tool, string> = {
  cursor: "↖",
  trend: "╱",
  hline: "—",
  box: "▭",
  frvp: "▤",
};

const VA_KEY = "ta.chart.va";
const STRONG_KEY = "ta.chart.strong"; // STRONG and calm-month signals
const BOX_KEY = "ta.chart.box"; // the running STRONG / PROBABLE trade as a green and red box
const MACD_KEY = "ta.chart.macd"; // the MACD pane; a multi-chart panel (small) keeps its own choice
const MACD_PANEL_KEY = "ta.chart.macd.panel";
const PAT_KEY = "ta.chart.patterns"; // reversal patterns on the chart's own timeframe
const OB_KEY = "ta.chart.ob";
const SMC_KEY = "ta.chart.smc"; // smart money concepts on the chart's own timeframe
const BIG_KEY = "ta.chart.big"; // big buyers / sellers: order book walls and big trades
const LIVE_FRVP_KEY = "ta.chart.livefrvp";
const TL_KEY = "ta.chart.trendlines";
const ZONES_KEY = "ta.chart.zones"; // supply / demand order-block zones
const CTL_KEY = "ta.chart.ctlOpen"; // full screen: the left controls column pinned open
const CTL_PANEL_KEY = "ta.chart.ctlOpen.panel"; // the same in multi-chart panels
const SIG_KEY = "ta.chart.signals"; // the indicator's TP / L / S markers
const DRAWN_KEY = "ta.chart.drawings"; // your own saved drawings
/** ▲ up / ▼ down in colour, for the trend box. */
function WayText({ way }: { way: Way | null }) {
  if (way === null) return <span className="muted">too few candles</span>;
  if (way === "mixed") return <span className="muted">mixed</span>;
  return <b className={way === "up" ? "pos" : "neg"}>{way === "up" ? "▲ up" : "▼ down"}</b>;
}

const TABLE_KEY = "ta.chart.table";
const LABELS_KEY = "ta.chart.labels"; // text tags on the axis and the drawings // the indicator's MA table (the probability line stays)
/** Candles last loaded per request (symbol, timeframe), newest last: up to 12. */
const CANDLE_CACHE = new Map<string, Candle[]>();
const VIEW_BARS = 150; // candles in view when a chart opens and after "Fit"
const WIDE_BARS = 250; // zoomed out past this: markers without their text
const OB_MINUTES = 7;
/** A per-device chart switch; on until turned off (so a new phone shows the same). */
function loadFlag(key: string, dflt = true): boolean {
  try {
    const v = localStorage.getItem(key);
    return v === null ? dflt : v === "1";
  } catch {
    return dflt;
  }
}
function saveFlag(key: string, on: boolean): void {
  try {
    localStorage.setItem(key, on ? "1" : "0");
  } catch {
    /* storage blocked */
  }
}

/** The live FRVP: previous UTC day's high -> today's low, worked out from the candles. */
function liveFrvpDrawing(id: string, color: string): Drawing {
  return {
    id,
    kind: "frvp",
    auto: "pdh-tdl",
    a: { t: 0, p: 0 }, // worked out live from the candles (DrawingsPrimitive.resolve)
    b: { t: 0, p: 0 },
    color,
  };
}

const isLive = (d: Drawing) => d.kind === "frvp" && d.auto === "pdh-tdl";

/** Saved drawings; the first time (per symbol), older fixed FRVP drawings are removed: the
 * live FRVP replaces them (two profiles on one chart were hard to read). */
function loadDrawingsOnce(symbol: string): Drawing[] {
  const items = loadDrawings(symbol);
  try {
    const k = `ta.draw.frvp-cleaned.${symbol}`;
    if (localStorage.getItem(k)) return items;
    localStorage.setItem(k, "1");
    const keep = items.filter((d) => d.kind !== "frvp" || isLive(d));
    if (keep.length !== items.length) saveDrawings(symbol, keep);
    return keep;
  } catch {
    return items;
  }
}

/** The latest candles in view, latest at the right with a little room: about 7 px a candle
 * (up to VIEW_BARS on a computer, ~55 on a phone), so the bodies stay readable on every
 * screen and timeframe. */
export function recentBars(width: number): number {
  return width > 0
    ? Math.round(Math.min(VIEW_BARS, Math.max(40, width / 7)))
    : VIEW_BARS;
}
/** "EMA 150", or "150" on a phone (the label sits over the candles by the price scale). */
/** Short axis names where a chart is narrow: a phone, or a multi-chart panel. */
/** The price and time axis: smaller on a phone, so the scale leaves the candles room. */
const axisFont = (scale: number) => Math.round((window.matchMedia("(max-width: 700px)").matches ? 10 : 12) * scale);
const shortNames = (rail: boolean) =>
  rail || (typeof window !== "undefined" && window.matchMedia("(max-width: 700px)").matches);
const emaTitle = (len: number, short: boolean) => (short ? String(len) : `EMA ${len}`);
function showRecent(c: IChartApi | null, n: number): void {
  if (!c || n === 0) return;
  const k = recentBars(c.timeScale().width());
  c.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - k), to: n + 3 });
}

/** What each "Show:" chip draws and what to do with it: on hover, and as a note when it is
 * switched on. */
export const LAYER_NOTE: Record<string, string> = {
  "One signal":
    "Only the running STRONG or PROBABLE trade: one arrow, its entry, stop and target, and the same answer in the box at the top. Your trades and drawings stay. Switched off: the layers you had before come back. A layer can also be added on its own.",
  Trades:
    "Your trades: arrow = entry (L long / S short, size), dashed line to the exit, bold result (green win, red loss).",
  Signals:
    "The Bayesian indicator's markers: L / S = its long / short signals, TP = take profit. Context, not orders.",
  Ideas:
    "OB ideas (7m): green ▲ BUY / red ▼ SELL = every strategy rule met, with entry, stop and 2R / 4R lines. Grey ● = a zone rejection the strategy skipped (reason shown). Blue REVERSAL = a 30m trend change. ★ BUY / SELL (6/8…) = the chart's indicators agree (30m checklist). Amber POC BUY / SELL = with the 4h trend, a pullback to the FRVP 1 POC rejected. Ideas only: your call, your risk.",
  Strong:
    "The STRONG alerts: the 4h and the 1h trend agree. ⚡ arrow = STRONG alerts; 💎 square = the same idea in a calm month (the last 28 days quieter than usual), its own paper bot. Each says BUY or SELL with the entry; ● EXIT = where it ended and its result in R; grey ● WAIT = held back (often: the 1h does not agree yet). Lines for the one running: entry, stop, and from where the stop follows the price (there is no target). Being tested on paper, not proven.",
  "Trade box":
    "The newest STRONG or PROBABLE alert that is still running, as on the Mattermost picture: green = what it can make, red = what it can lose, with entry, stop and target in price and points (before fees). STRONG has no target: green goes up to where the stop starts to follow, and the trade runs until the stop is hit. The box goes away when the trade is over. Ideas, not proven; you place every order.",
  Patterns:
    "Major reversal shapes on this timeframe: double / triple top and bottom (M / W), head & shoulders, wedges. Red = points down, green = points up, grey = failed. forming? = not complete until a candle closes through the dashed line. The brackets say what this shape made on average before, after fees (R = the risk to its stop). Information, not a signal: over years of prices these shapes did no better than random entries. Use them with the 4h and 1h trend.",
  MACD:
    "MACD 12 / 26 / 9 under the RSI, like CM_Ult_MacD on TradingView. Thick line green = over its yellow signal line (momentum up), red = under it. Dot = they crossed on a closed candle. Bars = the distance between them: light blue growing, dark blue shrinking, red falling, brown recovering. Information, not a signal: over years of prices trading every cross lost after fees; on 5m to 15m the crosses were no better than random entries. Use it with the 4h and 1h trend.",
  Zones:
    "Supply (orange) and demand (blue) zones. Down trend → supply rejects price → SELL. Up trend → demand holds price → BUY. Closed through → the zone flips. All 8 cases: ? Guide.",
  "Value area":
    "Where price spent 70 % of the last 3 days (30m): the range the strategies trade in. Down trend: look for sells near VAH; up trend: buys near VAL. POC is the most visited price, a magnet.",
  FRVP: "Volume profile over the last big swing, found automatically (30m swings; a move retracing under 61.8 % is a pullback, so the profile stays on the bigger leg). Orange POC = most traded price (support / resistance); yellow = thin-volume gaps price tends to move through fast. Faded \"FRVP N (broken)\" = a dip or top price ran through in the last day (kept while price is within 1.5 %): its POC and gaps often act again on the way back.",
  "Auto trend":
    "Blue dashed: the 30m trend lines (from the 5-day high through the latest lower high = LH, from the 5-day low through the latest higher low = HL). Every timeframe draws its own: below 30m cyan minor lines too (e.g. LH 5m), above 30m its own blue lines (e.g. LH 4h). Down trend: sell near LH; up trend: buy near HL. A close through a line: the trend may be turning.",
  SMC: "Smart money on this timeframe: CHoCH ↑/↓ (purple) = structure changed side, BOS = it broke on; $ = a wick took the highs / lows and closed back; dotted teal / pink lines = open bullish / bearish fair value gaps; grey dotted = the range middle (buy in the discount half, sell in premium). Teal ▲ BUY / pink ▼ SELL (score /3) = price came back into a gap on the side of the structure: entry, stop and 2R lines, and Use in the order card. Only the newest marks carry words; older ones stay as bare marks. Ideas only: you confirm every order. Every word explained: ? Guide.",
  "Big orders":
    "Where the big players are. Solid lines = walls in the order book now: big resting limit orders (green buy wall below = support, red sell wall above = resistance), with their $ size and how long they have stood. Walls are intent: they can be pulled. Bubbles = big trades that filled (green under the bar = a big market buy, red over it = a big market sell), bigger bubble = bigger trade. A wall the price stalls at is real; one that vanishes as price nears was bait.",
  Drawings: "Your own lines, levels and boxes (Draw menu).",
  Table: "The Bayesian indicator's moving-average table.",
  Labels:
    "Text tags: VAH / POC / VAL and EMA names on the price axis, zone and trend-line names. Off: the lines stay, the text goes.",
};

/** What to do at a zone, by trend: [trend, zone, what price does, what it means, action]. */
export const ZONE_GUIDE: [string, string, string, string, string][] = [
  [
    "down",
    "supply",
    "tests it and is rejected (closes back below)",
    "the trend holds",
    "SELL ✅ (the best trade)",
  ],
  [
    "down",
    "supply",
    "closes through it (above)",
    "supply broken → now demand; the down trend may be turning",
    "no sell; wait: a retest from above that holds → BUY? (reversal, own risk)",
  ],
  [
    "down",
    "demand",
    "tests it and bounces (closes back above)",
    "a bounce against the trend",
    "no buy; wait to SELL the bounce at supply or the LH line",
  ],
  [
    "down",
    "demand",
    "closes through it (below)",
    "demand broken → now supply; the trend goes on",
    "SELL on a retest from below that is rejected",
  ],
  [
    "up",
    "demand",
    "tests it and holds (closes back above)",
    "the trend holds",
    "BUY ✅ (the best trade)",
  ],
  [
    "up",
    "demand",
    "closes through it (below)",
    "demand broken → now supply; the up trend may be turning",
    "no buy; wait: a retest from below that is rejected → SELL? (reversal, own risk)",
  ],
  [
    "up",
    "supply",
    "tests it and is rejected (closes back below)",
    "a pullback against the trend",
    "no sell; wait to BUY the dip at demand or the HL line",
  ],
  [
    "up",
    "supply",
    "closes through it (above)",
    "supply broken → now demand; the trend goes on",
    "BUY on a retest from above that holds",
  ],
];

/** Trend reversals (30m structure), as the alerts send them: [trend, what happens, means, do]. */
export const REVERSAL_GUIDE: [string, string, string, string][] = [
  [
    "down",
    "a 30m close above the last lower high",
    "the down trend may be turning up",
    "no new sells; wait for the retest (alert)",
  ],
  [
    "down",
    "the retest of that broken high holds",
    "reversal confirmed",
    "BUY idea ✅",
  ],
  [
    "down",
    "price closes back below the broken high",
    "a false break",
    "the down trend goes on: SELL (alert)",
  ],
  [
    "up",
    "a 30m close below the last higher low",
    "the up trend may be turning down",
    "no new buys; wait for the retest (alert)",
  ],
  [
    "up",
    "the retest of that broken low is rejected",
    "reversal confirmed",
    "SELL idea ✅",
  ],
  [
    "up",
    "price closes back above the broken low",
    "a false break",
    "the up trend goes on: BUY (alert)",
  ],
];

/** Switch a chart layer on / off and remember it on this device. */
function flag(key: string, set: (on: boolean) => void, on: boolean): void {
  set(on);
  saveFlag(key, on);
}

/** A fresh id for a drawing. */
function newDrawingId(): string {
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

/** The multi-chart in its own tab (the whole window). */
export const MULTI_TAB_URL = `${BASE}/multichart/full`;

/** The chart in its own tab: /app/chart/<symbol>?res=<timeframe>. */
export function chartTabUrl(symbol: string, res: string): string {
  return `${BASE}/chart/${encodeURIComponent(symbol)}?res=${encodeURIComponent(res)}`;
}

/**
 * The full-screen chart's top line (its own tab has no app menu): back to Trade on the left;
 * on the right the live price with its 24 h change / high / low, and the date and time.
 */
function FullStrip({
  sym,
  tick,
  pnl,
  timeframe,
  position,
  children,
}: {
  sym: string;
  tick?: Dec;
  /** the timeframe picker (1m, 5m, 1h, ...), while the chart's controls are hidden */
  timeframe?: ReactNode;
  /** the open position's live PnL, under the price (screens without the order card) */
  position?: ReactNode;
  /** today's PnL (wide screens), between "← Trade" and the price */
  pnl?: ReactNode;
  children?: ReactNode;
}) {
  const quote = useQuery<Quote>(`/market/quote/${encodeURIComponent(sym)}`, {
    pollMs: 5000,
  });
  const q = quote.data;
  const mark = useMark(sym) ?? num(q?.mark_price);
  const ch = num(q?.change_24h_pct);
  const dir = ch === null ? "" : ch < 0 ? "neg" : "pos";
  return (
    <div className="full-strip" data-testid="full-strip">
      <WindowBrand />
      {children}
      <Link
        className="button small full-back"
        to={`/trade/${encodeURIComponent(sym)}`}
        aria-label="Back to Trade"
      >
        ←<span className="full-back-text"> Trade</span>
      </Link>
      {timeframe}
      {pnl}
      <AiSpend />
      <span className="spacer" />
      <span className="full-sym">
        <span className="full-sym-long">{sym}</span>
        <span className="full-sym-short">{sym.replace(/USDT?$/, "")}</span>
      </span>
      <span className="full-quote">
        <span className={`full-price ${dir}`} data-testid="full-price">
          {price(mark ?? undefined, tick)}
        </span>
        {position}
      </span>
      <span className={`full-stat ${dir}`}>{pct(q?.change_24h_pct)}</span>
      <span className="full-stat full-extra muted">
        H {price(q?.high_24h, tick)} · L {price(q?.low_24h, tick)}
      </span>
      <DockSlot />
      <Clock />
      {/* always in reach: this tab has no app header */}
      <KillSwitch />
    </div>
  );
}

type OwnMode = "trades" | "fills" | "off";
const OWN_KEY = "ta.chart.own";
function loadOwnMode(): OwnMode {
  try {
    const v = localStorage.getItem(OWN_KEY);
    if (v === "trades" || v === "fills" || v === "off") return v;
  } catch {
    /* storage blocked */
  }
  return "trades";
}

/** Fill markers: all buys (or sells) on the same bar become one marker with the total size
 * and average price, so a burst of fills does not stack into an unreadable column. */
export function fillMarkers(
  fills: Fill[],
  minutes: number,
): SeriesMarker<Time>[] {
  const groups = new Map<
    string,
    { time: number; buy: boolean; size: number; cost: number; n: number }
  >();
  for (const f of fills) {
    const time = bucketStart(
      Math.floor(new Date(f.ts).getTime() / 1000),
      minutes,
    );
    const buy = f.side === "buy";
    const size = num(f.size) ?? 0;
    const key = `${time}|${buy}`;
    const g = groups.get(key) ?? { time, buy, size: 0, cost: 0, n: 0 };
    g.size += size;
    g.cost += size * (num(f.price) ?? 0);
    g.n += 1;
    groups.set(key, g);
  }
  return [...groups.values()]
    .sort((a, b) => a.time - b.time || Number(b.buy) - Number(a.buy))
    .map((g) => {
      const avg = g.size ? g.cost / g.size : 0;
      const text = `${g.buy ? "B" : "S"} ${g.size}@${Math.round(avg * 10) / 10}${g.n > 1 ? ` (${g.n} fills)` : ""}`;
      return {
        time: g.time as UTCTimestamp,
        position: g.buy ? "belowBar" : "aboveBar",
        color: g.buy ? "#3fb68b" : "#ff5353",
        shape: g.buy ? "arrowUp" : "arrowDown",
        text,
      } as SeriesMarker<Time>;
    });
}

/** Indicator marks, as the Pine script plots them. */
export function indicatorMarkers(
  bars: Candle[],
  r: BayesResult,
  s: BayesSettings,
): SeriesMarker<Time>[] {
  const out: SeriesMarker<Time>[] = [];
  bars.forEach((b, i) => {
    const time = b.time as UTCTimestamp;
    if (s.show_raw && r.rawLong[i])
      out.push({
        time,
        position: "belowBar",
        shape: "circle",
        color: "#0fac16",
        size: 0.4,
      });
    if (s.show_raw && r.rawShort[i])
      out.push({
        time,
        position: "aboveBar",
        shape: "circle",
        color: "#c51212",
        size: 0.4,
      });
    if (s.show_filtered && r.longEntry[i])
      out.push({
        time,
        position: "belowBar",
        shape: "arrowUp",
        color: "#0fac16",
        text: "LONG",
      });
    if (s.show_filtered && r.shortEntry[i])
      out.push({
        time,
        position: "aboveBar",
        shape: "arrowDown",
        color: "#c51212",
        text: "SHORT",
      });
    // TP holds on every bar of a stall: mark where it starts
    if (s.show_tp && r.tpLong[i] && !r.tpLong[i - 1])
      out.push({
        time,
        position: "aboveBar",
        shape: "square",
        color: "#ff5d00",
        text: "TP",
      });
    if (s.show_tp && r.tpShort[i] && !r.tpShort[i - 1])
      out.push({
        time,
        position: "belowBar",
        shape: "square",
        color: "#2157f3",
        text: "TP",
      });
  });
  return out;
}

/** Put live updates into the bar list: replace the bar with the same start, append newer. */
export function mergeBars(bars: Candle[], incoming: Candle[]): Candle[] {
  let out = bars;
  for (const c of incoming) {
    const last = out.at(-1);
    if (!last || c.time > last.time) out = [...out, c];
    else {
      let i = out.length - 1;
      while (i >= 0 && out[i]!.time !== c.time) i--;
      if (i >= 0) out = [...out.slice(0, i), c, ...out.slice(i + 1)];
    }
  }
  return out;
}

const toBayes = (bars: Candle[]): BayesBar[] =>
  bars.map((c) => ({
    time: c.time,
    open: Number(c.open),
    high: Number(c.high),
    low: Number(c.low),
    close: Number(c.close),
    volume: Number(c.volume ?? 0),
  }));

/** The indicator for `bars`, computed in a Web Worker (in the page itself where workers are
 * missing, e.g. tests). Returns the result together with the bars it belongs to. */
function useIndicator(
  bars: Candle[] | undefined,
  settings: BayesSettings,
  enabled: boolean,
  bg: string,
) {
  const [out, setOut] = useState<{
    bars: Candle[];
    settings: BayesSettings;
    result: BayesResult;
  } | null>(null);
  const worker = useRef<Worker | null>(null);
  const seq = useRef(0);
  useEffect(() => {
    if (typeof Worker === "undefined") return;
    const w = new Worker(new URL("../indicator/worker.ts", import.meta.url), {
      type: "module",
    });
    worker.current = w;
    return () => {
      w.terminate();
      worker.current = null;
    };
  }, []);
  useEffect(() => {
    if (!enabled || !bars?.length) return;
    const id = ++seq.current;
    const input = toBayes(bars);
    const w = worker.current;
    if (!w) {
      void Promise.resolve().then(() =>
        setOut({ bars, settings, result: computeBayes(input, settings, bg) }),
      );
      return;
    }
    const onMsg = (e: MessageEvent<{ id: number; result: BayesResult }>) => {
      if (e.data.id === id && id === seq.current)
        setOut({ bars, settings, result: e.data.result });
    };
    w.addEventListener("message", onMsg);
    w.postMessage({ id, bars: input, settings, bg });
    return () => w.removeEventListener("message", onMsg);
  }, [bars, settings, enabled, bg]);
  return enabled && out && bars && out.bars.length > 0 ? out : null;
}

type Move = { spec: LineSpec; line: IPriceLine; to: number };
/** Put a dragged order line back where the order is. */
const putBack = (m: Move) =>
  m.line.applyOptions({ price: m.spec.price, title: `${m.spec.title} ⇅` });

/** The chart. `embedded` (the Trade screen): no card title and no symbol picker of its own,
 * the screen around it chooses the symbol. */
export function Charts({
  cfg,
  symbol,
  embedded = false,
  standalone = false,
  initialRes,
  onSymbol,
  onRes,
  rail = false,
}: {
  cfg: AppConfig;
  symbol?: string;
  embedded?: boolean;
  /** the chart's own browser tab (/app/chart/<symbol>): the whole window, no app menu */
  standalone?: boolean;
  initialRes?: string;
  /** a picked symbol goes here (multi-chart panels) instead of the page address */
  onSymbol?: (symbol: string) => void;
  /** told the picked timeframe (multi-chart panels remember it) */
  onRes?: (res: string) => void;
  /** a multi-chart panel: the icon rail on the left instead of the control rows */
  rail?: boolean;
}) {
  const sym = symbol ?? cfg.symbols[0] ?? "BTCUSD";
  // "⤢ Full screen" opens the chart in its own browser tab (standalone)
  const full = standalone;
  const narrow = useIsPhone(1000);
  // full screen on a phone (upright or sideways): the controls start hidden (☰ shows them),
  // the chart gets the room
  const [bare, setBare] = useState(
    () =>
      standalone &&
      typeof window !== "undefined" &&
      (window.innerHeight < 600 || window.innerWidth < 700),
  );
  const [res, setResState] = useState(
    initialRes && cfg.resolutions.includes(initialRes)
      ? initialRes
      : cfg.resolutions.includes("7m")
        ? "7m"
        : (cfg.resolutions[0] ?? "1m"),
  );
  const setRes = (r: string) => {
    setResState(r);
    onRes?.(r);
    if (standalone) window.history.replaceState(null, "", chartTabUrl(sym, r));
  };
  // the chart's own tab switches symbol in place (a page reload rebooted the whole app)
  const pickTabSymbol = (s: string) =>
    navigate(`/chart/${encodeURIComponent(s)}?res=${encodeURIComponent(res)}`, true);
  const [mark, setMark] = useState(false);
  const [showInd, setShowInd] = useState(true);
  // value area (VAH / POC / VAL) and OB zones buy / sell ideas on 7m candles
  useState(() => startOne()); // before the switches below are read
  const [showVA, setShowVA] = useState(() => loadFlag(VA_KEY));
  const [showOB, setShowOB] = useState(() => loadFlag(OB_KEY));
  const [showStrong, setShowStrong] = useState(() => loadFlag(STRONG_KEY));
  const [showBox, setShowBox] = useState(() => loadFlag(BOX_KEY));
  const [showPat, setShowPat] = useState(() => loadFlag(PAT_KEY));
  const macdKey = rail ? MACD_PANEL_KEY : MACD_KEY;
  // on by default where there is room for one more pane
  const [showMacd, setShowMacd] = useState(() => loadFlag(macdKey, !shortNames(rail)));
  const [showSig, setShowSig] = useState(() => loadFlag(SIG_KEY, false));
  const [showSmc, setShowSmc] = useState(() => loadFlag(SMC_KEY, false));
  const [showBig, setShowBig] = useState(() => loadFlag(BIG_KEY, false));
  const [showZones, setShowZones] = useState(() => loadFlag(ZONES_KEY));
  const [showDrawn, setShowDrawn] = useState(() => loadFlag(DRAWN_KEY));
  const [showTable, setShowTable] = useState(() => loadFlag(TABLE_KEY, false));
  const [showLabels, setShowLabels] = useState(() => loadFlag(LABELS_KEY));
  const [guide, setGuide] = useState(false); // the zones cheat sheet
  // zoomed far out: markers keep their shapes but lose their text (it piles up)
  const [wide, setWide] = useState(false);
  const obq = useQuery<ObSignals>(
    showVA || showOB
      ? `/market/ob-signals${qs({ symbol: sym, minutes: OB_MINUTES, days: 5 })}`
      : null,
    { pollMs: 60_000 },
  );
  const strongq = useQuery<StrongBoard>(
    showStrong ? `/market/strong-signals${qs({ symbol: sym, days: 60 })}` : null,
    { pollMs: 60_000 },
  );
  const strongData =
    showStrong && strongq.data?.symbol === sym ? strongq.data : undefined;
  const boxq = useQuery<{ symbol: string; box: TradeBox | null }>(
    `/market/trade-box${qs({ symbol: sym })}`, // the line at the top needs it too
    { pollMs: 60_000 },
  );
  const confirmq = useQuery<ConfirmBoard>(`/market/confirm${qs({ symbol: sym })}`, { pollMs: 60_000 });
  const confirmData = confirmq.data?.symbol === sym ? confirmq.data : undefined;
  const running = boxq.data?.symbol === sym ? boxq.data.box : undefined;
  const boxData = (showBox && running) || null;
  const patq = useQuery<PatternBoard>(
    showPat ? `/market/patterns${qs({ symbol: sym, resolution: res })}` : null,
    { pollMs: 60_000 },
  );
  // an answer for the timeframe before this one is not drawn on it
  const patAll = useMemo(() => {
    const d = patq.data;
    return showPat && d?.symbol === sym && d.minutes === (RES_MIN[res] ?? 1)
      ? d.patterns
      : null;
  }, [showPat, patq.data, sym, res]);
  const pats = useMemo(() => pickPatterns(patAll ?? []), [patAll]);
  const patNote = patAll && patternNote(patAll, res);
  const smcM = smcMinutes(RES_MIN[res] ?? 1);
  const smcq = useQuery<SmcData>(
    showSmc && smcM
      ? `/market/smc${qs({ symbol: sym, minutes: smcM, days: smcM <= 15 ? 3 : smcM <= 60 ? 7 : 20 })}`
      : null,
    { pollMs: 60_000 },
  );
  const smcData =
    showSmc && smcq.data?.minutes === smcM ? smcq.data : undefined;
  const bigq = useQuery<BigFlow>(
    showBig ? `/market/bigflow${qs({ symbol: sym, hours: 24 })}` : null,
    { pollMs: 30_000 },
  );
  const bigData = showBig && bigq.data?.symbol === sym ? bigq.data : undefined;
  const [own, setOwnState] = useState<OwnMode>(loadOwnMode);
  const setOwn = (m: OwnMode) => {
    setOwnState(m);
    try {
      localStorage.setItem(OWN_KEY, m);
    } catch {
      /* storage blocked */
    }
  };
  const [studies, setStudiesState] = useState<StudyPrefs>(loadStudies);
  const setStudies = (p: StudyPrefs) => {
    setStudiesState(p);
    saveStudies(p);
  };
  const minutes = RES_MIN[res] ?? 1;
  const base =
    baseResolution(res, cfg.stored_resolutions ?? cfg.resolutions) ?? res;
  const products = useQuery<Product[]>("/market/products");
  const product = products.data?.find((p) => p.symbol === sym);
  const candlePath = `/market/candles${qs({ symbol: sym, resolution: res, mark, limit: LIMIT })}`;
  const candles = useQuery<Candle[]>(candlePath);
  useCatchUp(candles.reload); // the candles missed while the phone slept or the line was down
  // a timeframe seen before draws at once from memory while the fresh candles load
  const candleData = candles.data ?? CANDLE_CACHE.get(candlePath);
  useEffect(() => {
    if (!candles.data) return;
    CANDLE_CACHE.delete(candlePath);
    CANDLE_CACHE.set(candlePath, candles.data);
    for (const k of CANDLE_CACHE.keys())
      if (CANDLE_CACHE.size > 12) CANDLE_CACHE.delete(k);
  }, [candles.data, candlePath]);
  const fills = useQuery<Fill[]>(
    own === "fills" ? `/fills${qs({ symbol: sym, limit: 500 })}` : null,
    {
      topics: ["fills"],
    },
  );
  const trades = useQuery<ChartTrade[]>(
    own === "trades" ? `/journal${qs({ symbol: sym, limit: 200 })}` : null,
    {
      topics: ["fills"],
    },
  );
  const orders = useQuery<Order[]>("/orders/open", {
    topics: ["orders"],
    pollMs: 15_000, // as the Orders page: also when a live order event is missed
  });
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
  });

  // indicator settings: saved on the server as a strategy, edited here
  const strategies =
    useQuery<{ name: string; params: Record<string, unknown> }[]>(
      "/strategies",
    );
  const saved = useMemo(
    () =>
      cleanSettings(
        strategies.data?.find((x) => x.name === STRATEGY_NAME)?.params,
      ),
    [strategies.data],
  );
  const [edit, setEdit] = useState<{
    base: BayesSettings;
    value: BayesSettings;
  } | null>(null);
  const settings = edit && edit.base === saved ? edit.value : saved;

  // bars = REST candles plus live updates. Live ticks only move the last candle on the chart;
  // the bar list (and the indicator) is updated when a bar starts, or every 15 s at most.
  const [committed, setCommitted] = useState<{
    from: Candle[];
    bars: Candle[];
  } | null>(null);
  const bars =
    candleData && committed?.from === candleData ? committed.bars : candleData;
  const theme = useTheme();
  const colors = chartColors(theme);
  const ind = useIndicator(bars, settings, showInd, colors.bg);
  const view = ind ? ind.bars : bars; // what is drawn, aligned with the indicator's arrays
  const result = ind?.result ?? null;
  const lastRsi = useMemo(() => {
    if (!view?.length) return null;
    const v = rsi(view.map((b) => Number(b.close)));
    const x = v[v.length - 1];
    return x !== undefined && Number.isFinite(x) ? x : null;
  }, [view]);

  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const lines = useRef<IPriceLine[]>([]);
  const obPx = useRef<IPriceLine[]>([]);
  // order lines that can be dragged to modify the order, with their chart line
  const specLines = useRef<{ spec: LineSpec; line: IPriceLine }[]>([]);
  const [move, setMove] = useState<Move | null>(null);
  const [moving, setMoving] = useState(false);
  const [slots] = useState(() => new LabelSlots()); // the zones' and lines' names share the room
  const corner = useRef<HTMLDivElement>(null); // the trend box: no label goes under it
  const bands = useRef(new BandsPrimitive(slots));
  const tradeBox = useRef(new TradeBoxPrimitive(slots));
  const tradeLines = useRef(new TradeLinesPrimitive());
  const rsiZones = useRef(new RsiZonesPrimitive());
  const drawPrim = useRef(new DrawingsPrimitive(slots));

  // drawings: per symbol, saved in this browser
  const [tool, setTool] = useState<Tool>("cursor");
  const [drawColor, setDrawColor] = useState(DRAW_COLORS[0]!);
  const [drawState, setDrawState] = useState<{ sym: string; items: Drawing[] }>(
    () => ({
      sym,
      items: loadDrawingsOnce(sym),
    }),
  );
  const [liveFrvp, setLiveFrvp] = useState(() => loadFlag(LIVE_FRVP_KEY));
  const drawings = useMemo(() => {
    const items =
      drawState.sym === sym ? drawState.items : loadDrawingsOnce(sym);
    // the live FRVP is on by default: a chart that hasn't got it (a new device) shows it
    if (!liveFrvp) return items.filter((d) => !isLive(d)); // switched off: hidden
    return items.some(isLive)
      ? items
      : [...items, liveFrvpDrawing("live-frvp", DRAW_COLORS[0]!)];
  }, [drawState, sym, liveFrvp]);
  const setDrawings = (items: Drawing[]) => {
    setDrawState({ sym, items });
    saveDrawings(sym, items);
    // deleting the live FRVP turns it off on this device (it isn't added back)
    if (drawings.some(isLive) && !items.some(isLive)) {
      setLiveFrvp(false);
      saveFlag(LIVE_FRVP_KEY, false);
    }
  };
  const [selected, setSelected] = useState<string | null>(null);
  const [pending, setPending] = useState<Anchor | null>(null);
  const emaSeries = useRef<Map<number, ISeriesApi<"Line">>>(new Map());
  const rsiSeries = useRef<ISeriesApi<"Line"> | null>(null);
  const macdPane = useRef<{
    hist: ISeriesApi<"Histogram">;
    signal: ISeriesApi<"Line">;
    line: ISeriesApi<"Line">;
    dots: ISeriesMarkersPluginApi<Time>;
  } | null>(null);
  const loadedKey = useRef("");
  const latest = useRef<Candle[] | null>(null); // newest bars, including live ticks
  const drawnLast = useRef(0); // time of the last bar drawn with setData
  const lastCommit = useRef(0);

  // colours follow the light / dark theme
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    c.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: colors.bg },
        textColor: colors.text,
      },
      grid: {
        vertLines: { color: colors.grid },
        horzLines: { color: colors.grid },
      },
      timeScale: { borderColor: colors.border },
      rightPriceScale: { borderColor: colors.border },
    });
    series.current?.applyOptions({
      upColor: colors.up,
      downColor: colors.down,
      wickUpColor: colors.up,
      wickDownColor: colors.down,
    });
  }, [colors]);

  // the pop-out Explain / Ask button is about this chart (not from each multi-chart panel)
  useEffect(() => {
    if (onSymbol) return;
    setDockChart({ symbol: sym, res });
    return () => setDockChart(null);
  }, [onSymbol, sym, res]);

  // bigger text: the axis, and the names drawn on the chart
  const textSize = useTextSize();
  useEffect(() => {
    chart.current?.applyOptions({ layout: { fontSize: axisFont(textSize) } });
  }, [textSize]);

  // create the chart once
  useEffect(() => {
    if (!box.current) return;
    // a phone: smaller axis text and short labels, so the price scale leaves the candles room
    const short = shortNames(rail);
    slots.keepClear(() => {
      const a = corner.current?.getBoundingClientRect();
      const b = box.current?.getBoundingClientRect();
      return a && b ? [a.left - b.left, a.top - b.top, a.width, a.height] : [0, 0, 0, 0];
    });
    const c = createChart(box.current, {
      autoSize: true,
      layout: {
        fontSize: axisFont(textScale()),
        background: {
          type: ColorType.Solid,
          color: chartColors(getTheme()).bg,
        },
        textColor: chartColors(getTheme()).text,
        // The logo injects an inline <style> (blocked by our CSP) and sends our hostname to
        // TradingView: attribution is shown as a plain link under the chart instead.
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: chartColors(getTheme()).grid },
        horzLines: { color: chartColors(getTheme()).grid },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        borderColor: chartColors(getTheme()).border,
        // local time (IST) with the date where a day starts, like Delta's chart
        tickMarkFormatter: (t: Time, type: TickMarkType) => tickLabel(t, type),
        // zooming out stops at 2 px a candle: below that bodies turn into hairlines
        minBarSpacing: 2,
      },
      localization: { timeFormatter: (t: Time) => crosshairLabel(t) },
      rightPriceScale: { borderColor: chartColors(getTheme()).border },
    });
    chart.current = c;
    series.current = c.addSeries(CandlestickSeries, {
      upColor: chartColors(getTheme()).up,
      downColor: chartColors(getTheme()).down,
      borderVisible: false,
      wickUpColor: chartColors(getTheme()).up,
      wickDownColor: chartColors(getTheme()).down,
    });
    markers.current = createSeriesMarkers(series.current, []);
    series.current.attachPrimitive(bands.current);
    series.current.attachPrimitive(tradeLines.current);
    series.current.attachPrimitive(drawPrim.current);
    series.current.attachPrimitive(tradeBox.current); // last: its words stay over the trend lines
    for (const e of EMAS) {
      emaSeries.current.set(
        e.len,
        c.addSeries(LineSeries, {
          color: e.color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
          title: emaTitle(e.len, short),
        }),
      );
    }
    // RSI in its own pane under the price: fixed 0-100 scale, shaded zones, coloured line
    const r = c.addSeries(
      LineSeries,
      {
        color: RSI_COLORS.mid,
        lineWidth: 2,
        priceLineVisible: false,
        title: short ? "" : `RSI ${RSI_LEN}`,
        autoscaleInfoProvider: () => ({
          priceRange: { minValue: 0, maxValue: 100 },
        }),
      },
      1,
    );
    r.createPriceLine({
      price: RSI_HIGH,
      color: RSI_COLORS.ob,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: true,
      title: short ? "" : "overbought",
    });
    r.createPriceLine({
      price: 50,
      color: "#5c6776",
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      axisLabelVisible: false,
      title: "",
    });
    r.createPriceLine({
      price: RSI_LOW,
      color: RSI_COLORS.os,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: true,
      title: short ? "" : "oversold",
    });
    r.attachPrimitive(rsiZones.current);
    r.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.06 } });
    rsiSeries.current = r;
    // MACD in the pane under the RSI: histogram, signal line, MACD line, a dot at each cross
    const quiet = { priceLineVisible: false, lastValueVisible: false } as const;
    const hist = c.addSeries(HistogramSeries, { ...quiet, base: 0 }, 2);
    const signal = c.addSeries(
      LineSeries,
      { ...quiet, color: MACD_COLORS.signal, lineWidth: 1, crosshairMarkerVisible: false },
      2,
    );
    const line = c.addSeries(
      LineSeries,
      {
        color: MACD_COLORS.up,
        lineWidth: 3,
        priceLineVisible: false,
        crosshairMarkerVisible: false,
        title: short ? "" : "MACD",
      },
      2,
    );
    line.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.12 } });
    macdPane.current = { hist, signal, line, dots: createSeriesMarkers(signal, []) };
    const panes = c.panes();
    panes[0]?.setStretchFactor(3);
    panes[1]?.setStretchFactor(1);
    panes[2]?.setStretchFactor(1);
    c.timeScale().subscribeVisibleLogicalRangeChange((r) =>
      setWide(!!r && r.to - r.from > WIDE_BARS),
    );
    return () => {
      c.remove();
      chart.current = null;
      series.current = null;
      markers.current = null;
      lines.current = [];
      obPx.current = [];
    };
  }, [rail, slots]);

  useEffect(() => {
    const d = decimalsOf(product?.tick_size);
    series.current?.applyOptions({
      priceFormat: {
        type: "price",
        precision: d,
        minMove: num(product?.tick_size) ?? 0.01,
      },
    });
  }, [product?.tick_size]);

  // candles, coloured by the indicator's trend when enabled
  useEffect(() => {
    const s = series.current;
    if (!s || !view) return;
    const colour = result && settings.color_candles;
    s.setData(
      view.map((c, i) => {
        const b = toBar(c);
        const col = colour ? result.candleColor[i] : undefined;
        return col ? { ...b, color: col, borderColor: col, wickColor: col } : b;
      }),
    );
    drawnLast.current = view.at(-1)?.time ?? 0;
    // live ticks that arrived after this snapshot
    for (const c of latest.current ?? [])
      if (c.time >= drawnLast.current) s.update(toBar(c));
    const key = `${sym}|${res}|${mark}`;
    if (loadedKey.current !== key && view.length) {
      loadedKey.current = key;
      showRecent(chart.current, view.length);
    }
  }, [view, result, settings.color_candles, sym, res, mark]);

  // live updates: stored timeframes come straight from the stream; built ones (7m, ...) fold
  // each 1m candle into the current bar at once and re-read the newest bars every 30 s
  useEffect(() => {
    const from = candleData;
    latest.current = from ?? null;
    if (mark || !from) return;
    const onBars = (next: Candle[]) => {
      const prev = latest.current ?? from;
      latest.current = next;
      const last = next.at(-1);
      if (last && last.time >= drawnLast.current)
        series.current?.update(toBar(last));
      const now = Date.now();
      if (next.length !== prev.length || now - lastCommit.current > 15_000) {
        lastCommit.current = now;
        setCommitted({ from, bars: next });
      }
    };
    const stop = live.watchCandles(sym, base, (d) => {
      if (typeof d.start_s !== "number") return;
      const ev = {
        time: d.start_s,
        open: String(d.open),
        high: String(d.high),
        low: String(d.low),
        close: String(d.close),
        volume: d.volume == null ? null : String(d.volume),
      };
      const cur = latest.current ?? from;
      onBars(
        base === res
          ? mergeBars(cur, [ev as Candle])
          : mergeBase(cur, ev, minutes),
      );
    });
    const refresh =
      base === res
        ? undefined
        : setInterval(() => {
            void get<Candle[]>(
              `/market/candles${qs({ symbol: sym, resolution: res, limit: 2 })}`,
            ).then(
              (c) => onBars(mergeBars(latest.current ?? from, c)),
              () => undefined,
            );
          }, 30_000);
    return () => {
      stop();
      if (refresh) clearInterval(refresh);
    };
  }, [sym, res, base, mark, minutes, candleData]);

  useEffect(() => {
    const overlay =
      own === "trades" && trades.data
        ? tradeOverlay(trades.data, minutes)
        : null;
    const mine =
      own === "fills" && fills.data
        ? fillMarkers(fills.data, minutes)
        : (overlay?.markers ?? []);
    tradeLines.current.setSegments(overlay?.segments ?? []);
    const indMarks =
      showSig && result && view ? indicatorMarkers(view, result, settings) : [];
    const obMarks =
      showOB && obq.data ? obMarkers(obq.data.signals, minutes) : [];
    // the running trade has one arrow, and its words are on the box
    const at = boxData && bucketStart(boxData.time, minutes);
    const strongMarks = (strongData ? strongMarkers(strongData.signals, minutes) : []).map((m) =>
      m.time === at && m.size === 2 ? { ...m, text: "" } : m,
    );
    if (boxData && !strongMarks.some((m) => m.time === at && m.size === 2))
      strongMarks.push({
        time: at as UTCTimestamp,
        position: boxData.side === "buy" ? "belowBar" : "aboveBar",
        shape: boxData.side === "buy" ? "arrowUp" : "arrowDown",
        color: boxData.side === "buy" ? BOX_GREEN : BOX_RED,
        size: 2,
        text: "",
      });
    // your own trades keep every word; the others are thinned where they would overlap
    const signs = [
      ...indMarks,
      ...obMarks,
      ...strongMarks,
      ...(confirmData ? confirmMarkers(confirmData.signals, minutes, !showStrong) : []),
      ...patternMarkers(pats),
      ...smcMarkers(smcData, minutes),
      ...bigMarkers(bigData, minutes),
    ];
    const first = view?.[0]?.time;
    const all = [
      ...onChart(mine, first),
      ...thinLabels(onChart(signs, first), minutes * 60 * 10),
    ]
      .sort((a, b) => (a.time as number) - (b.time as number))
      .map((m) => (wide ? { ...m, text: "" } : m));
    markers.current?.setMarkers(all);
  }, [
    own,
    fills.data,
    trades.data,
    minutes,
    result,
    view,
    settings,
    showOB,
    showSig,
    obq.data,
    strongData,
    boxData,
    confirmData,
    showStrong,
    pats,
    smcData,
    bigData,
    wide,
  ]);

  // value area and the newest OB idea's entry / stop / targets as price lines
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    obPx.current.forEach((l) => s.removePriceLine(l));
    // the box has its own words: the same trade's lines are not written a second time
    const lines = obLines(obq.data, showVA, showOB, Date.now() / 1000);
    const twice = boxData?.kind === "probable" && lines.some((l) => l.title.endsWith("idea entry") && l.price === boxData.entry);
    obPx.current = (twice ? lines.filter((l) => !/idea/.test(l.title)) : lines).map(
      (l) =>
        s.createPriceLine({
          price: l.price,
          color: l.color,
          title: showLabels ? l.title : "",
          lineWidth: 1,
          lineStyle: l.dotted ? LineStyle.Dotted : LineStyle.Solid,
          axisLabelVisible: showLabels,
        }),
    );
  }, [obq.data, showVA, showOB, sym, showLabels, boxData]);

  // the STRONG or calm-month signal that is running: entry, stop, where the stop follows
  const strongPx = useRef<IPriceLine[]>([]);
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    strongPx.current.forEach((l) => s.removePriceLine(l));
    const boxed = !!boxData && boxData.time === strongData?.running?.time;
    strongPx.current = strongLines(boxed ? null : strongData?.running).map((l) =>
      s.createPriceLine({
        price: l.price,
        color: l.color,
        title: showLabels ? l.title : "",
        lineWidth: 1,
        lineStyle: l.dotted ? LineStyle.Dotted : LineStyle.Solid,
        axisLabelVisible: showLabels,
      }),
    );
  }, [strongData, sym, showLabels, boxData]);

  // the running STRONG or PROBABLE trade as a green and red box, from its own candle
  useEffect(() => {
    const at = boxData && { ...boxData, time: bucketStart(boxData.time, minutes) };
    tradeBox.current.set(at && boxShape(at), !showLabels ? "none" : shortNames(rail) ? "short" : "full");
  }, [boxData, minutes, showLabels, rail]);

  // the newest reversal pattern without a result: the level it needs, or its target and stop
  const patPx = useRef<IPriceLine[]>([]);
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    patPx.current.forEach((l) => s.removePriceLine(l));
    patPx.current = patternLines(pats).map((l) =>
      s.createPriceLine({
        price: l.price,
        color: l.color,
        title: showLabels ? l.title : "",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: showLabels,
      }),
    );
  }, [pats, showLabels]);

  // SMC: the open fair value gaps near price, the range middle, the newest signal's levels
  const smcPx = useRef<IPriceLine[]>([]);
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    smcPx.current.forEach((l) => s.removePriceLine(l));
    smcPx.current = smcLines(smcData, Date.now() / 1000).map((l) =>
      s.createPriceLine({
        price: l.price,
        color: l.color,
        title: showLabels ? l.title : "",
        lineWidth: 1,
        lineStyle: l.dotted ? LineStyle.Dotted : LineStyle.Solid,
        axisLabelVisible: showLabels && l.axis !== false,
      }),
    );
  }, [smcData, sym, showLabels]);

  // big buyers / sellers: the walls in the order book now, as solid lines
  const bigPx = useRef<IPriceLine[]>([]);
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    bigPx.current.forEach((l) => s.removePriceLine(l));
    bigPx.current = wallLines(bigData).map((l) =>
      s.createPriceLine({
        price: l.price,
        color: l.color,
        title: showLabels ? l.title : "",
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: showLabels,
      }),
    );
  }, [bigData, sym, showLabels]);

  // the "Labels" chip: EMA names and the drawings' text (lines stay)
  useEffect(() => {
    for (const [len, sr] of emaSeries.current)
      sr.applyOptions({ title: showLabels ? emaTitle(len, shortNames(rail)) : "" });
    drawPrim.current.setLabels(showLabels);
  }, [showLabels, rail]);

  // EMAs on the price, RSI in the pane below
  useEffect(() => {
    const c = chart.current;
    if (!c || !view) return;
    const close = view.map((b) => Number(b.close));
    const pts = (vals: number[]) =>
      view.flatMap((b, i) =>
        Number.isFinite(vals[i]!)
          ? [{ time: b.time as UTCTimestamp, value: vals[i]! }]
          : [],
      );
    for (const e of EMAS) {
      const s = emaSeries.current.get(e.len);
      if (!s) continue;
      const on = studies.ema[e.len] ?? true;
      s.applyOptions({ visible: on });
      s.setData(on ? pts(ema(close, e.len)) : []);
    }
    const r = rsiSeries.current;
    if (r) {
      const data = studies.rsi ? pts(rsi(close)) : [];
      r.setData(
        data.map((p) => ({ ...p, color: RSI_COLORS[rsiZone(p.value)] })),
      );
      rsiZones.current.setPoints(
        data.map((p) => ({ time: p.time as number, value: p.value })),
      );
      c.panes()[1]?.setVisible(studies.rsi);
    }
  }, [view, studies]);

  // MACD in its own pane; the newest candle is still forming, so its cross gets no dot yet
  useEffect(() => {
    const c = chart.current;
    const p = macdPane.current;
    if (!c || !p || !view) return;
    const all = showMacd ? macd(view.map((b) => Number(b.close))) : [];
    const pts = all.flatMap((m, i) =>
      m ? [{ ...m, time: view[i]!.time as UTCTimestamp, last: i === all.length - 1 }] : [],
    );
    p.hist.setData(pts.map((m) => ({ time: m.time, value: m.hist, color: m.bar })));
    p.signal.setData(pts.map((m) => ({ time: m.time, value: m.signal })));
    p.line.setData(pts.map((m) => ({ time: m.time, value: m.macd, color: m.line })));
    p.dots.setMarkers(
      pts
        .filter((m) => m.cross && !m.last)
        .map((m) => ({
          time: m.time,
          position: "inBar",
          shape: "circle",
          size: 0.8,
          color: m.cross === "up" ? MACD_COLORS.up : MACD_COLORS.down,
        })),
    );
    c.panes()[2]?.setVisible(showMacd);
  }, [view, showMacd, rail]);

  // order-block zones as filled bands from the OB candle to the right edge
  useEffect(() => {
    bands.current.setBands(
      (showZones ? (result?.zones ?? []) : [])
        .filter(
          (z) =>
            Number.isFinite(z.loc) &&
            Number.isFinite(z.top) &&
            Number.isFinite(z.btm),
        )
        .map(bandFor)
        .map((b) => (showLabels ? b : { ...b, label: undefined })),
    );
  }, [result, showZones, showLabels]);

  // order lines, entry and liquidation price
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    lines.current.forEach((l) => s.removePriceLine(l));
    lines.current = [];
    specLines.current = [];
    const add = (
      price: number | null,
      color: string,
      title: string,
      style = LineStyle.Dashed,
    ) => {
      if (price === null) return;
      lines.current.push(
        s.createPriceLine({
          price,
          color,
          title,
          lineWidth: 1,
          lineStyle: style,
          axisLabelVisible: true,
        }),
      );
    };
    const orderList = (orders.data ?? []) as OrderWithBracket[];
    for (const spec of orderLines(orderList, sym)) {
      const line = s.createPriceLine({
        price: spec.price,
        color: spec.color,
        title: spec.drag ? `${spec.title} ⇅` : spec.title,
        lineWidth: spec.drag ? 2 : 1,
        lineStyle:
          spec.dashed === "dot"
            ? LineStyle.Dotted
            : spec.dashed === "dash"
              ? LineStyle.Dashed
              : LineStyle.Solid,
        axisLabelVisible: true,
      });
      lines.current.push(line);
      specLines.current.push({ spec, line });
    }
    const p = positions.data?.find((x) => x.symbol === sym);
    if (p) {
      add(
        num(p.entry_price),
        "#58a6ff",
        `entry ${num(p.size)}`,
        LineStyle.Solid,
      );
      add(
        num(p.liquidation_price),
        "#ff5353",
        "liquidation",
        LineStyle.LargeDashed,
      );
    }
  }, [orders.data, positions.data, sym]);

  // Drag an order line (limit, SL, TP) to modify the order (Modify -> Risk -> Execution).
  // Mouse: modified on release. Touch: a Move / Cancel bar first (no accidental moves).
  const doMove = async (m: Move) => {
    if (!m.spec.drag) return;
    const { orderId, symbol, field, label } = m.spec.drag;
    setMoving(true);
    try {
      const r = await patch<IntentResult>(`/orders/${orderId}?wait_s=8`, {
        symbol,
        [field]: String(m.to),
      });
      if (r.status === "done") toast("ok", `${label} moved to ${m.to}`);
      else {
        toast(
          "error",
          `${label} not moved: ${r.reject_reason ?? r.error ?? r.status}`,
        );
        putBack(m);
      }
    } catch (err) {
      toast("error", `${label} not moved: ${(err as Error).message}`);
      putBack(m);
    } finally {
      setMoving(false);
      setMove(null);
      orders.reload();
    }
  };
  const doMoveRef = useRef(doMove);
  useEffect(() => {
    doMoveRef.current = doMove;
  });
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let drag: Move | null = null;
    const local = (e: PointerEvent) =>
      e.clientY - el.getBoundingClientRect().top;
    const toY = (p: number) => series.current?.priceToCoordinate(p) ?? null;
    const tick = num(product?.tick_size);
    // read-only helper for tests: where a price is on the chart (px from the top)
    (el as HTMLDivElement & { priceToY?: typeof toY }).priceToY = toY;
    const grab = (y: number) => {
      const spec = lineAt(
        specLines.current.map((x) => x.spec),
        y,
        toY,
      );
      return spec
        ? (specLines.current.find((x) => x.spec === spec) ?? null)
        : null;
    };
    const onDown = (e: PointerEvent) => {
      if (tool !== "cursor" || move || moving) return;
      const hit = grab(local(e));
      if (!hit) return;
      e.stopPropagation(); // not a pan, not a drawing click
      e.preventDefault();
      el.setPointerCapture(e.pointerId);
      drag = { ...hit, to: hit.spec.price };
      chart.current?.applyOptions({ handleScroll: false, handleScale: false });
    };
    const onMove = (e: PointerEvent) => {
      if (!drag) {
        if (tool === "cursor")
          el.style.cursor = grab(local(e)) ? "ns-resize" : "";
        return;
      }
      e.stopPropagation();
      const p = series.current?.coordinateToPrice(local(e));
      if (p === null || p === undefined) return;
      drag.to = roundToTick(p, tick);
      drag.line.applyOptions({
        price: drag.to,
        title: `${drag.spec.drag!.label} → ${drag.to}`,
      });
    };
    const onUp = (e: PointerEvent) => {
      if (!drag) return;
      e.stopPropagation();
      chart.current?.applyOptions({ handleScroll: true, handleScale: true });
      const d = drag;
      drag = null;
      if (d.to === d.spec.price) return putBack(d);
      if (e.pointerType === "touch") setMove(d);
      else void doMoveRef.current(d);
    };
    el.addEventListener("pointerdown", onDown, true);
    el.addEventListener("pointermove", onMove, true);
    el.addEventListener("pointerup", onUp, true);
    return () => {
      el.removeEventListener("pointerdown", onDown, true);
      el.removeEventListener("pointermove", onMove, true);
      el.removeEventListener("pointerup", onUp, true);
    };
  }, [tool, move, moving, product?.tick_size]);

  // live FRVP: previous UTC day's high -> today's low, follows new lows; shown on 30m
  const addLiveFrvp = () => {
    const id = newDrawingId();
    // one FRVP at a time: the live one replaces older profiles on this chart
    const older = drawings.filter((d) => d.kind === "frvp").length;
    const items = [
      ...drawings.filter((d) => d.kind !== "frvp"),
      liveFrvpDrawing(id, drawColor),
    ];
    setDrawState({ sym, items });
    saveDrawings(sym, items);
    setLiveFrvp(true);
    saveFlag(LIVE_FRVP_KEY, true);
    setSelected(id);
    if (cfg.resolutions.includes("30m")) setRes("30m");
    toast(
      "ok",
      "FRVP over the last big swing: found automatically and kept up to date." +
        (older ? ` Replaced ${older} older FRVP.` : ""),
    );
  };

  const lastPx = Number(view?.at(-1)?.close);
  const call = headline(running, Number.isFinite(lastPx) ? lastPx : null);
  const again = secondChance(running, Number.isFinite(lastPx) ? lastPx : null, Number(view?.at(-1)?.time ?? 0));
  const need = warmupBars(settings);
  const have = bars?.length ?? 0;
  const t = result?.table;
  const trend =
    t &&
    trendWords(t.posterior, t.now, {
      bars: settings.length,
      minutes: RES_MIN[res] ?? 1,
      enough: have >= settings.length + settings.gap, // before that it reads 0 = down
    });
  // drawings: bars for time mapping, what to paint, clicks, preview and keys
  const ohlcv = useMemo(
    () =>
      (view ?? []).map((b) => ({
        time: b.time as number,
        open: Number(b.open),
        high: Number(b.high),
        low: Number(b.low),
        close: Number(b.close),
        volume: Number(b.volume ?? 0),
      })),
    [view],
  );
  useEffect(() => {
    drawPrim.current.setBars(
      (view ?? []).map((b) => b.time as number),
      minutes * 60,
    );
    drawPrim.current.setCandles(ohlcv);
  }, [view, ohlcv, minutes]);
  // the chart's height fits the window, so its time axis (dates and hours) is never cut off
  // below the screen: every render (controls can wrap) and on resize. Not in a multi-chart
  // panel, a phone's Trade screen (its own layout) or the bare full screen (CSS does it).
  useEffect(() => {
    if (onSymbol) return;
    const fit = () => {
      const el = box.current;
      if (!el) return;
      if (bare || (!standalone && window.innerWidth <= 1000)) {
        el.style.height = "";
        return;
      }
      const top = el.getBoundingClientRect().top + window.scrollY;
      el.style.height = `${Math.max(260, Math.round(window.innerHeight - top - 14))}px`;
    };
    const raf = requestAnimationFrame(fit);
    window.addEventListener("resize", fit);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", fit);
    };
  });
  // probable trend lines (dashed) from 30m candles whatever the chart's timeframe, so every
  // timeframe shows the same lines; worked out live, never saved
  const [showTL, setShowTL] = useState(() => loadFlag(TL_KEY));
  const c30 = useQuery<Candle[]>(
    showTL && minutes <= 30 // above 30m each timeframe uses its own candles
      ? `/market/candles${qs({ symbol: sym, resolution: "30m", mark, limit: 300 })}`
      : null,
    { pollMs: 60_000 },
  );
  const tlines = useMemo(
    () =>
      autoTrendLines(
        (c30.data ?? []).map((b) => ({
          time: b.time as number,
          open: Number(b.open),
          high: Number(b.high),
          low: Number(b.low),
          close: Number(b.close),
          volume: Number(b.volume ?? 0),
        })),
      ),
    [c30.data],
  );
  // every timeframe draws its own lines too (the same rule on the chart's own candles, they
  // follow the timeframe): below 30m as lighter minor lines with the 30m ones, above 30m in
  // place of them (30m swings are too fine there)
  const ownLines = useMemo(
    () =>
      showTL && minutes !== 30
        ? forTone(autoTrendLines(ohlcv, minutes), isLight(theme))
        : [],
    [showTL, minutes, ohlcv, theme],
  );
  // Jarvis commands ("open BTC 7 minute chart and plot trendlines", src/commands.ts): the
  // timeframe, the layers, and Jarvis's own trend lines, saved as drawings to keep or delete
  const noise: Record<keyof typeof NOISE, [boolean, (on: boolean) => void]> = {
    [SIG_KEY]: [showSig, setShowSig],
    [STRONG_KEY]: [showStrong, setShowStrong],
    [PAT_KEY]: [showPat, setShowPat],
    [OB_KEY]: [showOB, setShowOB],
    [SMC_KEY]: [showSmc, setShowSmc],
    [BIG_KEY]: [showBig, setShowBig],
    [ZONES_KEY]: [showZones, setShowZones],
    [VA_KEY]: [showVA, setShowVA],
    [LIVE_FRVP_KEY]: [liveFrvp, setLiveFrvp],
    [TL_KEY]: [showTL, setShowTL],
    [TABLE_KEY]: [showTable, setShowTable],
  };
  const one = showBox && Object.values(noise).every(([on]) => !on);
  const oneSignal = (on: boolean) => {
    setOne(on);
    setShowBox(loadFlag(BOX_KEY));
    for (const [k, [, set]] of Object.entries(noise)) set(loadFlag(k, NOISE[k]));
  };
  const [drawWant, setDrawWant] = useState<string | null>(null); // the timeframe to draw on
  const onCmd = useRef<() => void>(() => undefined);
  const onDraw = useRef<() => void>(() => undefined);
  // the handlers see the newest state (set after each render, run from the effects below)
  useEffect(() => {
    onCmd.current = () => {
      const c = takeChartCommand(sym);
      if (!c) return;
      const r = c.res && cfg.resolutions.includes(c.res) ? c.res : res;
      if (r !== res) setRes(r);
      const o = c.overlays;
      if (o.one !== undefined) oneSignal(o.one);
      if (o.trend !== undefined) flag(TL_KEY, setShowTL, o.trend);
      if (o.zones !== undefined) flag(ZONES_KEY, setShowZones, o.zones);
      if (o.va !== undefined) flag(VA_KEY, setShowVA, o.va);
      if (o.ob !== undefined) flag(OB_KEY, setShowOB, o.ob);
      if (o.smc !== undefined) flag(SMC_KEY, setShowSmc, o.smc);
      if (o.big !== undefined) flag(BIG_KEY, setShowBig, o.big);
      if (o.patterns !== undefined) flag(PAT_KEY, setShowPat, o.patterns);
      if (o.macd !== undefined) flag(macdKey, setShowMacd, o.macd);
      if (o.box !== undefined) flag(BOX_KEY, setShowBox, o.box);
      if (o.strong !== undefined) flag(STRONG_KEY, setShowStrong, o.strong);
      if (c.draw) setDrawWant(r);
    };
    onDraw.current = () => {
      if (!drawWant || drawWant !== res) return;
      if (!candles.data && candles.error) {
        setDrawWant(null);
        toast(
          "error",
          `Jarvis has no ${res} candles to draw trend lines on: ${candles.error}`,
        );
        return;
      }
      if (!candles.data) return;
      setDrawWant(null);
      const bars = candles.data.map((b) => ({
        time: b.time as number,
        open: Number(b.open),
        high: Number(b.high),
        low: Number(b.low),
        close: Number(b.close),
        volume: Number(b.volume ?? 0),
      }));
      const lines = jarvisTrendLines(bars, minutes, Date.now().toString(36));
      if (!lines.length) {
        toast(
          "error",
          "Jarvis found no clear swing highs or lows to draw lines through on this timeframe",
        );
        return;
      }
      setDrawings([
        ...drawings.filter((d) => !d.id.startsWith(JV_PREFIX)),
        ...lines,
      ]);
      flag(DRAWN_KEY, setShowDrawn, true);
      toast("ok", jarvisLinesNote(lines, res));
    };
  });
  useEffect(() => {
    onCmd.current();
    const on = () => onCmd.current();
    window.addEventListener(CHART_CMD_EVENT, on);
    return () => window.removeEventListener(CHART_CMD_EVENT, on);
  }, [sym]);
  // draw once the candles of the asked timeframe are in
  useEffect(
    () => onDraw.current(),
    [drawWant, res, candles.data, candles.error],
  );
  // the automatic FRVP finds its swings on 30m candles whatever the chart's timeframe, so the
  // last big swing and the earlier ones (FRVP 2, 3, ...) are the same on every timeframe
  const hasLiveFrvp = drawings.some(isLive);
  const s30 = useQuery<Candle[]>(
    hasLiveFrvp
      ? `/market/candles${qs({ symbol: sym, resolution: "30m", mark, limit: 1000 })}`
      : null,
    { pollMs: 60_000 },
  );
  useEffect(() => {
    drawPrim.current.setSwingCandles(
      (s30.data ?? []).map((b) => ({
        time: b.time as number,
        open: Number(b.open),
        high: Number(b.high),
        low: Number(b.low),
        close: Number(b.close),
        volume: Number(b.volume ?? 0),
      })),
    );
  }, [s30.data]);
  const shown = useMemo(
    () => [
      ...(showDrawn ? drawings : drawings.filter(isLive)),
      ...(showTL && minutes <= 30 ? tlines : []),
      ...ownLines,
      ...patternDrawings(pats),
    ],
    [drawings, showDrawn, showTL, tlines, ownLines, minutes, pats],
  );
  useEffect(() => {
    drawPrim.current.set(shown, null, selected);
  }, [shown, selected]);
  // the trading panel's levels: what the chart shows (FRVP POCs and gaps, zones, value area)
  const [levels, setLevels] = useState<Level[]>([]);
  useEffect(() => {
    setLevels(
      collectLevels(
        drawPrim.current.frvpLevels(),
        showZones ? (result?.zones ?? []) : [],
        showVA ? obq.data?.value_area : null,
      ),
    );
  }, [shown, s30.data, ohlcv, result, showZones, showVA, obq.data]);
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const prim = drawPrim.current;
    const el = box.current;
    if (!el) return;
    // Native pointer events: the chart's own click event skips empty space (left of the
    // first candle, right of the last), where trend lines often end.
    const local = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left;
      const y = e.clientY - r.top;
      const paneH = c.panes()[0]?.getHeight() ?? r.height;
      const plotW = c.timeScale().width();
      return x >= 0 && x <= plotW && y >= 0 && y <= paneH ? { x, y } : null;
    };
    let down: { x: number; y: number } | null = null;
    const onDown = (e: PointerEvent) => {
      down = { x: e.clientX, y: e.clientY };
    };
    const onUp = (e: PointerEvent) => {
      if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4)
        return; // a drag pans
      down = null;
      const pt = local(e);
      if (!pt) return;
      const { x, y } = pt;
      if (tool === "cursor") {
        const hit = prim.hit(x, y);
        setSelected(hit?.startsWith("auto-") ? null : hit); // automatic ones: not editable
        return;
      }
      const at = prim.toAnchor(x, y);
      if (!at) return;
      const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      if (tool === "hline") {
        setDrawings([
          ...drawings,
          { id, kind: "hline", a: at, color: drawColor },
        ]);
        setSelected(id);
        setTool("cursor");
      } else if (!pending) {
        setPending(at);
      } else {
        setDrawings([
          ...drawings,
          { id, kind: tool, a: pending, b: at, color: drawColor },
        ]);
        setSelected(id);
        setPending(null);
        setTool("cursor");
      }
    };
    // live preview of the second point, painted without re-rendering the page
    const onMove = (e: PointerEvent) => {
      if (!pending || tool === "cursor" || tool === "hline") return;
      const pt = local(e);
      const at = pt && prim.toAnchor(pt.x, pt.y);
      if (at)
        prim.set(
          shown,
          { id: "draft", kind: tool, a: pending, b: at, color: drawColor },
          selected,
        );
    };
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);
    el.addEventListener("pointermove", onMove);
    return () => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
      el.removeEventListener("pointermove", onMove);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tool, pending, drawings, shown, drawColor, selected, sym]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (
        el &&
        (el.tagName === "INPUT" ||
          el.tagName === "TEXTAREA" ||
          el.tagName === "SELECT")
      )
        return;
      if (e.key === "Escape") {
        setPending(null);
        setTool("cursor");
        setSelected(null);
      } else if ((e.key === "Delete" || e.key === "Backspace") && selected) {
        setDrawings(drawings.filter((d) => d.id !== selected));
        setSelected(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, drawings, sym]);
  // the order card: full screen with the controls showing, on a screen wide enough for it
  const orderCard = !!standalone && !bare && !narrow;
  // the icon rail: the wide full screen, and multi-chart panels (phones too)
  const railMode = orderCard || rail;
  // the left controls column (full screen, wide): pinned open, or a thin rail that opens on hover
  const [ctlOpen, setCtlOpenState] = useState(() =>
    loadFlag(rail ? CTL_PANEL_KEY : CTL_KEY, false),
  );
  const setCtlOpen = (on: boolean) => {
    setCtlOpenState(on);
    saveFlag(rail ? CTL_PANEL_KEY : CTL_KEY, on);
  };
  // once used, it gets out of the way: a plain click on the chart (cursor tool, no drawing
  // picked by that click) closes it; ƒx opens it again. Not while drawing: the chart would
  // resize under the pointer.
  const autoHide = useRef({ tool, selected });
  useEffect(() => {
    autoHide.current = { tool, selected };
  }, [tool, selected]);
  const hideOnChartClick = () => {
    if (!ctlOpen || autoHide.current.tool !== "cursor") return;
    window.setTimeout(() => {
      const a = autoHide.current;
      if (a.tool === "cursor" && a.selected === null) setCtlOpen(false);
    }, 60);
  };
  // the "Show" layers: name, short form (the full screen's icon rail), on, set
  const layers = [
    ["One signal", "1", one, oneSignal],
    [
      "Trades",
      "T",
      own !== "off",
      (on: boolean) => setOwn(on ? "trades" : "off"),
    ],
    ["Signals", "Sg", showSig, (on: boolean) => flag(SIG_KEY, setShowSig, on)],
    [
      "Strong",
      "St",
      showStrong,
      (on: boolean) => flag(STRONG_KEY, setShowStrong, on),
    ],
    ["Trade box", "Bx", showBox, (on: boolean) => flag(BOX_KEY, setShowBox, on)],
    ["Patterns", "Pt", showPat, (on: boolean) => flag(PAT_KEY, setShowPat, on)],
    ["MACD", "MC", showMacd, (on: boolean) => flag(macdKey, setShowMacd, on)],
    ["Ideas", "I", showOB, (on: boolean) => flag(OB_KEY, setShowOB, on)],
    ["SMC", "SM", showSmc, (on: boolean) => flag(SMC_KEY, setShowSmc, on)],
    [
      "Big orders",
      "BG",
      showBig,
      (on: boolean) => flag(BIG_KEY, setShowBig, on),
    ],
    [
      "Zones",
      "Z",
      showZones,
      (on: boolean) => flag(ZONES_KEY, setShowZones, on),
    ],
    ["Value area", "VA", showVA, (on: boolean) => flag(VA_KEY, setShowVA, on)],
    [
      "FRVP",
      "F",
      liveFrvp,
      (on: boolean) => flag(LIVE_FRVP_KEY, setLiveFrvp, on),
    ],
    ["Auto trend", "AT", showTL, (on: boolean) => flag(TL_KEY, setShowTL, on)],
    [
      "Drawings",
      "D",
      showDrawn,
      (on: boolean) => flag(DRAWN_KEY, setShowDrawn, on),
    ],
    [
      "Table",
      "Tb",
      showTable,
      (on: boolean) => flag(TABLE_KEY, setShowTable, on),
    ],
    [
      "Labels",
      "L",
      showLabels,
      (on: boolean) => flag(LABELS_KEY, setShowLabels, on),
    ],
  ] as const;
  const toggleLayer = (
    label: string,
    on: boolean,
    set: (on: boolean) => void,
  ) => {
    set(!on);
    if (!on)
      toast("ok", `${label}: ${LAYER_NOTE[label] ?? ""}`, 12_000, "layer-note");
  };
  /** Scroll the chart so the candle at `time` is in the middle, at the zoom it has. */
  const goTo = (time: number) => {
    const ts = chart.current?.timeScale();
    const now = ts?.getVisibleLogicalRange();
    const i = view?.findIndex((b) => (b.time as number) >= time) ?? -1;
    if (!ts || !now || i < 0) return;
    const half = (now.to - now.from) / 2;
    ts.setVisibleLogicalRange({ from: i - half, to: i + half });
  };
  const pickTool = (t: Tool) => {
    setPending(null);
    setTool(tool === t ? "cursor" : t);
  };

  // the zones and smart money cheat sheet: under the controls on the plain chart page; over
  // the chart in full screen and the multi-chart (the settings column there is narrow or closed)
  const guideEl = (
    <div className="zone-guide chart-controls" data-testid="zone-guide">
      <table>
        <thead>
          <tr>
            <th>Trend</th>
            <th>Zone</th>
            <th>Price</th>
            <th>Means</th>
            <th>Do</th>
          </tr>
        </thead>
        <tbody>
          {ZONE_GUIDE.map(([trend, zone, price, means, act]) => (
            <tr key={`${trend}${zone}${price}`}>
              <td>{trend === "down" ? "↓ down" : "↑ up"}</td>
              <td className={zone === "supply" ? "zone-supply" : "zone-demand"}>
                {zone}
              </td>
              <td>→ {price}</td>
              <td>→ {means}</td>
              <td>
                <b>→ {act}</b>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <table data-testid="reversal-guide">
        <thead>
          <tr>
            <th>Trend</th>
            <th colSpan={2}>Reversal: price…</th>
            <th>Means</th>
            <th>Do</th>
          </tr>
        </thead>
        <tbody>
          {REVERSAL_GUIDE.map(([trend, what, means, act]) => (
            <tr key={`${trend}${what}`}>
              <td>{trend === "down" ? "↓ down" : "↑ up"}</td>
              <td colSpan={2}>→ {what}</td>
              <td>→ {means}</td>
              <td>
                <b>→ {act}</b>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <table data-testid="smc-guide">
        <thead>
          <tr>
            <th>Smart money</th>
            <th>Means</th>
            <th>What it is</th>
            <th>Use</th>
          </tr>
        </thead>
        <tbody>
          {SMC_GUIDE.map(([short, full, what, use]) => (
            <tr key={short}>
              <td>
                <b>{short}</b>
              </td>
              <td>{full}</td>
              <td>{what}</td>
              <td>→ {use}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Every case comes to Mattermost (missed-ideas channel) with its row of
        these tables. Trend = the 4h trend (Ideas cards say it) or the Auto
        trend lines (LH falling = down, HL rising = up). Ideas, not orders: your
        call, your risk.
      </p>
    </div>
  );

  return (
    <div
      className={
        full
          ? `chart-full${bare ? " bare" : ""}${orderCard ? " with-order" : ""}${orderCard && !ctlOpen ? " ctl-closed" : ""}`
          : railMode
            ? `chart-railed${ctlOpen ? "" : " ctl-closed"}`
            : undefined
      }
    >
      <Card title={embedded || bare ? undefined : `Chart · ${sym}`}>
        {standalone && (
          <FullStrip
            sym={sym}
            tick={product?.tick_size}
            pnl={orderCard ? <TodayPnl sym={sym} product={product} /> : null}
            position={orderCard ? null : <PositionPnl sym={sym} product={product} />}
            timeframe={
              railMode || !bare ? null : (
                <select
                  className="full-res"
                  aria-label="Resolution"
                  data-testid="full-res"
                  value={res}
                  onChange={(e) => setRes(e.target.value)}
                >
                  {cfg.resolutions.map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                </select>
              )
            }
          >
            <button
              type="button"
              className="small-btn chart-bare-btn"
              aria-label={bare ? "Show chart controls" : "Hide chart controls"}
              aria-pressed={bare}
              onClick={() => setBare(!bare)}
            >
              {bare ? "☰" : "▴ Hide"}
            </button>
          </FullStrip>
        )}
        {/* full screen, wide: the icon rail (short forms; the full name shows on hover) */}
        {railMode && (
          <ChartRail testId="chart-rail">
            <RailFly
              label="Symbol menu"
              tip={`Symbol: ${sym}`}
              className="rail-text"
              menuLabel="Symbols"
              content={sym.replace(/USDT?$/, "")}
            >
              {[...new Set([sym, ...cfg.symbols])].map((s2) => (
                <button
                  type="button"
                  role="menuitem"
                  key={s2}
                  className={s2 === sym ? "on" : ""}
                  onClick={() =>
                    onSymbol
                      ? onSymbol(s2)
                      : standalone
                        ? pickTabSymbol(s2)
                        : navigate(`/charts/${encodeURIComponent(s2)}`)
                  }
                >
                  {s2}
                </button>
              ))}
            </RailFly>
            <RailFly
              label="Timeframe menu"
              tip={`Timeframe: ${res}`}
              className="rail-text"
              menuLabel="Timeframes"
              content={res}
            >
              {cfg.resolutions.map((r) => (
                <button
                  type="button"
                  role="menuitem"
                  key={r}
                  className={r === res ? "on" : ""}
                  onClick={() => setRes(r)}
                >
                  {r}
                </button>
              ))}
            </RailFly>
            <span className="rail-sep" />
            {(["cursor", "trend", "hline", "box", "frvp"] as const).map((t) => (
              <button
                type="button"
                key={t}
                className={`rail-btn ${tool === t ? "on" : ""}`}
                aria-pressed={tool === t}
                aria-label={`Tool: ${TOOL_LABEL[t]}`}
                data-tip={TOOL_LABEL[t]}
                onClick={() => pickTool(t)}
              >
                {TOOL_GLYPH[t]}
              </button>
            ))}
            <RailFly
              label="Drawing colour menu"
              tip={"Drawing colour"}
              menuClass="rail-swatches"
              menuLabel="Drawing colours"
              content={
                <>
                  <span
                    className="rail-dot"
                    style={{ background: drawColor }}
                  />
                </>
              }
            >
              {DRAW_COLORS.map((col) => (
                <button
                  type="button"
                  role="menuitem"
                  key={col}
                  aria-label={`colour ${col}`}
                  className={`swatch ${drawColor === col ? "on" : ""}`}
                  style={{ background: col }}
                  onClick={() => {
                    setDrawColor(col);
                    if (selected)
                      setDrawings(
                        drawings.map((d) =>
                          d.id === selected ? { ...d, color: col } : d,
                        ),
                      );
                  }}
                />
              ))}
            </RailFly>
            {selected && (
              <button
                type="button"
                className="rail-btn"
                aria-label="Delete selected drawing"
                data-tip="Delete the selected drawing"
                onClick={() => {
                  setDrawings(drawings.filter((d) => d.id !== selected));
                  setSelected(null);
                }}
              >
                🗑
              </button>
            )}
            <span className="rail-sep" />
            {layers.map(([label, short, on, set]) => (
              <button
                type="button"
                key={label}
                className={`rail-btn rail-text ${on ? "on" : ""}`}
                aria-pressed={on}
                aria-label={`Show ${label}`}
                data-tip={`${label} · ${on ? "on" : "off"}`}
                onClick={() => toggleLayer(label, on, set)}
              >
                {short}
              </button>
            ))}
            <button
              type="button"
              className={`rail-btn rail-text ${guide ? "on" : ""}`}
              aria-pressed={guide}
              aria-label="Zones guide"
              data-tip="Guide: zones and smart money words"
              onClick={() => setGuide(!guide)}
            >
              ?
            </button>
            <span className="rail-sep" />
            <button
              type="button"
              className={`rail-btn rail-text ${ctlOpen ? "on" : ""}`}
              aria-pressed={ctlOpen}
              aria-label="Indicators and settings"
              data-tip={
                ctlOpen ? "Hide indicators & settings" : "Indicators & settings"
              }
              onClick={() => setCtlOpen(!ctlOpen)}
            >
              ƒx
            </button>
            <RailFly
              label="Theme menu"
              tip={"Theme"}
              menuLabel="Themes"
              content={<>🎨</>}
            >
              {THEMES.map(([t, label]) => (
                <button
                  type="button"
                  role="menuitem"
                  key={t}
                  className={theme === t ? "on" : ""}
                  onClick={() => setTheme(t)}
                >
                  {label}
                </button>
              ))}
            </RailFly>
            <RailFly label="Text size menu" tip={"Text size"} menuLabel="Text size" content={<>Aa</>}>
              {TEXT_SIZES.map(([s, label]) => (
                <button type="button" role="menuitem" key={s} className={textSize === s ? "on" : ""} onClick={() => setTextSize(s)}>
                  {label}
                </button>
              ))}
            </RailFly>
            {standalone ? (
              <Link
                className="rail-btn"
                to="/multichart/full"
                aria-label="Multi-chart"
                data-tip="Multi-chart"
              >
                ▦
              </Link>
            ) : (
              <a
                className="rail-btn"
                href={chartTabUrl(sym, res)}
                target="_blank"
                rel="noopener"
                aria-label="Full screen chart (new tab)"
                data-tip="Full screen (new tab)"
              >
                ⤢
              </a>
            )}
          </ChartRail>
        )}
        {/* full screen on a wide screen: the controls on the left, the order card on the right */}
        <div className="chart-top">
          <div className="chart-top-main" data-testid="chart-controls-col">
            <div className="row wrap chart-controls">
              {!standalone && !railMode && (
                <a
                  className="button small chart-full-btn"
                  aria-label="Full screen chart (new tab)"
                  href={chartTabUrl(sym, res)}
                  target="_blank"
                  rel="noopener"
                >
                  ⤢ Full screen
                </a>
              )}
              {!standalone && !onSymbol && (
                <Link
                  className="button small"
                  to="/multichart"
                  aria-label="Multi-chart"
                >
                  ▦ Multi-chart
                </Link>
              )}
              {standalone && !railMode && (
                <Link
                  className="button small"
                  to="/multichart/full"
                  aria-label="Multi-chart"
                >
                  ▦ Multi-chart
                </Link>
              )}
              {standalone && !railMode && (
                // full screen has no app menu: the theme is picked here (same setting as the app)
                <select
                  aria-label="Theme"
                  value={theme}
                  onChange={(e) => setTheme(e.target.value as Theme)}
                >
                  {THEMES.map(([t, label]) => (
                    <option key={t} value={t}>
                      {label}
                    </option>
                  ))}
                </select>
              )}
              {(!embedded || standalone) && !railMode && (
                <select
                  aria-label="Symbol"
                  value={sym}
                  onChange={(e) => {
                    const s = e.target.value;
                    if (onSymbol) onSymbol(s);
                    else if (standalone) pickTabSymbol(s);
                    else navigate(`/charts/${encodeURIComponent(s)}`);
                  }}
                >
                  {[...new Set([sym, ...cfg.symbols])].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              )}
              {/* full screen with the controls hidden: the timeframe is in the top line */}
              {!railMode && !(standalone && bare) && (
                <select
                  aria-label="Resolution"
                  value={res}
                  onChange={(e) => setRes(e.target.value)}
                >
                  {cfg.resolutions.map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                </select>
              )}
              <Dropdown
                label={`Indicators (${[showInd, studies.rsi, ...EMAS.map((e) => studies.ema[e.len] ?? true)].filter(Boolean).length})`}
                className="ind-menu"
                testId="indicators-menu"
              >
                <div className="menu-col">
                  {cfg.mark_candles && (
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={mark}
                        onChange={(e) => setMark(e.target.checked)}
                      />{" "}
                      Mark price
                    </label>
                  )}
                  <label className="inline">
                    My trades
                    <select
                      aria-label="My trades"
                      value={own}
                      onChange={(e) => setOwn(e.target.value as OwnMode)}
                    >
                      <option value="trades">trades</option>
                      <option value="fills">every fill</option>
                      <option value="off">hide</option>
                    </select>
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={showInd}
                      onChange={(e) => setShowInd(e.target.checked)}
                    />{" "}
                    Bayesian + OB
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={showVA}
                      onChange={(e) => {
                        setShowVA(e.target.checked);
                        saveFlag(VA_KEY, e.target.checked);
                      }}
                    />{" "}
                    Value area (3 days)
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={showOB}
                      onChange={(e) => {
                        setShowOB(e.target.checked);
                        saveFlag(OB_KEY, e.target.checked);
                      }}
                    />{" "}
                    OB buy / sell ideas ({OB_MINUTES}m)
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={liveFrvp}
                      onChange={(e) => {
                        if (e.target.checked) {
                          setLiveFrvp(true);
                          saveFlag(LIVE_FRVP_KEY, true);
                        } else {
                          setDrawings(drawings.filter((d) => !isLive(d)));
                          setLiveFrvp(false);
                          saveFlag(LIVE_FRVP_KEY, false);
                        }
                      }}
                    />{" "}
                    FRVP live (last big swing, auto)
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={showTL}
                      onChange={(e) => {
                        setShowTL(e.target.checked);
                        saveFlag(TL_KEY, e.target.checked);
                      }}
                    />{" "}
                    Trend lines (30m swings, auto)
                  </label>
                  {EMAS.map((e) => (
                    <label key={e.len} className="check">
                      <input
                        type="checkbox"
                        checked={studies.ema[e.len] ?? true}
                        onChange={(ev) =>
                          setStudies({
                            ...studies,
                            ema: { ...studies.ema, [e.len]: ev.target.checked },
                          })
                        }
                      />{" "}
                      <span style={{ color: e.color }}>EMA {e.len}</span>
                    </label>
                  ))}
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={studies.rsi}
                      onChange={(ev) =>
                        setStudies({ ...studies, rsi: ev.target.checked })
                      }
                    />{" "}
                    RSI {RSI_LEN}
                  </label>
                  {confirmData && (
                    <ConfirmSettings key={sym} board={confirmData} onSaved={confirmq.reload} />
                  )}
                </div>
              </Dropdown>
              <Dropdown
                label={
                  tool === "cursor" ? "Draw" : `Drawing: ${TOOL_LABEL[tool]}`
                }
                className="draw-menu"
                testId="draw-menu"
              >
                {(close) => (
                  <div className="menu-col">
                    <div className="draw-auto">
                      <button
                        type="button"
                        className="menu-item"
                        aria-label="FRVP: last big swing (auto, live)"
                        onClick={() => {
                          addLiveFrvp();
                          close();
                        }}
                      >
                        <span className="glyph" aria-hidden="true">
                          ▤
                        </span>
                        FRVP: last big swing (auto, live)
                      </button>
                    </div>
                    {(["cursor", "trend", "hline", "box", "frvp"] as const).map(
                      (t) => (
                        <button
                          type="button"
                          key={t}
                          className={`menu-item ${tool === t ? "on" : ""}`}
                          aria-pressed={tool === t}
                          aria-label={TOOL_LABEL[t]}
                          onClick={() => {
                            pickTool(t);
                            close();
                          }}
                        >
                          <span className="glyph" aria-hidden="true">
                            {TOOL_GLYPH[t]}
                          </span>
                          {TOOL_LABEL[t]}
                        </button>
                      ),
                    )}
                    <span
                      className="draw-colors"
                      role="radiogroup"
                      aria-label="Drawing colour"
                    >
                      {DRAW_COLORS.map((col) => (
                        <button
                          type="button"
                          key={col}
                          role="radio"
                          aria-checked={drawColor === col}
                          aria-label={`colour ${col}`}
                          className={`swatch ${drawColor === col ? "on" : ""}`}
                          style={{ background: col }}
                          onClick={() => {
                            setDrawColor(col);
                            if (selected)
                              setDrawings(
                                drawings.map((d) =>
                                  d.id === selected ? { ...d, color: col } : d,
                                ),
                              );
                          }}
                        />
                      ))}
                    </span>
                    <button
                      type="button"
                      className="menu-item"
                      disabled={!drawings.length}
                      onClick={() => {
                        if (
                          window.confirm(
                            `Remove all ${drawings.length} drawings on ${sym}?`,
                          )
                        ) {
                          setDrawings([]);
                          setSelected(null);
                        }
                        close();
                      }}
                    >
                      Clear all drawings
                    </button>
                  </div>
                )}
              </Dropdown>
              {selected && (
                <button
                  type="button"
                  className="small-btn"
                  onClick={() => {
                    setDrawings(drawings.filter((d) => d.id !== selected));
                    setSelected(null);
                  }}
                >
                  Delete
                </button>
              )}
              {studies.rsi && lastRsi !== null && (
                <span
                  className="small rsi-now"
                  data-testid="rsi-now"
                  style={{ color: RSI_COLORS[rsiZone(lastRsi)] }}
                >
                  {lastRsi.toFixed(1)} · {rsiState(lastRsi)}
                </span>
              )}
            </div>
            {!railMode && (
              <div
                className="chart-layers chart-controls"
                role="group"
                aria-label="Show on the chart"
              >
                <span className="muted small">Show:</span>
                {layers.map(([label, , on, set]) => (
                  <button
                    key={label}
                    type="button"
                    className={`layer-chip ${on ? "on" : ""}`}
                    aria-pressed={on}
                    title={LAYER_NOTE[label]}
                    onClick={() => toggleLayer(label, on, set)}
                  >
                    {label}
                  </button>
                ))}
                <button
                  type="button"
                  className={`layer-chip ${guide ? "on" : ""}`}
                  aria-pressed={guide}
                  aria-label="Zones guide"
                  onClick={() => setGuide(!guide)}
                >
                  ? Guide
                </button>
              </div>
            )}
            {guide && !(full || railMode) && guideEl}
            {showInd && !bare && (
              <IndicatorPanel
                value={settings}
                saved={saved}
                onChange={(value) => setEdit({ base: saved, value })}
                onSaved={() => strategies.reload()}
              />
            )}
            <ErrorText error={candles.error} />
            {candles.data && candles.data.length === 0 && (
              <p className="muted">
                No candles stored for {sym} yet. Only MD_SYMBOLS are recorded.
              </p>
            )}
            {showInd && have > 0 && have < need && (
              <p
                className="warn small chart-warmup"
                data-testid="indicator-warmup"
              >
                Only {have} bars of {res} history: the indicator needs about{" "}
                {need} before its signals match TradingView. Older signals here
                may differ. More history: backfill 1m candles (README, "Market
                Data agent").
              </p>
            )}
            <div
              className={`draw-hint-row chart-controls ${tool === "cursor" && !selected ? "idle" : ""}`}
            >
              <span className="muted small" data-testid="draw-hint">
                {tool === "hline"
                  ? "Click a price to place the line."
                  : tool === "trend" || tool === "box" || tool === "frvp"
                    ? pending
                      ? tool === "frvp"
                        ? "Click where the range ends (Esc cancels)."
                        : "Click the second point (Esc cancels)."
                      : tool === "frvp"
                        ? "Click where the range starts (volume profile)."
                        : "Click the first point."
                    : selected
                      ? "Selected: pick a colour, Delete removes it."
                      : drawings.length
                        ? `${drawings.length} drawing${drawings.length > 1 ? "s" : ""} · click one to select`
                        : "Draw trend lines, levels and boxes."}
              </span>
            </div>
          </div>
          {orderCard && (
            <ChartOrderCard
              sym={sym}
              product={product}
              levels={levels}
              openKey="ta.co.open.full"
              smc={smcData}
            />
          )}
        </div>
        <div className={`chart-wrap ${tool !== "cursor" ? "drawing" : ""}`}>
          {guide && (full || railMode) && (
            <div className="chart-guide-over" data-testid="chart-guide-over">
              <button
                type="button"
                className="small-btn chart-guide-close"
                aria-label="Close the guide"
                onClick={() => setGuide(false)}
              >
                ✕
              </button>
              {guideEl}
            </div>
          )}
          {move?.spec.drag && (
            <div
              className="move-bar"
              role="alertdialog"
              aria-label="Move order"
            >
              <span>
                Move <b>{move.spec.drag.label}</b> from {move.spec.price} to{" "}
                <b>{move.to}</b>?
              </span>
              <button
                type="button"
                className="primary small"
                disabled={moving}
                onClick={() => void doMove(move)}
              >
                {moving ? "Moving…" : "Move"}
              </button>
              <button
                type="button"
                className="small"
                disabled={moving}
                onClick={() => {
                  putBack(move);
                  setMove(null);
                }}
              >
                Cancel
              </button>
            </div>
          )}
          <div
            className="chart"
            ref={box}
            data-testid="chart"
            onClick={railMode ? hideOnChartClick : undefined}
          />
          <button
            type="button"
            className="small-btn chart-fit-btn"
            aria-label="Fit candles to the screen"
            title="Back to the latest candles with the price scale fitted to them"
            onClick={() => {
              const c = chart.current;
              c?.priceScale("right").applyOptions({ autoScale: true });
              showRecent(c, view?.length ?? 0);
            }}
          >
            Fit
          </button>
          {((showInd && t) || patNote) && (
            <div
              className="indicator-table"
              ref={corner}
              data-testid={showInd && t ? "indicator-table" : "chart-corner"}
            >
              {showInd && trend && (
                <>
                  <div
                    data-testid="trend-read"
                    title="The running STRONG or PROBABLE trade, the same as the alerts. An idea, not proven: you place every order."
                  >
                    <b className={call.call === "BUY" ? "pos" : call.call === "SELL" ? "neg" : "warn"}>
                      {call.call ?? "…"}
                    </b>
                    : {call.text}
                  </div>
                  {call.turned && (
                    <div className="warn" data-testid="trend-turned" title="The app keeps the trade until its stop is hit: leaving at every turn made less in tests.">
                      ⚠️ {call.turned}
                    </div>
                  )}
                  {confirmLine(confirmData) && (
                    <div className="muted" data-testid="confirm-line" title="A paper test beside the STRONG alert: it waits for closed 7m candles to agree. It places no orders, and is not proven better than STRONG.">
                      🧪 Test: {confirmLine(confirmData)}
                    </div>
                  )}
                  {again && (
                    <div className={running?.side === "buy" ? "pos" : "neg"} data-testid="second-chance" title="For when you missed the first entry: a new trade with its own stop. An idea, not proven.">
                      ↻ {again}
                    </div>
                  )}
                  {call.late && !call.turned && !again && (
                    <div className="warn" data-testid="trend-late">
                      {call.late}
                    </div>
                  )}
                  <div
                    title={`The Bayesian score of the slow trend: ${trend.pct}% one-sided. Not the chance that a trade wins. It turns late.`}
                  >
                    Big trend ({trend.span}): <WayText way={trend.big} />
                  </div>
                  <div title="Price against its EMA 20 and EMA 74 on this timeframe.">
                    Short trend: <WayText way={trend.now} />
                  </div>
                </>
              )}
              {patNote &&
                (patNote.time === null ? (
                  <div className="muted" data-testid="pattern-note">
                    {patNote.text}
                  </div>
                ) : (
                  <button
                    type="button"
                    className="pattern-note"
                    data-testid="pattern-note"
                    title="Go to it on the chart"
                    onClick={() => goTo(patNote.time!)}
                  >
                    {patNote.text}
                  </button>
                ))}
              {showInd && t && showTable && (
                <table>
                  <thead>
                    <tr>
                      <th>MA</th>
                      <th title="Chance of up / down on the slow average">Slow ↑ / ↓</th>
                      <th title="Chance of up / down on the fast average">Fast ↑ / ↓</th>
                    </tr>
                  </thead>
                  <tbody>
                    {t.rows.map(([name, s, f]) => (
                      <tr key={name}>
                        <td>{name}</td>
                        <td>{upDown(s)}</td>
                        <td>{upDown(f)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
        <details className="chart-about">
          <summary className="muted small">About this chart</summary>
          <p className="muted small">
            Markers: your trades (L/S arrow at entry, dot with the net result at
            exit, dashed line between: green win, red loss; details in the
            Journal) or every fill (B/S); indicator LONG/SHORT (filtered), dots
            (raw threshold crosses), TP (order-block take-profit). Lines: open
            orders (dashed = limit, dotted = trigger), position entry and
            liquidation, order-block bands.
          </p>
        </details>
        <p className="muted small chart-credit">
          <a
            href="https://www.tradingview.com/"
            target="_blank"
            rel="noopener noreferrer"
          >
            Charts by TradingView
          </a>
        </p>
      </Card>
    </div>
  );
}
