// Talk to Jarvis: the browser's own speech recognition (voice in) and speech synthesis
// (voice out). No audio leaves the browser except through the browser's speech service; no
// keys. Works in Chrome / Edge (desktop and Android) and Safari (macOS, iOS 14.5+). Where
// recognition is missing (e.g. Firefox), the mic button explains it and typing still works.

/* eslint-disable @typescript-eslint/no-explicit-any */
type Ctor = new () => any;

export function recognitionCtor(w: any = typeof window === "undefined" ? {} : window): Ctor | null {
  return (w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null) as Ctor | null;
}

export function canListen(w?: any): boolean {
  return recognitionCtor(w) !== null;
}

export function canSpeak(w: any = typeof window === "undefined" ? {} : window): boolean {
  return "speechSynthesis" in w && typeof w.SpeechSynthesisUtterance === "function";
}

/** Languages Jarvis listens and answers in. `bcp` goes to the browser's speech services. */
export const JV_LANGS = [
  { id: "en", label: "English", bcp: "en-IN" },
  { id: "hi", label: "हिन्दी", bcp: "hi-IN" },
  { id: "kn", label: "ಕನ್ನಡ", bcp: "kn-IN" },
] as const;
export type JLang = (typeof JV_LANGS)[number]["id"];
export const JV_LANG_KEY = "jv-lang";

export function jvLang(stored: string | null): JLang {
  return JV_LANGS.some((l) => l.id === stored) ? (stored as JLang) : "en";
}

export function bcpOf(lang: JLang): string {
  return JV_LANGS.find((l) => l.id === lang)?.bcp ?? "en-IN";
}

// Said on its own, these end a hands-free conversation (English, Hindi, Kannada, as the
// browser writes them).
const STOP_WORDS = [
  "stop", "stop it", "stop listening", "that's all", "thats all", "bye", "goodbye", "thank you that's all",
  "bas", "ruko", "ruk jao", "band karo", "stop karo", "बस", "रुको", "रुक जाओ", "बंद करो", "स्टॉप",
  "saaku", "nillisu", "ಸಾಕು", "ನಿಲ್ಲಿಸು", "ನಿಲ್ಲಿಸಿ", "ಸ್ಟಾಪ್",
];

/** True when what was heard is just "stop" (in any of the three languages). */
export function isStopWord(heard: string): boolean {
  const t = heard.toLowerCase().replace(/[.!?,।]/g, "").replace(/\s+/g, " ").trim();
  return STOP_WORDS.includes(t);
}

export interface ListenOpts {
  lang?: string;
  onInterim?: (text: string) => void;
  onFinal: (text: string) => void;
  onEnd?: () => void;
  onError?: (message: string) => void;
  /** Keep listening across pauses (the always-on wake word); each finished phrase goes to onSegment. */
  continuous?: boolean;
  onSegment?: (text: string, confidence: number) => void;
}

const ERRORS: Record<string, string> = {
  "not-allowed": "Microphone blocked: allow it for this site in the browser settings.",
  "service-not-allowed": "Speech recognition is not allowed here (an installed app on iPhone may need Safari).",
  "no-speech": "I did not hear anything. Tap the mic and speak.",
  "audio-capture": "No microphone found.",
  network: "Speech recognition needs the internet.",
};

/** Start listening once; returns a stop function (or null when the browser cannot listen). */
export function listen(opts: ListenOpts, w?: any): { stop: () => void } | null {
  const C = recognitionCtor(w);
  if (!C) return null;
  const rec = new C();
  rec.lang = opts.lang ?? "en-IN";
  rec.interimResults = true;
  rec.continuous = !!opts.continuous;
  rec.maxAlternatives = 1;
  let final = "";
  rec.onresult = (e: any) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) {
        if (opts.onSegment) opts.onSegment(String(r[0].transcript).trim(), Number(r[0].confidence) || 0);
        else final += r[0].transcript;
      } else interim += r[0].transcript;
    }
    if (interim) opts.onInterim?.((final + interim).trim());
  };
  rec.onerror = (e: any) => {
    if (e.error !== "aborted") opts.onError?.(ERRORS[e.error] ?? `Speech recognition failed (${e.error}).`);
  };
  rec.onend = () => {
    const t = final.trim();
    if (t) opts.onFinal(t);
    opts.onEnd?.();
  };
  try {
    rec.start();
  } catch {
    opts.onError?.("Could not start the microphone.");
    return null;
  }
  return { stop: () => rec.stop() };
}

// The wake word as the browser writes it (English, Hindi, Kannada), with near-misses it
// often hears. Only phrases that start with it are acted on in always-on mode, so a TV or
// people talking nearby are ignored.
const WAKE = ["jarvis", "jarvis's", "jarviss", "jervis", "jarves", "javis", "jarvish", "jarwis", "jaarvis", "जार्विस", "जारविस", "जार्विज़", "ಜಾರ್ವಿಸ್", "ಜಾರ್ವಿಸ"];
const LEAD = ["hey", "hi", "ok", "okay", "hello", "हे", "ओके", "ಹೇ"];

/**
 * Always-on mode: the command after the wake word ("Jarvis, why no BTC trades?" ->
 * "why no BTC trades?"), "" when only "Jarvis" was said, null when the phrase is not for
 * Jarvis. The wake word must open the phrase (after an optional "hey" / "ok").
 */
export function wakeCommand(heard: string): string | null {
  const words = heard.trim().split(/\s+/).filter(Boolean);
  let i = 0;
  while (i < words.length && i < 2 && LEAD.includes(clean(words[i] ?? ""))) i++;
  if (i >= words.length || !WAKE.includes(clean(words[i] ?? ""))) return null;
  return words
    .slice(i + 1)
    .join(" ")
    .replace(/^[\s,.!?।-]+/, "")
    .trim();
}

function clean(w: string): string {
  return w.toLowerCase().replace(/[.,!?।:;"'’]+$/g, "").replace(/^["'‘]+/, "");
}

/** Too unsure to act on: the browser gave a confidence and it is low (0 means "not given"). */
export function tooUnsure(confidence: number, min = 0.45): boolean {
  return confidence > 0 && confidence < min;
}

/** Markdown answer -> what to read aloud: no markers, short sentences, units said plainly. */
export function speakable(md: string, max = 700): string {
  let t = md
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\*\*|__|`|#+\s/g, "")
    .replace(/^\s*[-*]\s+/gm, "")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/([+-]?\d+(?:\.\d+)?)R\b/g, (_, n: string) => `${n.replace(/^\+/, "plus ").replace(/^-/, "minus ")} R`)
    .replace(/\bBTCUSD\b/g, "bitcoin")
    .replace(/\bXAUTUSD\b/g, "gold")
    .replace(/\s*\n+\s*/g, ". ")
    .replace(/\.\s*\./g, ".")
    .replace(/\s{2,}/g, " ")
    .trim();
  if (t.length > max) {
    const cut = t.slice(0, max);
    const end = cut.lastIndexOf(". ");
    t = (end > max / 2 ? cut.slice(0, end + 1) : cut) + " The rest is on the screen.";
  }
  return t;
}

function voiceFor(w: any, lang: string): any {
  const vs: any[] = w.speechSynthesis.getVoices?.() ?? [];
  const base = lang.split("-")[0];
  const exact = vs.find((v) => v.lang === lang) ?? vs.find((v) => String(v.lang).replace("_", "-").split("-")[0] === base);
  if (exact || base !== "en") return exact ?? null;
  return vs.find((v) => v.lang === "en-GB") ?? vs.find((v) => String(v.lang).startsWith("en")) ?? null;
}

/** Whether this device has a voice to read the language aloud (Kannada often has none). */
export function hasVoice(lang: string, w: any = typeof window === "undefined" ? {} : window): boolean {
  return canSpeak(w) && voiceFor(w, lang) !== null;
}

export interface SpeakOpts {
  lang?: string;
  rate?: number;
  onStart?: () => void;
  onEnd?: () => void;
  /** Called on each spoken word: drives the core's voice wave. */
  onWord?: () => void;
  /** The browser refused to speak (no click on the page yet since it opened). */
  onBlocked?: () => void;
}

/** Read text aloud (stops anything already speaking). False when the browser cannot. */
export function speak(text: string, opts: SpeakOpts = {}, w: any = typeof window === "undefined" ? {} : window): boolean {
  if (!canSpeak(w) || !text.trim()) return false;
  // cancel only what is playing: Chrome can drop an utterance spoken right after a needless cancel
  if (w.speechSynthesis.speaking || w.speechSynthesis.pending) w.speechSynthesis.cancel();
  const u = new w.SpeechSynthesisUtterance(text);
  u.lang = opts.lang ?? "en-IN";
  u.rate = opts.rate ?? 1.02;
  const v = voiceFor(w, u.lang);
  if (v) u.voice = v;
  u.onstart = () => opts.onStart?.();
  u.onend = () => opts.onEnd?.();
  u.onerror = (e: any) => {
    if (e?.error === "not-allowed") opts.onBlocked?.();
    opts.onEnd?.();
  };
  u.onboundary = () => opts.onWord?.();
  w.speechSynthesis.speak(u);
  return true;
}

export function stopSpeaking(w: any = typeof window === "undefined" ? {} : window): void {
  if (canSpeak(w)) w.speechSynthesis.cancel();
}

/** Whether this page has had a click or key press since it opened (browsers only let a page
 * speak after one). Unknown (older browsers) counts as yes. */
export function pageActivated(nav: any = typeof navigator === "undefined" ? {} : navigator): boolean {
  return nav.userActivation ? !!nav.userActivation.hasBeenActive : true;
}

/** iPhone / iPad only speak after a tap: call this inside the tap that starts listening. */
export function primeSpeech(w: any = typeof window === "undefined" ? {} : window): void {
  if (!canSpeak(w)) return;
  const u = new w.SpeechSynthesisUtterance(" ");
  u.volume = 0;
  w.speechSynthesis.speak(u);
}
