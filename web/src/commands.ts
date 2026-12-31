import { BASE, navigate } from "./router";
import { post } from "./api";
import { canSpeak, listen, speak } from "./voice";
import { isIndic, toEnglish } from "./indic";
import { stepTextSize } from "./textSize";
import { setOne } from "./oneSignal";

// Jarvis screen commands: "open BTC 7 minute chart full screen with trendlines",
// "go to positions". Read in the browser (no AI, instant), before a question goes to Jarvis.
// Only clear commands match: a verb (open / show / bring / go to ...) and a target (a chart,
// a timeframe or a page). Questions ("why no BTC trades today?") are never commands.
// Hindi and Kannada (in their scripts) are read through indic.ts into the same English words;
// what Jarvis says back ("Opening …", "Did you mean …?") is in the owner's language (sayIn).

export type Overlays = { trend?: boolean; zones?: boolean; va?: boolean; ob?: boolean; smc?: boolean; big?: boolean; strong?: boolean; patterns?: boolean; macd?: boolean; box?: boolean; one?: boolean };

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
  | { kind: "page"; path: string; say: string }
  | { kind: "text"; by: -1 | 0 | 1; say: string };

/** The chart page's own switches (Charts.tsx), set before the chart opens. */
export const OVERLAY_KEYS: Record<Exclude<keyof Overlays, "one">, string> = {
  trend: "ta.chart.trendlines",
  zones: "ta.chart.zones",
  va: "ta.chart.va",
  ob: "ta.chart.ob",
  smc: "ta.chart.smc",
  big: "ta.chart.big",
  strong: "ta.chart.strong",
  patterns: "ta.chart.patterns",
  macd: "ta.chart.macd",
  box: "ta.chart.box",
};

const RESOLUTIONS = ["1m", "5m", "7m", "10m", "15m", "30m", "1h", "2h", "4h", "1d"];

const SYMBOLS: [RegExp, string][] = [
  [/\b(btc|bitcoin|btcusd|bit coin)\b/, "BTCUSD"],
  [/\b(gold|xau|xaut|xautusd|xauusd)\b/, "XAUTUSD"],
];

const PAGES: [RegExp, string, string][] = [
  [/\bweekly review\b|\breview (page|screen|tab)\b/, "/review", "weekly review"],
  [/\b(dashboard|home|main screen|overview)\b/, "/", "dashboard"],
  [/\bpositions?\b/, "/positions", "positions"],
  [/\b(trade history|closed trades|my trades|past trades|history|p ?& ?l|pnl)\b/, "/history", "history"],
  [/\borders?\b/, "/orders", "orders"],
  [/\b(news|calendar)\b/, "/news", "news"],
  [/\bjournal\b/, "/journal", "journal"],
  [/\bstrateg(y|ies)\b/, "/strategies", "strategies"],
  [/\bmulti ?-?charts?\b/, "/multichart", "multi chart"],
  [/\brisk\b/, "/risk", "risk"],
  [/\bsettings?\b/, "/settings", "settings"],
  [/\b(bot|bots)\b/, "/bot", "bot"],
  [/\bjarvis\b/, "/jarvis", "Jarvis"],
  [/\baudit\b/, "/audit", "audit"],
  [/\bserver\b/, "/server", "server"],
  [/\b(trade|trading) (screen|page|tab)\b|\border ticket\b/, "/trade", "trade"],
];

const VERB =
  /\b(open|show|bring|display|pull up|pull|go to|goto|go back to|take me to|take me|switch to|change to|load|launch|view|plot|draw|put|add|navigate to|jump to|give me|let me see|i want to see|i wanna see|can i see|can i get|move to|dikhao|dikha do|dikhana|dikhaiye|kholo|khol do|kholiye|lagao|laga do|chalao|le chalo)\b/;
const QUESTION =
  /^(why|what|how|when|where|who|should|is|are|can|could|would|do|does|did|will|explain|tell|which|kya|kyun|kaise)\b/;
/** Polite requests that are commands, not questions: "can I see the gold chart" */
const POLITE =
  /^(can|could|would) (you|i|we) (please )?(open|show|see|get|bring|pull up|display|load|draw|plot|go to|take me)\b|^kya (tum|aap) .*\b(open|show|put|draw)\b/;

const NUM: Record<string, number> = {
  one: 1, a: 1, an: 1, two: 2, three: 3, four: 4, five: 5, seven: 7, ten: 10, fifteen: 15, thirty: 30,
};

/** "7 minute", "7 mins", "7m", "seven minute", "1 hour", "4h", "hourly", "daily" -> "7m" / "1h" / "1d". */
export function timeframeOf(t: string): string | null {
  if (/\b(daily|1 ?day|one day|1d|day chart)\b/.test(t)) return "1d";
  if (/\b(half (an )?hour|half hourly)\b/.test(t)) return "30m";
  if (/\b(4 ?hourly|four hourly)\b/.test(t)) return "4h";
  if (/\bhourly\b/.test(t)) return "1h";
  const m = t.match(
    /\b(\d{1,2}|one|a|an|two|three|four|five|seven|ten|fifteen|thirty)[ -]?(m|min|mins|minute|minutes|minit|h|hr|hrs|hour|hours|ghanta|ghante)\b/,
  );
  if (!m) return null;
  const n = /^\d+$/.test(m[1]!) ? Number(m[1]) : (NUM[m[1]!] ?? 0);
  const res = `${n}${/^(h|g)/.test(m[2]!) ? "h" : "m"}`;
  return RESOLUTIONS.includes(res) ? res : null;
}

function wants(t: string, word: RegExp): boolean | undefined {
  if (!word.test(t)) return undefined;
  const hide = new RegExp(`\\b(hide|remove|without|no|turn off|switch off|hatao|band karo)\\b[\\w\\s]{0,12}${word.source}`);
  return !hide.test(t) && !new RegExp(`${word.source}[\\w\\s]{0,6}\\b(hatao|band karo|off|no)\\b`).test(t);
}

function normalize(raw: string): string {
  return toEnglish(raw)
    .replace(/[’']/g, "'")
    .replace(/[.,!?।"“”]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^(jarvis|monkey|hey jarvis|hey monkey|ok jarvis|ok monkey|please|hey|ok|okay)\s+/, "")
    .replace(/^(please|can you|could you|would you)\s+(?=(open|show|bring|display|pull|load|draw|plot|go|take|launch|switch|put|add)\b)/, "")
    .replace(/\s+please$/, "");
}

/** Words a verb-less screen phrase is made of ("BTC ka 7 minute chart", "positions page",
 * "trendlines on gold"): anything else ("btc chart looks weak") is a remark for Jarvis. */
const PHRASE_WORDS = new Set(
  (
    "the a an my me of on for with and in ka ki ke wala vala par pe aur bhi now please full screen big bada chart charts graph " +
    "candles candle candlestick candlesticks page screen tab section view trend trendline trendlines line lines tl tls " +
    "auto zone zones supply demand value area vah poc volume profile order orders block blocks ob signals sup res support " +
    "clean simple one single signal bit coin resistance s r minute minutes min mins m h hr hrs hour hours hourly daily day ghanta ghante minit half"
  ).split(" "),
);
function screenPhrase(t: string): boolean {
  const words = t.split(" ");
  if (words.length > 7) return false;
  return words.every(
    (w) =>
      PHRASE_WORDS.has(w) ||
      /^\d{1,2}(m|h|d|hr|hrs|min|mins)?$/.test(w) ||
      /^(one|two|three|four|five|seven|ten|fifteen|thirty)$/.test(w) ||
      SYMBOLS.some(([re]) => re.test(w)) ||
      PAGES.some(([re]) => re.test(w)) ||
      /^(p|&|pnl|multi|multichart|multicharts|trade|trading|history|news)$/.test(w),
  );
}

/** "bigger text", "increase the font size", "make the letters smaller", "normal text". */
const TEXT_WORD = /\b(font|fonts|text|letters?)\b/;
function textCommand(t: string): Command | null {
  if (!TEXT_WORD.test(t) || t.split(" ").length > 10 || /^(why|what|how|when|who|did|does|is|are)\b/.test(t)) return null;
  const by = /\b(normal|reset|default|usual)\b/.test(t) ? 0
    : /\b(bigger|big|larger|large|increase|enlarge|up)\b/.test(t) ? 1
    : /\b(smaller|small|decrease|reduce|down)\b/.test(t) ? -1 : null;
  return by === null ? null : { kind: "text", by, say: by === 0 ? "Text size back to normal" : by > 0 ? "Text is bigger" : "Text is smaller" };
}

const TREND_WORD = /(trend ?lines?|\btls?\b|auto ?trend|trend)/;
const TREND_LINES = /(trend ?lines?|\btls?\b)/; // "trend" alone is a question about the trend

/** What a sentence asks to see. `strict`: only a clear command (a verb, a polite request, or a
 * strong screen word); otherwise any target counts (a guess to confirm). */
function readCommand(raw: string, strict: boolean): Command | null {
  const t = normalize(raw);
  if (!t || t.split(" ").length > (strict ? 16 : 10)) return null;
  if (strict) {
    const text = textCommand(t);
    if (text) return text;
  }
  const polite = POLITE.test(t);
  const hiding = /^hide\b/.test(t); // "hide the macd": a command for a chart layer only
  const verb = hiding || VERB.test(t);
  // Hindi / Kannada put the question word anywhere ("ಬಿಟ್‌ಕಾಯಿನ್ ಟ್ರೆಂಡ್ ಏನು" = "btc trend what")
  const question =
    (QUESTION.test(t) || (isIndic(raw) && !verb && /\b(why|how|how much|when|where|what|kya|kyun|kaise)\b/.test(t))) && !polite;
  let res = timeframeOf(t);
  if (!res && !strict) {
    // a guess may read a bare number as minutes: "gold 15", "the 5 chart"
    const n = t.match(/\b(?:btc|bitcoin|gold|xau|the) (\d{1,2})\b|\b(\d{1,2}) (?:chart|graph)\b/);
    const m = n ? `${n[1] ?? n[2]}m` : null;
    if (m && RESOLUTIONS.includes(m)) res = m;
  }
  const full = /\b(full ?screen|maximi[sz]e|big chart|bada chart)\b|\bfull\b(?=(?: \S+){0,3} (?:chart|graph)\b)/.test(t);
  const chartWord = /\b(chart|charts|graph|candles?|candlesticks?)\b/.test(t) && !/\bmulti ?-?charts?\b/.test(t);
  const pageWord = /\b(page|screen|tab|section)\b/.test(t) && !/\bfull ?screen\b/.test(t);
  const linesWord = TREND_LINES.test(t);
  if (strict) {
    if (question) return null;
    // no verb: only strong screen words ("BTC 7 minute chart", "positions page", "trendlines on gold")
    if (!verb && !polite && (!(chartWord || res || full || linesWord || pageWord) || !screenPhrase(t))) return null;
  } else {
    // a guess never takes a real question ("what's the btc trend", "why …"): those are facts
    // or thoughts for Jarvis; only "is / are / can / where …" may be a screen asked oddly
    if (/^(why|what|what's|whats|how|when|who|should|explain|tell|which|kya|kyun|kaise|do|does|did|will)\b/.test(t)) return null;
    if (!chartWord && !res && !full && !linesWord && !pageWord) return null;
  }

  const overlays: Overlays = {};
  const trend = wants(t, strict && !verb && !polite ? TREND_LINES : TREND_WORD);
  const zones = wants(t, /(zones?|supply|demand|support and resistance|sup ?res|s ?r zones?)/);
  const va = wants(t, /(value area|vah|poc|volume profile)/);
  const ob = wants(t, /(order ?blocks?|ob signals?)/);
  const smc = wants(t, /\b(smc|smart money|fair value gaps?|fvgs?|change of character|choch|break of structure|bos|liquidity sweeps?)\b/);
  const big = wants(t, /\b(big (orders?|buyers?|sellers?|trades?|players?)|large (orders?|buyers?|sellers?|trades?)|whales?|(order|buy|sell) walls?|walls?)\b/);
  const strong = wants(t, /\b(strong (signals?|alerts?|calls?)|calm (month )?(signals?|alerts?|calls?))\b/);
  const patterns = wants(t, /\b((chart |reversal )?patterns?|(double|triple) (tops?|bottoms?)|head and shoulders?|wedges?)\b/);
  const macd = wants(t, /\bmacd\b/);
  const box = wants(t, /\b(trade|profit|risk|target|entry|green and red) box(es)?\b/);
  // "one signal", "clean chart", "hide the noise"; "show everything" brings the layers back
  const one = /\bhide (the |all (the )?)?(noise|everything|layers|signals|arrows)\b/.test(t)
    ? true
    : /\bshow (everything|all (the |my )?(layers|signals|arrows))\b/.test(t)
      ? false
      : wants(t, /\b((one|single) signal|(clean|simple) (chart|view))\b/);
  if (one !== undefined) overlays.one = one;
  // "plot / draw trendlines": Jarvis draws its own lines (kept as drawings); "show trendlines"
  // or "auto trend": the chart's automatic lines
  const draw = !!trend && /\b(plot|draw|put|add|lagao|laga do|bana do|banao|mark)\b/.test(t) && !/auto ?trend/.test(t);
  if (trend !== undefined && !draw) overlays.trend = trend;
  if (zones !== undefined) overlays.zones = zones;
  if (va !== undefined) overlays.va = va;
  if (ob !== undefined) overlays.ob = ob;
  if (smc !== undefined) overlays.smc = smc;
  if (big !== undefined) overlays.big = big;
  if (strong !== undefined) overlays.strong = strong;
  if (patterns !== undefined) overlays.patterns = patterns;
  if (macd !== undefined) overlays.macd = macd;
  if (box !== undefined) overlays.box = box;
  if (hiding && !Object.keys(overlays).length) return null;
  const symbol = SYMBOLS.find(([re]) => re.test(t))?.[1] ?? null;
  const page = PAGES.find(([re]) => re.test(t));

  // a page named with "page / screen / tab" (or with a verb) beats a chart only when no chart
  // word is there: "open orders page", "go to positions"
  if (page && !chartWord && !res && !full && !draw && !Object.keys(overlays).length) {
    if (!verb && !polite && !pageWord) return null; // "positions?" is a fact for the quick answers
    return { kind: "page", path: page[1], say: `Opening ${page[2]}` };
  }
  if (chartWord || res || full || draw || Object.keys(overlays).length > 0 || (symbol && (verb || polite || !strict))) {
    return chartCommand({ symbol: symbol ?? "BTCUSD", res, full, overlays, draw });
  }
  return null;
}

/** The chart command and what Jarvis says about it. */
export function chartCommand(c: { symbol: string; res: string | null; full: boolean; overlays: Overlays; draw: boolean }): Command {
  const name = c.symbol === "XAUTUSD" ? "gold" : "BTC";
  const bits = [
    `Opening the ${name}${c.res ? ` ${c.res}` : ""} chart${c.full ? " full screen" : ""}`,
    ...(c.draw ? ["drawing trendlines"] : []),
    ...Object.entries(c.overlays).map(
      ([k, on]) => k === "one" ? (on ? "with one signal only" : "with all your layers") : `${on ? "with" : "without"} ${{ trend: "trendlines", zones: "zones", va: "value area", ob: "order blocks", smc: "smart money", big: "big orders", strong: "strong signals", patterns: "reversal patterns", macd: "the MACD", box: "the trade box" }[k]}`,
    ),
  ];
  return { kind: "chart", ...c, say: bits.join(", ") };
}

const PAGE_SAY: Record<string, { hi: string; kn: string }> = {
  "/": { hi: "डैशबोर्ड", kn: "ಡ್ಯಾಶ್‌ಬೋರ್ಡ್" },
  "/positions": { hi: "पोजीशन", kn: "ಪೊಸಿಷನ್" },
  "/history": { hi: "हिस्ट्री", kn: "ಹಿಸ್ಟರಿ" },
  "/orders": { hi: "ऑर्डर", kn: "ಆರ್ಡರ್" },
  "/news": { hi: "न्यूज़", kn: "ನ್ಯೂಸ್" },
  "/journal": { hi: "जर्नल", kn: "ಜರ್ನಲ್" },
  "/strategies": { hi: "स्ट्रैटेजी", kn: "ಸ್ಟ್ರಾಟಜಿ" },
  "/review": { hi: "साप्ताहिक रिव्यू", kn: "ವಾರದ ರಿವ್ಯೂ" },
  "/multichart": { hi: "मल्टी चार्ट", kn: "ಮಲ್ಟಿ ಚಾರ್ಟ್" },
  "/risk": { hi: "रिस्क", kn: "ರಿಸ್ಕ್" },
  "/settings": { hi: "सेटिंग्स", kn: "ಸೆಟ್ಟಿಂಗ್ಸ್" },
  "/bot": { hi: "बॉट", kn: "ಬಾಟ್" },
  "/jarvis": { hi: "जार्विस", kn: "ಜಾರ್ವಿಸ್" },
  "/audit": { hi: "ऑडिट", kn: "ಆಡಿಟ್" },
  "/server": { hi: "सर्वर", kn: "ಸರ್ವರ್" },
  "/trade": { hi: "ट्रेड", kn: "ಟ್ರೇಡ್" },
};
const LAYER_SAY: Record<keyof Overlays, { hi: string; kn: string }> = {
  trend: { hi: "ट्रेंडलाइन", kn: "ಟ್ರೆಂಡ್‌ಲೈನ್" },
  zones: { hi: "ज़ोन", kn: "ಜೋನ್" },
  va: { hi: "वैल्यू एरिया", kn: "ವ್ಯಾಲ್ಯೂ ಏರಿಯಾ" },
  ob: { hi: "ऑर्डर ब्लॉक", kn: "ಆರ್ಡರ್ ಬ್ಲಾಕ್" },
  smc: { hi: "स्मार्ट मनी", kn: "ಸ್ಮಾರ್ಟ್ ಮನಿ" },
  big: { hi: "बड़े ऑर्डर", kn: "ದೊಡ್ಡ ಆರ್ಡರ್" },
  strong: { hi: "स्ट्रॉन्ग सिग्नल", kn: "ಸ್ಟ್ರಾಂಗ್ ಸಿಗ್ನಲ್" },
  patterns: { hi: "रिवर्सल पैटर्न", kn: "ರಿವರ್ಸಲ್ ಪ್ಯಾಟರ್ನ್" },
  macd: { hi: "MACD", kn: "MACD" },
  box: { hi: "ट्रेड बॉक्स", kn: "ಟ್ರೇಡ್ ಬಾಕ್ಸ್" },
  one: { hi: "सिर्फ़ एक सिग्नल", kn: "ಒಂದೇ ಸಿಗ್ನಲ್" },
};

/** "hi" / "kn" for a speech language ("hi-IN"), else "en". */
export function langOf(bcp: string | undefined): "en" | "hi" | "kn" {
  const b = (bcp ?? "").slice(0, 2);
  return b === "hi" || b === "kn" ? b : "en";
}

const TEXT_SAY = {
  hi: ["अक्षर छोटे कर दिए", "अक्षर सामान्य कर दिए", "अक्षर बड़े कर दिए"],
  kn: ["ಅಕ್ಷರ ಚಿಕ್ಕದಾಗಿದೆ", "ಅಕ್ಷರ ಸಾಮಾನ್ಯ ಗಾತ್ರಕ್ಕೆ ಬಂದಿದೆ", "ಅಕ್ಷರ ದೊಡ್ಡದಾಗಿದೆ"],
};

/** What the command opens, in Hindi / Kannada ("गोल्ड का 15m चार्ट फुल स्क्रीन में"). */
function whatIn(c: Exclude<Command, { kind: "text" }>, l: "hi" | "kn"): string {
  if (c.kind === "page") return `${PAGE_SAY[c.path]?.[l] ?? c.path} ${l === "hi" ? "पेज" : "ಪೇಜ್"}`;
  const name = c.symbol === "XAUTUSD" ? (l === "hi" ? "गोल्ड" : "ಚಿನ್ನದ") : l === "hi" ? "BTC" : "BTC";
  const bits = [l === "hi" ? `${name} का${c.res ? ` ${c.res}` : ""} चार्ट` : `${name}${c.res ? ` ${c.res}` : ""} ಚಾರ್ಟ್`];
  if (c.full) bits.push(l === "hi" ? "फुल स्क्रीन में" : "ಫುಲ್ ಸ್ಕ್ರೀನ್‌ನಲ್ಲಿ");
  for (const [k, on] of Object.entries(c.overlays) as [keyof Overlays, boolean][]) {
    const n = LAYER_SAY[k][l];
    bits.push(l === "hi" ? `${n} ${on ? "के साथ" : "के बिना"}` : `${n} ${on ? "ಜೊತೆ" : "ಇಲ್ಲದೆ"}`);
  }
  if (c.draw) bits.push(l === "hi" ? "ट्रेंडलाइन बनाकर" : "ಟ್ರೆಂಡ್‌ಲೈನ್ ಬರೆದು");
  return bits.join(", ");
}

/** What Jarvis says when it runs the command, in the owner's language. */
export function sayIn(c: Command, bcp?: string): string {
  const l = langOf(bcp);
  if (l === "en") return c.say;
  if (c.kind === "text") return TEXT_SAY[l][c.by + 1]!;
  return l === "hi" ? `${whatIn(c, l)} खोल रहा हूँ` : `${whatIn(c, l)} ತೆರೆಯುತ್ತಿದ್ದೇನೆ`;
}

/** "Did you mean …?" in the owner's language (written; `spoken` adds "say yes or no"). */
export function askIn(c: Command, bcp?: string, spoken = false): string {
  const l = langOf(bcp);
  if (c.kind === "text") return c.say; // always a clear command: never asked
  if (l === "hi") return `क्या ${whatIn(c, l)} खोलूँ?${spoken ? " हाँ या ना बोलिए।" : ""}`;
  if (l === "kn") return `${whatIn(c, l)} ತೆರೆಯಲೇ?${spoken ? " ಹೌದು ಅಥವಾ ಇಲ್ಲ ಎಂದು ಹೇಳಿ." : ""}`;
  return `Did you mean: ${c.say.replace(/^Opening/, "open")}?${spoken ? " Say yes or no." : ""}`;
}

/** A screen command in what was typed or said, or null for a question for Jarvis. */
export function parseCommand(raw: string): Command | null {
  return readCommand(raw, true);
}

/** A best guess at a screen command for a short sentence that is not a clear one ("can we look
 * at gold 15", "positions?"): offered as "Did you mean …?", never run on its own. */
export function guessCommand(raw: string): Command | null {
  if (parseCommand(raw)) return null;
  return readCommand(raw, false);
}

/** Yes / no to "Did you mean …?" (English, Hindi and Kannada: ಹೌದು / ಇಲ್ಲ come in as yes / no). */
export function yesNo(raw: string): "yes" | "no" | null {
  const t = normalize(raw);
  if (/^(yes|yeah|yep|yup|sure|ok|okay|do it|go ahead|open it|correct|right|haan|ha|han|ji|haan ji|theek hai|thik hai)\b/.test(t)) return "yes";
  if (/^(no|nope|nah|don't|do not|cancel|wrong|nahi|nahin|na)\b/.test(t)) return "no";
  return null;
}

/** A command from Jarvis's fallback reader (the server's small model). */
export interface ScreenFields {
  kind: "chart" | "page";
  symbol?: string | null;
  res?: string | null;
  full?: boolean;
  draw?: boolean;
  overlays?: Overlays;
  path?: string | null;
}
export function commandFrom(f: ScreenFields): Command | null {
  if (f.kind === "page") {
    const page = PAGES.find(([, path]) => path === f.path);
    return page ? { kind: "page", path: page[1], say: `Opening ${page[2]}` } : null;
  }
  const symbol = f.symbol === "XAUTUSD" ? "XAUTUSD" : "BTCUSD";
  const res = f.res && RESOLUTIONS.includes(f.res) ? f.res : null;
  return chartCommand({ symbol, res, full: !!f.full, overlays: f.overlays ?? {}, draw: !!f.draw });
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
      if (k === "one") setOne(on);
      else store.setItem(OVERLAY_KEYS[k], on ? "1" : "0");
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
  if (c.kind === "text") {
    stepTextSize(c.by);
    if (opts.speakIt && canSpeak()) speak(sayIn(c, opts.lang), { lang: opts.lang, onBlocked: opts.onBlocked });
    return;
  }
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
    speak(sayIn(c, opts.lang), { lang: opts.lang, onEnd: go, onBlocked: opts.onBlocked });
    setTimeout(go, 3000);
    return;
  }
  if (talk) speak(sayIn(c, opts.lang), { lang: opts.lang, onBlocked: opts.onBlocked });
  go();
}

/** "Did you mean …?" out loud: Jarvis asks, then listens once for yes / no. */
export function confirmByVoice(
  c: Command,
  opts: { lang?: string; onAnswer: (a: "yes" | "no" | null) => void; onBlocked?: () => void },
): void {
  let done = false;
  const finish = (a: "yes" | "no" | null) => {
    if (done) return;
    done = true;
    opts.onAnswer(a);
  };
  const hear = () => {
    const r = listen({
      lang: opts.lang,
      onFinal: (t) => finish(yesNo(t)),
      onEnd: () => finish(null),
      onError: () => finish(null),
    });
    if (!r) finish(null);
  };
  const q = askIn(c, opts.lang, true);
  if (!canSpeak() || !speak(q, { lang: opts.lang, onEnd: hear, onBlocked: opts.onBlocked })) hear();
}

/** Wordings the free reader missed (a confirmed guess, or the small model's reading): kept on
 * the Jarvis screen so they can be added to the free reader. Never blocks the command. */
export function logScreenCommand(text: string, c: Command, how: "guess"): void {
  void post("/jarvis/screen-log", { text, command: c.say, how }).catch(() => undefined);
}
