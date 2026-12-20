import WORDS from "./indicWords.json";

// Hindi and Kannada to the English words the screen-command reader understands (the same list
// and rules as the server's engine/jarvis/indic.py). The browser writes what it hears in the
// language picked: Kannada in Kannada script, Hindi in Devanagari. Kannada joins endings to
// words (ಚಾರ್ಟನ್ನು = chart + "the"), so a word matches by its start, also without a final
// virama, which an ending drops.

const INDIC = /[\u0900-\u097F\u0C80-\u0CFF]/;
const VIRAMA = ["\u0ccd", "\u094d"];
const DIG = "०१२३४५६७८९೦೧೨೩೪೫೬೭೮೯";

export function norm(s: string): string {
  return s
    .toLowerCase()
    .replaceAll("\u200c", "")
    .replaceAll("\u200d", "")
    .replaceAll("\u093c", "")
    .replaceAll("\u0901", "\u0902")
    .replace(/[०-९೦-೯]/g, (d) => String(DIG.indexOf(d) % 10));
}

const raw = (WORDS as { words: Record<string, string> }).words;
const EXACT = new Map<string, string>();
const STEMS = new Map<string, string>();
for (const [k, v] of Object.entries(raw)) {
  if (k.startsWith("=") || ![...k].some((ch) => ch.charCodeAt(0) > 127)) EXACT.set(k.replace(/^=/, ""), v);
  else STEMS.set(k, v);
}
for (const [k, v] of [...STEMS]) {
  if (VIRAMA.includes(k.slice(-1)) && k.length > 3 && !STEMS.has(k.slice(0, -1))) STEMS.set(k.slice(0, -1), v);
}

export function word(w: string): string {
  const e = EXACT.get(w);
  if (e !== undefined) return e;
  if (!INDIC.test(w)) return w;
  let best = "";
  for (const k of STEMS.keys()) if (k.length > best.length && w.startsWith(k)) best = k;
  return best ? STEMS.get(best)! : w;
}

/** The sentence with each Hindi / Kannada word in English (unknown words kept). */
export function toEnglish(text: string): string {
  const t = norm(text);
  if (!INDIC.test(t) && !t.split(/\s+/).some((w) => EXACT.has(w))) return t;
  return t
    .split(/(\s+|[?!.,।:;"“”]+)/)
    .map((p) => (p && !/^\s+$/.test(p) ? word(p) : p))
    .join("");
}

export function isIndic(text: string): boolean {
  return INDIC.test(text);
}

const REPLY = (WORDS as unknown as { reply: { hi: string[]; kn: string[]; neutral: string[] } }).reply;
const HI = new Set(REPLY.hi);
const KN = new Set(REPLY.kn);
const NEUTRAL = new Set(REPLY.neutral);

/** The language to answer in: the one most of the words are in (same rule as the server's
 * indic.reply_lang). Kannada / Devanagari script counts for its language, Hindi and Kannada
 * words in English letters for theirs, symbols, numbers and trading words for none; a tie goes
 * to English. The microphone's language only says what to listen for. */
export function langOfText(text: string): "en" | "hi" | "kn" {
  const n = { en: 0, hi: 0, kn: 0 };
  for (const t of norm(text).match(/[^\s?!.,।:;"“”()]+/g) ?? []) {
    if (/[\u0C80-\u0CFF]/.test(t)) n.kn++;
    else if (/[\u0900-\u097F]/.test(t)) n.hi++;
    else if (NEUTRAL.has(t) || !/\p{L}/u.test(t)) continue;
    else if (KN.has(t)) n.kn++;
    else if (HI.has(t)) n.hi++;
    else n.en++;
  }
  const best = n.kn >= n.hi ? "kn" : "hi";
  return n[best] > n.en ? best : "en";
}
