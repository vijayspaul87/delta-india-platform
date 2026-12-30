/** "VJ_Bayesian + OB TP (Filtered, ADX fallback)": a port of the owner's TradingView indicator
 * (Pine v5) for the Charts page. Same inputs, defaults and bar-by-bar logic, so its marks can
 * be compared with TradingView's on the same candles.
 *
 * Credits and licences of the original: Bayesian trend core © ChartPrime (Mozilla Public
 * License 2.0); order-block logic adapted from LuxAlgo (CC BY-NC-SA 4.0, non-commercial,
 * share-alike). Kept here for the owner's private use under those terms. */

import {
  at,
  barssince,
  change,
  crossover,
  crossunder,
  css,
  ema,
  gradient,
  hex,
  highest,
  isNa,
  lowest,
  nz,
  rma,
  sma,
  trueRange,
  vwma,
  type Rgba,
  type Series,
} from "./series";

export const STRATEGY_NAME = "vj_bayes_ob";

export interface BayesBar {
  time: number; // epoch seconds
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export type MarkerMode = "Off" | "Important only" | "Debug – inside any OB";

export interface BayesSettings {
  length: number;
  gap_length: number;
  gap: number;
  bayes_thr: number;
  use_hysteresis: boolean;
  hyst_margin: number;
  confirm_bars: number;
  use_trend_stack: boolean;
  use_slope_gate: boolean;
  slope_len: number;
  use_adx_gate: boolean;
  adx_len: number;
  adx_min: number;
  use_atr_gate: boolean;
  atr_len: number;
  atr_pct_min: number;
  cooldown_bars: number;
  one_way_lock: boolean;
  ob_len: number;
  ob_lookback: number;
  ob_use_body: boolean;
  stall_bars: number;
  min_stall_gap: number;
  marker_mode: MarkerMode;
  show_ob: boolean;
  show_raw: boolean;
  show_filtered: boolean;
  show_tp: boolean;
  color_candles: boolean;
}

export const DEFAULTS: BayesSettings = {
  length: 400,
  gap_length: 400,
  gap: 300,
  bayes_thr: 0.5,
  use_hysteresis: true,
  hyst_margin: 0.03,
  confirm_bars: 2,
  use_trend_stack: true,
  use_slope_gate: true,
  slope_len: 5,
  use_adx_gate: true,
  adx_len: 14,
  adx_min: 18,
  use_atr_gate: true,
  atr_len: 14,
  atr_pct_min: 0.15,
  cooldown_bars: 5,
  one_way_lock: false,
  ob_len: 14,
  ob_lookback: 2,
  ob_use_body: false,
  stall_bars: 3,
  min_stall_gap: 12,
  marker_mode: "Important only",
  show_ob: true,
  show_raw: true,
  show_filtered: true,
  show_tp: true,
  color_candles: true,
};

type Field =
  | {
      key: keyof BayesSettings;
      label: string;
      kind: "int" | "float";
      min: number;
      max: number;
      step: number;
      group: string;
    }
  | { key: keyof BayesSettings; label: string; kind: "bool"; group: string }
  | {
      key: keyof BayesSettings;
      label: string;
      kind: "select";
      options: string[];
      group: string;
    };

/** The settings form (same names and limits as the Pine inputs). */
export const FIELDS: Field[] = [
  {
    key: "length",
    label: "MA length (core)",
    kind: "int",
    min: 10,
    max: 2000,
    step: 1,
    group: "Settings",
  },
  {
    key: "gap_length",
    label: "Gap between fast & slow MA",
    kind: "int",
    min: 0,
    max: 2000,
    step: 1,
    group: "Settings",
  },
  {
    key: "gap",
    label: "Gap (bars) for gradient signal",
    kind: "int",
    min: 10,
    max: 2000,
    step: 1,
    group: "Settings",
  },
  {
    key: "bayes_thr",
    label: "Posterior threshold",
    kind: "float",
    min: 0,
    max: 1,
    step: 0.01,
    group: "Settings",
  },
  {
    key: "use_hysteresis",
    label: "Use hysteresis + debounce",
    kind: "bool",
    group: "Anti-fake filters",
  },
  {
    key: "hyst_margin",
    label: "Margin around threshold",
    kind: "float",
    min: 0,
    max: 0.2,
    step: 0.005,
    group: "Anti-fake filters",
  },
  {
    key: "confirm_bars",
    label: "Bars to confirm hold",
    kind: "int",
    min: 1,
    max: 10,
    step: 1,
    group: "Anti-fake filters",
  },
  {
    key: "use_trend_stack",
    label: "Require EMA stack (20>74>150)",
    kind: "bool",
    group: "Anti-fake filters",
  },
  {
    key: "use_slope_gate",
    label: "Require EMA74 slope with signal",
    kind: "bool",
    group: "Anti-fake filters",
  },
  {
    key: "slope_len",
    label: "Slope lookback (bars)",
    kind: "int",
    min: 1,
    max: 50,
    step: 1,
    group: "Anti-fake filters",
  },
  {
    key: "use_adx_gate",
    label: "Require ADX ≥ threshold",
    kind: "bool",
    group: "Anti-fake filters",
  },
  {
    key: "adx_len",
    label: "ADX length",
    kind: "int",
    min: 5,
    max: 50,
    step: 1,
    group: "Anti-fake filters",
  },
  {
    key: "adx_min",
    label: "ADX min",
    kind: "float",
    min: 5,
    max: 50,
    step: 0.5,
    group: "Anti-fake filters",
  },
  {
    key: "use_atr_gate",
    label: "Require ATR% ≥ min",
    kind: "bool",
    group: "Anti-fake filters",
  },
  {
    key: "atr_len",
    label: "ATR length",
    kind: "int",
    min: 5,
    max: 100,
    step: 1,
    group: "Anti-fake filters",
  },
  {
    key: "atr_pct_min",
    label: "ATR% min",
    kind: "float",
    min: 0,
    max: 5,
    step: 0.05,
    group: "Anti-fake filters",
  },
  {
    key: "cooldown_bars",
    label: "Cooldown bars after entry",
    kind: "int",
    min: 0,
    max: 500,
    step: 1,
    group: "Anti-fake filters",
  },
  {
    key: "one_way_lock",
    label: "Lock direction until opposite cross",
    kind: "bool",
    group: "Anti-fake filters",
  },
  {
    key: "ob_len",
    label: "OB swing lookback",
    kind: "int",
    min: 3,
    max: 200,
    step: 1,
    group: "Order blocks (TP)",
  },
  {
    key: "ob_lookback",
    label: "Draw last N OBs per side",
    kind: "int",
    min: 0,
    max: 10,
    step: 1,
    group: "Order blocks (TP)",
  },
  {
    key: "ob_use_body",
    label: "Use candle body for OB bounds",
    kind: "bool",
    group: "Order blocks (TP)",
  },
  {
    key: "stall_bars",
    label: "Bars to stall inside OB to TP",
    kind: "int",
    min: 1,
    max: 20,
    step: 1,
    group: "Order blocks (TP)",
  },
  {
    key: "min_stall_gap",
    label: "Min bars between stall marks",
    kind: "int",
    min: 0,
    max: 500,
    step: 1,
    group: "Order blocks (TP)",
  },
  {
    key: "marker_mode",
    label: "OB marker mode",
    kind: "select",
    options: ["Off", "Important only", "Debug – inside any OB"],
    group: "Order blocks (TP)",
  },
  { key: "show_ob", label: "Draw OB zones", kind: "bool", group: "Display" },
  { key: "show_raw", label: "Raw crosses (◆)", kind: "bool", group: "Display" },
  {
    key: "show_filtered",
    label: "Filtered entries (▲/▼)",
    kind: "bool",
    group: "Display",
  },
  {
    key: "show_tp",
    label: "Take-profit marks (TP)",
    kind: "bool",
    group: "Display",
  },
  {
    key: "color_candles",
    label: "Colour candles by trend",
    kind: "bool",
    group: "Display",
  },
];

/** Settings saved on the server may be old or partial: keep known keys with valid values. */
export function cleanSettings(
  raw: Record<string, unknown> | null | undefined,
): BayesSettings {
  const out: BayesSettings = { ...DEFAULTS };
  if (!raw) return out;
  for (const f of FIELDS) {
    const v = raw[f.key];
    if (f.kind === "bool" && typeof v === "boolean")
      (out as unknown as Record<string, unknown>)[f.key] = v;
    else if (
      (f.kind === "int" || f.kind === "float") &&
      typeof v === "number" &&
      Number.isFinite(v)
    ) {
      const n = Math.min(
        f.max,
        Math.max(f.min, f.kind === "int" ? Math.round(v) : v),
      );
      (out as unknown as Record<string, unknown>)[f.key] = n;
    } else if (
      f.kind === "select" &&
      typeof v === "string" &&
      f.options.includes(v)
    )
      (out as unknown as Record<string, unknown>)[f.key] = v;
  }
  return out;
}

/** Bars before the slowest average (a double EMA of `length`) plus the `gap` look-back are
 * valid; before that the signals differ from a chart with longer history. */
export const warmupBars = (s: BayesSettings) => 3 * s.length + s.gap + 10;

export interface OrderBlock {
  side: "bull" | "bear";
  top: number;
  btm: number;
  loc: number; // epoch seconds of the OB candle
  breaker: boolean;
}

export interface BayesResult {
  posterior: Series;
  candleColor: string[];
  rawLong: boolean[];
  rawShort: boolean[];
  longEntry: boolean[];
  shortEntry: boolean[];
  tpLong: boolean[];
  tpShort: boolean[];
  zones: OrderBlock[]; // as drawn on the last bar
  table: { posterior: number; now: "up" | "down" | "mixed"; rows: [string, number, number][] } | null;
}

const COLOR_UP = hex("#0fac16");
const COLOR_DN = hex("#c51212");
export const CHART_BG = "#18202b";

/** Pine's sig(): a 0..1 ladder of how far `source` sits above `src` g..g-9 bars ago, EMA(4). */
function sig(source: Series, src: Series, g: number): Series {
  const raw = source.map((s, i) => {
    for (let k = 0; k <= 9; k++) if (s >= at(src, i, g - k)) return 1 - k / 10;
    return 0;
  });
  return ema(raw, 4);
}

function adx(high: Series, low: Series, close: Series, len: number): Series {
  const tr = rma(trueRange(high, low, close), len);
  const up = change(high);
  const dn = change(low).map((v) => -v);
  const plusDM = up.map((u, i) => (isNa(u) || u <= 0 || u <= dn[i]! ? 0 : u));
  const minusDM = dn.map((d, i) => (isNa(d) || d <= 0 || d <= up[i]! ? 0 : d));
  const pr = rma(plusDM, len);
  const mr = rma(minusDM, len);
  const dx = pr.map((_, i) => {
    const p = (100 * pr[i]!) / tr[i]!;
    const m = (100 * mr[i]!) / tr[i]!;
    return (100 * Math.abs(p - m)) / Math.max(p + m, 1e-10);
  });
  return rma(dx, len);
}

const MAX_OBS = 500; // deeper entries never reach the front of the list in practice

const way = (up: boolean, down: boolean): "up" | "down" | "mixed" =>
  (up ? "up" : down ? "down" : "mixed");

export function computeBayes(
  bars: BayesBar[],
  s: BayesSettings,
  background: string = CHART_BG,
): BayesResult {
  const N = bars.length;
  const open = bars.map((b) => b.open);
  const high = bars.map((b) => b.high);
  const low = bars.map((b) => b.low);
  const close = bars.map((b) => b.close);
  const vol = bars.map((b) => b.volume);
  const source = bars.map((b) => (b.high + b.low + b.close) / 3); // hlc3

  // ---- Bayesian core
  const L = s.length;
  const emaS = ema(source, L);
  const smaS = sma(source, L);
  const emaSS = ema(emaS, L);
  const demaS = ema(
    emaS.map((v, i) => 2 * v - emaSS[i]!),
    L,
  );
  const vwmaS = vwma(source, vol, L);
  const lf = Math.max(1, L - s.gap_length);
  const emaF = ema(source, lf);
  const smaF = sma(source, lf);
  const emaFF = ema(emaF, lf);
  const demaF = ema(
    emaF.map((v, i) => 2 * v - emaFF[i]!),
    lf,
  );
  const vwmaF = vwma(source, vol, lf);

  const fast = [
    sig(source, emaF, s.gap),
    sig(source, smaF, s.gap),
    sig(source, demaF, s.gap),
    sig(source, vwmaF, s.gap),
  ];
  const slow = [
    sig(source, emaS, s.gap),
    sig(source, smaS, s.gap),
    sig(source, demaS, s.gap),
    sig(source, vwmaS, s.gap),
  ];
  const posterior = source.map((_, i) => {
    const pu = (slow[0]![i]! + slow[1]![i]! + slow[2]![i]! + slow[3]![i]!) / 4;
    const lu = (fast[0]![i]! + fast[1]![i]! + fast[2]![i]! + fast[3]![i]!) / 4;
    const p = (pu * lu) / (pu * lu + (1 - pu) * (1 - lu));
    return isNa(p) ? 0 : p;
  });

  // ---- gates
  const e20 = ema(close, 20);
  const e74 = ema(close, 74);
  const e150 = ema(close, 150);
  const adxv = adx(high, low, close, s.adx_len);
  const atrv = rma(trueRange(high, low, close), s.atr_len);

  const upper = s.bayes_thr + (s.use_hysteresis ? s.hyst_margin : 0);
  const lower = s.bayes_thr - (s.use_hysteresis ? s.hyst_margin : 0);
  const sinceNotAbove = barssince(posterior.map((p) => p <= upper));
  const sinceNotBelow = barssince(posterior.map((p) => p >= lower));

  // ---- order-block swings and lists (stateful, bar by bar)
  const maxOB = bars.map((b) =>
    s.ob_use_body ? Math.max(b.close, b.open) : b.high,
  );
  const minOB = bars.map((b) =>
    s.ob_use_body ? Math.min(b.close, b.open) : b.low,
  );
  const hi = highest(high, s.ob_len);
  const lo = lowest(low, s.ob_len);
  let os = 0;
  let prevOs = NaN;
  let topy = NaN;
  let topx = NaN;
  let btmy = NaN;
  let btmx = NaN;
  const bull: OrderBlock[] = [];
  const bear: OrderBlock[] = [];

  // ---- outputs and state
  const rawLong: boolean[] = new Array(N).fill(false);
  const rawShort: boolean[] = new Array(N).fill(false);
  const longEntry: boolean[] = new Array(N).fill(false);
  const shortEntry: boolean[] = new Array(N).fill(false);
  const tpLong: boolean[] = new Array(N).fill(false);
  const tpShort: boolean[] = new Array(N).fill(false);
  let lastSignalBar = NaN;
  let dirLock = 0;
  let posState = 0;
  let prevLongExpr = false;
  let prevShortExpr = false;
  let stallLong = 0;
  let stallShort = 0;
  let prevLongHold = false;
  let prevShortHold = false;
  let lastStallMark = NaN;

  for (let i = 0; i < N; i++) {
    const p = posterior[i]!;
    rawLong[i] = crossover(posterior, s.bayes_thr, i);
    rawShort[i] = crossunder(posterior, s.bayes_thr, i);

    const stackLong =
      e20[i]! > e74[i]! && e74[i]! > e150[i]! && close[i]! > e20[i]!;
    const stackShort =
      e20[i]! < e74[i]! && e74[i]! < e150[i]! && close[i]! < e20[i]!;
    const slope = e74[i]! - at(e74, i, s.slope_len);
    const adxOk = adxv[i]! >= s.adx_min;
    const atrOk = (atrv[i]! / close[i]!) * 100 >= s.atr_pct_min;
    const longHold = s.use_hysteresis
      ? sinceNotAbove[i]! > s.confirm_bars - 1
      : p > s.bayes_thr;
    const shortHold = s.use_hysteresis
      ? sinceNotBelow[i]! > s.confirm_bars - 1
      : p < s.bayes_thr;
    const cooldownOk =
      isNa(lastSignalBar) || i - lastSignalBar > s.cooldown_bars;
    const gates =
      (!s.use_adx_gate || adxOk) && (!s.use_atr_gate || atrOk) && cooldownOk;
    // entry trigger: with hysteresis the bar the hold is first confirmed (posterior beyond the
    // band for confirm_bars bars), else the raw cross (as the Pine script)
    const longTrig = s.use_hysteresis ? longHold && !prevLongHold : rawLong[i]!;
    const shortTrig = s.use_hysteresis
      ? shortHold && !prevShortHold
      : rawShort[i]!;
    prevLongHold = longHold;
    prevShortHold = shortHold;
    const longBase =
      longTrig &&
      (!s.use_trend_stack || stackLong) &&
      (!s.use_slope_gate || slope > 0) &&
      gates;
    const shortBase =
      shortTrig &&
      (!s.use_trend_stack || stackShort) &&
      (!s.use_slope_gate || slope < 0) &&
      gates;
    if (longBase || shortBase) lastSignalBar = i;

    const neutral =
      crossover(posterior, 0.5, i) || crossunder(posterior, 0.5, i);
    if (neutral) dirLock = 0;
    const longExpr = longBase && (!s.one_way_lock || dirLock <= 0);
    const shortExpr = shortBase && (!s.one_way_lock || dirLock >= 0);
    longEntry[i] = longExpr && !prevLongExpr;
    shortEntry[i] = shortExpr && !prevShortExpr;
    prevLongExpr = longExpr;
    prevShortExpr = shortExpr;
    if (longEntry[i]) dirLock = 1;
    if (shortEntry[i]) dirLock = -1;
    if (longEntry[i]) posState = 1;
    if (shortEntry[i]) posState = -1;
    if (neutral) posState = 0;
    const inferDir =
      posState !== 0
        ? posState
        : p > s.bayes_thr + s.hyst_margin
          ? 1
          : p < s.bayes_thr - s.hyst_margin
            ? -1
            : 0;

    // swings
    os =
      at(high, i, s.ob_len) > hi[i]!
        ? 0
        : at(low, i, s.ob_len) < lo[i]!
          ? 1
          : os;
    if (os === 0 && prevOs !== 0) {
      topy = at(high, i, s.ob_len);
      topx = i - s.ob_len;
    }
    if (os === 1 && prevOs !== 1) {
      btmy = at(low, i, s.ob_len);
      btmx = i - s.ob_len;
    }
    prevOs = os;

    // build order blocks
    if (close[i]! > nz(topy) && !isNa(topy)) {
      let minima = at(maxOB, i, 1);
      let maxima = at(minOB, i, 1);
      let loc = i >= 1 ? bars[i - 1]!.time : NaN;
      const end = i - nz(topx, i) - 1;
      for (let k = 1; k <= end; k++) {
        minima = Math.min(at(minOB, i, k), minima);
        maxima = minima === at(minOB, i, k) ? at(maxOB, i, k) : maxima;
        loc = minima === at(minOB, i, k) ? bars[i - k]!.time : loc;
      }
      bull.unshift({
        side: "bull",
        top: maxima,
        btm: minima,
        loc,
        breaker: false,
      });
      if (bull.length > MAX_OBS) bull.pop();
    }
    if (close[i]! < nz(btmy) && !isNa(btmy)) {
      let minima = at(minOB, i, 1);
      let maxima = at(maxOB, i, 1);
      let loc = i >= 1 ? bars[i - 1]!.time : NaN;
      const end = i - nz(btmx, i) - 1;
      for (let k = 1; k <= end; k++) {
        maxima = Math.max(at(maxOB, i, k), maxima);
        minima = maxima === at(maxOB, i, k) ? at(minOB, i, k) : minima;
        loc = maxima === at(maxOB, i, k) ? bars[i - k]!.time : loc;
      }
      bear.unshift({
        side: "bear",
        top: maxima,
        btm: minima,
        loc,
        breaker: false,
      });
      if (bear.length > MAX_OBS) bear.pop();
    }

    // lifecycle
    for (let k = bull.length - 1; k >= 0; k--) {
      const e = bull[k]!;
      if (!e.breaker) {
        if (Math.min(close[i]!, open[i]!) < e.btm) e.breaker = true;
      } else if (close[i]! > e.top) bull.splice(k, 1);
    }
    for (let k = bear.length - 1; k >= 0; k--) {
      const e = bear[k]!;
      if (!e.breaker) {
        if (Math.max(close[i]!, open[i]!) > e.top) e.breaker = true;
      } else if (close[i]! < e.btm) bear.splice(k, 1);
    }

    // take-profit: stalling inside the newest opposite order block
    const bt = bear[0]?.top ?? NaN;
    const bb = bear[0]?.btm ?? NaN;
    const ut = bull[0]?.top ?? NaN;
    const ub = bull[0]?.btm ?? NaN;
    const debug = s.marker_mode === "Debug – inside any OB";
    const important = s.marker_mode === "Important only";
    const allowLong = debug || (important && inferDir === 1);
    const allowShort = debug || (important && inferDir === -1);
    const c = close[i]!;
    const inside = (top: number, btm: number) =>
      !isNa(top) && !isNa(btm) && c <= top && c >= btm;
    if (allowLong && inside(bt, bb) && c <= bt) {
      stallLong += 1;
      if (stallLong >= s.stall_bars) tpLong[i] = true;
    } else stallLong = 0;
    if (allowShort && inside(ut, ub) && c >= ub) {
      stallShort += 1;
      if (stallShort >= s.stall_bars) tpShort[i] = true;
    } else stallShort = 0;
    const gapOk = isNa(lastStallMark) || i - lastStallMark > s.min_stall_gap;
    const preLong =
      allowLong && stallLong === Math.max(1, s.stall_bars - 1) && gapOk;
    const preShort =
      allowShort && stallShort === Math.max(1, s.stall_bars - 1) && gapOk;
    if (preLong || preShort || tpLong[i] || tpShort[i]) lastStallMark = i;
  }

  // ---- candle colours (trend_col)
  // neutral candles take the chart background, as the Pine script uses chart.bg_color
  const bg = hex(background);
  const bg20: Rgba = hex(background, 20);
  const candleColor = posterior.map((p) => {
    if (p < s.bayes_thr - 0.02)
      return css(gradient(p, 0, s.bayes_thr - 0.02, COLOR_DN, bg20));
    if (p > s.bayes_thr + 0.02)
      return css(gradient(p, s.bayes_thr + 0.02, 1, bg20, COLOR_UP));
    return css(bg);
  });

  const zones: OrderBlock[] =
    s.show_ob && s.ob_lookback > 0
      ? [...bull.slice(0, s.ob_lookback), ...bear.slice(0, s.ob_lookback)]
      : [];
  const last = N - 1;
  const table =
    N === 0
      ? null
      : {
          posterior: posterior[last]!,
          now: way(
            close[last]! > e20[last]! && e20[last]! > e74[last]!,
            close[last]! < e20[last]! && e20[last]! < e74[last]!,
          ),
          rows: [
            ["SMA", slow[1]![last]!, fast[1]![last]!],
            ["EMA", slow[0]![last]!, fast[0]![last]!],
            ["DEMA", slow[2]![last]!, fast[2]![last]!],
            ["VWMA", slow[3]![last]!, fast[3]![last]!],
          ] as [string, number, number][],
        };

  return {
    posterior,
    candleColor,
    rawLong,
    rawShort,
    longEntry,
    shortEntry,
    tpLong,
    tpShort,
    zones,
    table,
  };
}

/** An MA's chance of an up trend and of a down trend: "0.04 / 0.96". */
export function upDown(p: number): string {
  return Number.isFinite(p) ? `${p.toFixed(2)} / ${(1 - p).toFixed(2)}` : "—";
}
