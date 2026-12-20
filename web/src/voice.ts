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
  { id: "en", label: "English / mixed", bcp: "en-IN" },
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

// The one recognition that holds the mic, and a promise that settles when it has let go.
// Chrome lets only one listen at a time: a new one started while the last is still letting go
// (the other screens' "Monkey, ..." listener when the Jarvis screen opens, or the other way
// round) can start without an error and then hear nothing until it is restarted by a tap.
let holder: { rec: any; gone: Promise<void> } | null = null;
/** Tests only: forget who holds the mic (each test starts with a free mic). */
export function forgetMicHolder(): void {
  holder = null;
}
const HANDOVER_MS = 1500; // the longest we wait for the last one to let go
const START_MS = 5000; // a start the browser never confirms (no onstart) is retried

/** Start listening once; returns a stop function (or null when the browser cannot listen). */
export function listen(opts: ListenOpts, w?: any): { stop: () => void; abort: () => void } | null {
  const C = recognitionCtor(w);
  if (!C) return null;
  const rec = new C();
  rec.lang = opts.lang ?? "en-IN";
  rec.interimResults = true;
  rec.continuous = !!opts.continuous;
  rec.maxAlternatives = 1;
  const confirms = "onstart" in rec; // real browsers have it; test stand-ins do not
  let final = "";
  let started = false; // start() was called
  let cancelled = false; // stopped before it started
  let watchdog: ReturnType<typeof setTimeout> | undefined;
  let letGo: () => void = () => undefined;
  const gone = new Promise<void>((r) => (letGo = r));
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
  rec.onstart = () => clearTimeout(watchdog);
  rec.onend = () => {
    clearTimeout(watchdog);
    if (holder?.rec === rec) holder = null;
    letGo();
    const t = final.trim();
    if (t) opts.onFinal(t);
    opts.onEnd?.();
  };
  const begin = (): boolean => {
    started = true;
    try {
      rec.start();
    } catch {
      letGo();
      return false;
    }
    holder = { rec, gone };
    // a real browser says "started" (onstart); one that never does is stuck: end it, so the
    // caller listens again by itself (test stand-ins have no onstart and are left alone)
    if (confirms)
      watchdog = setTimeout(() => {
        opts.onError?.("Could not start the microphone.");
        abort();
      }, START_MS);
    return true;
  };
  const abort = () => {
    if (!started) {
      cancelled = true;
      return;
    }
    if (typeof rec.abort === "function") rec.abort();
    else rec.stop();
  };
  const handle = {
    stop: () => (started ? rec.stop() : (cancelled = true)),
    // abort() lets go of the mic at once (stop() first waits for a final result): used when a
    // page closes, so the next page's listener can start
    abort,
  };
  const prev = holder;
  if (!prev) {
    if (begin()) return handle;
    opts.onError?.("Could not start the microphone.");
    return null;
  }
  // hand the mic over: the last listener lets go first, then this one starts
  try {
    if (typeof prev.rec.abort === "function") prev.rec.abort();
    else prev.rec.stop();
  } catch {
    /* already ended */
  }
  void Promise.race([prev.gone, new Promise((r) => setTimeout(r, HANDOVER_MS))]).then(() => {
    if (holder === prev) holder = null; // it never said it ended
    if (cancelled) return opts.onEnd?.();
    if (!begin()) {
      opts.onError?.("Could not start the microphone.");
      opts.onEnd?.(); // the caller's own "listen again" runs, slower after the error
    }
  });
  return handle;
}

/** What you say to wake Jarvis (the owner's choice; the page is still called Jarvis). */
export const WAKE_WORD = "Monkey";
// The wake word as the browser writes it (English, Hindi, Kannada), with near-misses it
// often hears. Only phrases that start with it are acted on in always-on mode, so a TV or
// people talking nearby are ignored.
const WAKE = ["monkey", "monkey's", "monkeys", "monkee", "monky", "munkey", "mankey", "manki", "mankee", "monki", "manky", "monkie", "मंकी", "मन्की", "मनकी", "मांकी", "मंकि", "ಮಂಕಿ", "ಮಂಕೀ", "ಮಾಂಕಿ", "ಮನ್ಕಿ", "ಮಂಕ್ಕಿ", "ಮಂಕೆ"];
const LEAD = ["hey", "hi", "ok", "okay", "hello", "हे", "ओके", "ಹೇ"];

/**
 * Always-on mode: the command after the wake word ("Monkey, why no BTC trades?" ->
 * "why no BTC trades?"), "" when only "Monkey" was said, null when the phrase is not for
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
  // the device's own voices first: Chrome's online ones can accept speech and play nothing
  const pick = (ok: (v: any) => boolean) => vs.find((v) => ok(v) && v.localService) ?? vs.find(ok);
  const exact = pick((v) => v.lang === lang) ?? pick((v) => String(v.lang).replace("_", "-").split("-")[0] === base);
  if (exact || base !== "en") return exact ?? null;
  return pick((v) => v.lang === "en-GB") ?? pick((v) => String(v.lang).startsWith("en")) ?? null;
}

/** The voice that will read this language here ("" for the browser's default). */
export function voiceName(lang: string, w: any = typeof window === "undefined" ? {} : window): string {
  return canSpeak(w) ? String(voiceFor(w, lang)?.name ?? "") : "";
}

/** Text cut into short pieces (whole sentences where it can): Chrome stops, or never starts,
 * long utterances with some voices. */
export function speechChunks(text: string, max = 160): string[] {
  const out: string[] = [];
  for (const sentence of text.match(/[^.!?।]+[.!?।]*\s*/g) ?? [text]) {
    let rest = sentence.trim();
    while (rest.length > max) {
      let cut = rest.lastIndexOf(", ", max);
      if (cut < max / 3) cut = rest.lastIndexOf(" ", max);
      if (cut < max / 3) cut = max;
      out.push(rest.slice(0, cut + 1).trim());
      rest = rest.slice(cut + 1).trim();
    }
    if (!rest) continue;
    const last = out[out.length - 1];
    // very short sentences ride along with the one before (fewer pauses)
    if (last !== undefined && last.length < 40 && last.length + rest.length + 1 <= max) out[out.length - 1] = `${last} ${rest}`;
    else out.push(rest);
  }
  return out.filter((c) => c.length > 0);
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
  /** The browser took the speech but played nothing, even with its default voice. */
  onSilent?: () => void;
}

export const START_WAIT_MS = 4000;
/** What to tell the owner when the browser plays nothing (onSilent). */
export const SILENT_HELP =
  "The browser took Jarvis's answer but played no sound, even with its default voice. Check the computer's sound output and volume and that this tab isn't muted, then press “Test voice” on the Jarvis screen.";
const live: any[] = []; // utterances being spoken, kept referenced (Chrome loses the events of collected ones)
let run = 0;

/** Read text aloud (stops anything already speaking). False when the browser cannot. Spoken
 * in short pieces one after another; when nothing starts within 4 s (Chrome sometimes takes
 * the speech and plays nothing) it tries once more with the browser's default voice, then
 * gives up with onSilent. onEnd comes once, at the end or on an error. */
export function speak(text: string, opts: SpeakOpts = {}, w: any = typeof window === "undefined" ? {} : window): boolean {
  if (!canSpeak(w) || !text.trim()) return false;
  const synth = w.speechSynthesis;
  // cancel only what is playing: Chrome can drop an utterance spoken right after a needless cancel
  if (synth.speaking || synth.pending) synth.cancel();
  if (synth.paused) synth.resume?.(); // a queue Chrome left paused plays nothing until resumed
  const parts = speechChunks(text);
  let id = ++run;
  let started = false;
  let ended = false;
  const finish = () => {
    if (ended) return;
    ended = true;
    live.length = 0;
    opts.onEnd?.();
  };
  const say = (k: number, ownVoice: boolean) => {
    const mine = id;
    if (mine !== run || ended) return;
    if (k >= parts.length) return finish();
    const u = new w.SpeechSynthesisUtterance(parts[k]);
    u.lang = opts.lang ?? "en-IN";
    u.rate = opts.rate ?? 1.02;
    const v = ownVoice ? voiceFor(w, u.lang) : null;
    if (v) u.voice = v;
    u.onstart = () => {
      if (mine !== run || started) return;
      started = true;
      opts.onStart?.();
    };
    u.onend = () => {
      if (mine !== run) return;
      started = true;
      say(k + 1, ownVoice);
    };
    u.onerror = (e: any) => {
      if (mine !== run) return;
      if (e?.error === "not-allowed") opts.onBlocked?.();
      finish();
    };
    u.onboundary = () => opts.onWord?.();
    live.push(u);
    synth.speak(u);
  };
  say(0, true);
  setTimeout(() => {
    if (id !== run || started || ended) return;
    id = ++run; // the stuck pieces' events no longer count
    synth.cancel();
    synth.resume?.();
    say(0, false);
    setTimeout(() => {
      if (id !== run || started || ended) return;
      run++;
      synth.cancel();
      opts.onSilent?.();
      finish();
    }, START_WAIT_MS);
  }, START_WAIT_MS);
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
