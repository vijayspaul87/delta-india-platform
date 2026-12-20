/* eslint-disable @typescript-eslint/no-explicit-any */
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  bcpOf,
  canListen,
  canSpeak,
  forgetMicHolder,
  hasVoice,
  isStopWord,
  jvLang,
  listen,
  primeSpeech,
  speak,
  speechChunks,
  START_WAIT_MS,
  voiceName,
  speakable,
  stopSpeaking,
  tooUnsure,
  wakeCommand,
  pageActivated,
} from "./voice";

class FakeRec {
  static last: FakeRec | null = null;
  lang = "";
  interimResults = false;
  started = false;
  onresult: ((e: any) => void) | null = null;
  onerror: ((e: any) => void) | null = null;
  onend: (() => void) | null = null;
  constructor() {
    FakeRec.last = this;
  }
  start() {
    this.started = true;
  }
  stop() {
    this.onend?.();
  }
}
beforeEach(() => forgetMicHolder());
const res = (t: string, isFinal: boolean) => Object.assign([{ transcript: t }], { isFinal });

function fakeSpeech() {
  const spoken: any[] = [];
  const synth = {
    speak: (u: any) => spoken.push(u),
    cancel: vi.fn(),
    getVoices: () => [{ lang: "en-US", name: "us" }, { lang: "en-IN", name: "in" }],
  };
  class Utt {
    text: string;
    volume = 1;
    lang = "";
    voice: any = null;
    onstart: any;
    onend: any;
    onerror: any;
    onboundary: any;
    constructor(t: string) {
      this.text = t;
    }
  }
  return { w: { speechSynthesis: synth, SpeechSynthesisUtterance: Utt }, spoken, synth };
}

describe("voice", () => {
  it("knows when the browser can listen and speak", () => {
    expect(canListen({})).toBe(false);
    expect(canListen({ webkitSpeechRecognition: FakeRec })).toBe(true);
    expect(canSpeak({})).toBe(false);
    expect(canSpeak(fakeSpeech().w)).toBe(true);
  });

  it("listens: interim text while speaking, the final text once at the end", () => {
    const interim: string[] = [];
    const final: string[] = [];
    let ended = false;
    const h = listen(
      { onInterim: (t) => interim.push(t), onFinal: (t) => final.push(t), onEnd: () => (ended = true) },
      { SpeechRecognition: FakeRec },
    );
    const r = FakeRec.last!;
    expect(h).not.toBeNull();
    expect(r.started).toBe(true);
    expect(r.lang).toBe("en-IN");
    r.onresult!({ resultIndex: 0, results: [res("how is", false)] });
    r.onresult!({ resultIndex: 0, results: [res("how is gold ", true), res("today", false)] });
    expect(interim).toEqual(["how is", "how is gold today"]);
    r.onresult!({ resultIndex: 1, results: [res("how is gold ", true), res("today", true)] });
    h!.stop();
    expect(final).toEqual(["how is gold today"]);
    expect(ended).toBe(true);
  });

  it("always-on: each finished phrase goes out with its confidence, the mic stays open", () => {
    const got: [string, number][] = [];
    listen({ continuous: true, onFinal: () => {}, onSegment: (t, c) => got.push([t, c]) }, { SpeechRecognition: FakeRec });
    const r = FakeRec.last! as any;
    expect(r.continuous).toBe(true);
    const fin = (t: string, c?: number) => Object.assign([{ transcript: t, confidence: c }], { isFinal: true });
    r.onresult({ resultIndex: 0, results: [fin(" jarvis how is gold ", 0.91)] });
    r.onresult({ resultIndex: 1, results: [fin("x", 0.9), fin("tv noise")] });
    expect(got).toEqual([["jarvis how is gold", 0.91], ["tv noise", 0]]);
  });

  it("acts only on phrases that start with the wake word", () => {
    expect(wakeCommand("Monkey, why no BTC trades today?")).toBe("why no BTC trades today?");
    expect(wakeCommand("hey Monkey how is gold")).toBe("how is gold");
    expect(wakeCommand("ok monkey. status")).toBe("status");
    expect(wakeCommand("Monkey")).toBe("");
    expect(wakeCommand("मंकी आज बीटीसी क्यों नहीं")).toBe("आज बीटीसी क्यों नहीं");
    expect(wakeCommand("ಮಂಕಿ ಚಿನ್ನ ಹೇಗಿದೆ")).toBe("ಚಿನ್ನ ಹೇಗಿದೆ");
    // other ways the Kannada / Hindi recognizers write it
    expect(wakeCommand("ಹೇ ಮಾಂಕಿ ಬಿಟಿಸಿ")).toBe("ಬಿಟಿಸಿ");
    expect(wakeCommand("मांकी सोना")).toBe("सोना");
    expect(wakeCommand("I told monkey about it")).toBeNull(); // not addressed to Jarvis
    expect(wakeCommand("Jarvis what is the price")).toBeNull(); // the old wake word is gone
    expect(wakeCommand("the market is up")).toBeNull();
    expect(wakeCommand("")).toBeNull();
  });

  it("knows whether the page may speak yet (a click since it opened)", () => {
    expect(pageActivated({ userActivation: { hasBeenActive: false } })).toBe(false);
    expect(pageActivated({ userActivation: { hasBeenActive: true } })).toBe(true);
    expect(pageActivated({})).toBe(true); // older browsers: unknown counts as yes
  });

  it("says when the browser refuses to speak, and still ends", () => {
    const { w, spoken } = fakeSpeech();
    let blocked = 0;
    let ended = 0;
    speak("hello", { onBlocked: () => blocked++, onEnd: () => ended++ }, w);
    spoken[0].onerror({ error: "not-allowed" });
    spoken[0].onerror({ error: "interrupted" });
    expect(blocked).toBe(1);
    expect(ended).toBe(1); // the end is reported once
  });

  it("accepts the ways Chrome writes the wake word", () => {
    expect(wakeCommand("Munkey are you awake")).toBe("are you awake");
    expect(wakeCommand("manki status")).toBe("status");
  });

  it("drops phrases the browser is unsure of (0 means it gave no confidence)", () => {
    expect(tooUnsure(0.2)).toBe(true);
    expect(tooUnsure(0.8)).toBe(false);
    expect(tooUnsure(0)).toBe(false);
  });

  it("says why listening failed, quietly ignores an abort, null without support", () => {
    const errs: string[] = [];
    listen({ onFinal: () => {}, onError: (m) => errs.push(m) }, { SpeechRecognition: FakeRec });
    FakeRec.last!.onerror!({ error: "not-allowed" });
    FakeRec.last!.onerror!({ error: "aborted" });
    expect(errs).toEqual(["Microphone blocked: allow it for this site in the browser settings."]);
    expect(listen({ onFinal: () => {} }, {})).toBeNull();
  });

  it("turns a markdown answer into something worth hearing", () => {
    expect(speakable("**What happened:** BTCUSD lost -1.2R\n- gold +0.5R")).toBe(
      "What happened: bitcoin lost minus 1.2 R. gold plus 0.5 R",
    );
    expect(speakable("See https://x.y/z `code`")).toBe("See code");
    const long = speakable("One sentence here. ".repeat(80), 200);
    expect(long.endsWith("The rest is on the screen.")).toBe(true);
    expect(long.length).toBeLessThan(240);
  });

  it("speaks with an Indian English voice, reports words and the end", () => {
    const { w, spoken, synth } = fakeSpeech();
    const words = vi.fn();
    const end = vi.fn();
    expect(speak("hello there", { onWord: words, onEnd: end }, w)).toBe(true);
    expect(synth.cancel).not.toHaveBeenCalled(); // nothing was playing: no needless cancel
    const u = spoken[0];
    expect(u.voice.name).toBe("in");
    u.onstart();
    u.onboundary();
    u.onend();
    expect(words).toHaveBeenCalledOnce();
    expect(end).toHaveBeenCalledOnce();
    (synth as any).speaking = true;
    speak("again", {}, w);
    expect(synth.cancel).toHaveBeenCalledOnce(); // cuts off what is playing
    (synth as any).speaking = false;
    spoken.pop();
    expect(speak("  ", {}, w)).toBe(false);
    expect(speak("hi", {}, {})).toBe(false);
    primeSpeech(w);
    expect(spoken[spoken.length - 1].volume).toBe(0);
    stopSpeaking(w);
    expect(synth.cancel).toHaveBeenCalledTimes(2);
  });

  it("cuts long answers into short pieces, whole sentences where it can", () => {
    const parts = speechChunks("Bitcoin is at 47,101 right now. It's up 4% in the last hour. " + "word ".repeat(60) + "end.");
    expect(parts[0]).toBe("Bitcoin is at 47,101 right now. It's up 4% in the last hour.");
    for (const p of parts) expect(p.length).toBeLessThanOrEqual(161);
    expect(parts.join(" ").replace(/\s+/g, " ")).toContain("word word");
    expect(speechChunks("Hi. Ok.")).toEqual(["Hi. Ok."]); // short ones ride together
  });

  it("speaks the pieces one after another, ends once after the last", () => {
    const { w, spoken } = fakeSpeech();
    const end = vi.fn();
    speak("First sentence is long enough to stand on its own here. Second sentence follows it here, also long.", { onEnd: end }, w);
    expect(spoken).toHaveLength(1);
    spoken[0].onstart();
    spoken[0].onend();
    expect(spoken).toHaveLength(2);
    expect(end).not.toHaveBeenCalled();
    spoken[1].onend();
    expect(end).toHaveBeenCalledOnce();
  });

  it("nothing plays: once more with the default voice, then says it stayed silent", () => {
    vi.useFakeTimers();
    try {
      const { w, spoken, synth } = fakeSpeech();
      (synth as any).paused = true;
      (synth as any).resume = vi.fn();
      const silent = vi.fn();
      const end = vi.fn();
      speak("Hello there.", { onSilent: silent, onEnd: end }, w);
      expect((synth as any).resume).toHaveBeenCalled(); // a paused queue is resumed first
      expect(spoken[0].voice.name).toBe("in");
      vi.advanceTimersByTime(START_WAIT_MS);
      expect(spoken).toHaveLength(2);
      expect(spoken[1].voice).toBeNull(); // the browser's default voice
      spoken[0].onerror({ error: "interrupted" }); // the stuck one, cancelled: doesn't count
      expect(end).not.toHaveBeenCalled();
      vi.advanceTimersByTime(START_WAIT_MS);
      expect(silent).toHaveBeenCalledOnce();
      expect(end).toHaveBeenCalledOnce();
      // and when the retry plays, all is well
      speak("Again.", { onSilent: silent, onEnd: end }, w);
      vi.advanceTimersByTime(START_WAIT_MS);
      spoken[spoken.length - 1].onstart();
      vi.advanceTimersByTime(START_WAIT_MS);
      expect(silent).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it("prefers the device's own voice and names it", () => {
    const { w } = fakeSpeech();
    w.speechSynthesis.getVoices = () => [
      { lang: "en-IN", name: "Google India", localService: false },
      { lang: "en-IN", name: "Rishi", localService: true },
    ];
    expect(voiceName("en-IN", w)).toBe("Rishi");
    expect(voiceName("en-IN", {})).toBe("");
  });

  it("languages: English, Hindi, Kannada; anything else falls back to English", () => {
    expect(jvLang("hi")).toBe("hi");
    expect(jvLang("kn")).toBe("kn");
    expect(jvLang("fr")).toBe("en");
    expect(jvLang(null)).toBe("en");
    expect([bcpOf("en"), bcpOf("hi"), bcpOf("kn")]).toEqual(["en-IN", "hi-IN", "kn-IN"]);
    const r = listen({ lang: "kn-IN", onFinal: () => {} }, { SpeechRecognition: FakeRec });
    expect(r).not.toBeNull();
    expect(FakeRec.last!.lang).toBe("kn-IN");
  });

  it("reads Hindi with a Hindi voice; no Kannada voice means none (not an English one)", () => {
    const { w, spoken } = fakeSpeech();
    w.speechSynthesis.getVoices = () => [{ lang: "en-IN", name: "in" }, { lang: "hi_IN", name: "lekha" }];
    expect(hasVoice("hi-IN", w)).toBe(true);
    expect(hasVoice("kn-IN", w)).toBe(false);
    expect(hasVoice("en-IN", w)).toBe(true);
    speak("नमस्ते", { lang: "hi-IN" }, w);
    expect(spoken[0].voice.name).toBe("lekha");
    expect(spoken[0].lang).toBe("hi-IN");
    expect(hasVoice("hi-IN", {})).toBe(false);
  });

  it("hears 'stop' in English, Hindi and Kannada, but not inside a question", () => {
    for (const t of ["Stop", "stop.", "that's all", "बस", "रुको", "ruko", "ಸಾಕು", "ನಿಲ್ಲಿಸು", "Bas!"]) expect(isStopWord(t)).toBe(true);
    for (const t of ["stop loss kahan hai", "should I stop trading gold", "बस इतना बताओ सोना कैसा है"]) expect(isStopWord(t)).toBe(false);
  });
});


describe("one mic at a time (the Jarvis screen's listener after the other screens')", () => {
  it("waits for the last listener to let go, then starts", async () => {
    const ends: string[] = [];
    listen({ continuous: true, onFinal: () => {}, onEnd: () => ends.push("a") }, { SpeechRecognition: FakeRec });
    const a = FakeRec.last!;
    const h = listen({ continuous: true, onFinal: () => {}, onEnd: () => ends.push("b") }, { SpeechRecognition: FakeRec });
    const b = FakeRec.last!;
    expect(h).not.toBeNull();
    expect(ends).toEqual(["a"]); // the last one was told to let go
    expect(a.started && !b.started).toBe(true); // not started yet: the mic was still held
    await Promise.resolve();
    await Promise.resolve();
    expect(b.started).toBe(true);
  });

  it("a listener closed before its turn never starts, and says it ended", async () => {
    listen({ continuous: true, onFinal: () => {} }, { SpeechRecognition: FakeRec });
    let ended = false;
    const h = listen({ continuous: true, onFinal: () => {}, onEnd: () => (ended = true) }, { SpeechRecognition: FakeRec });
    const b = FakeRec.last!;
    h!.abort();
    await Promise.resolve();
    await Promise.resolve();
    expect(b.started).toBe(false);
    expect(ended).toBe(true);
  });

  it("a start the browser never confirms is ended, so the caller listens again", () => {
    vi.useFakeTimers();
    try {
      class RealRec extends FakeRec {
        onstart: (() => void) | null = null; // like Chrome: it says when it really started
      }
      const errs: string[] = [];
      let ended = 0;
      listen({ continuous: true, onFinal: () => {}, onError: (m) => errs.push(m), onEnd: () => ended++ }, { SpeechRecognition: RealRec });
      vi.advanceTimersByTime(4900);
      expect(ended).toBe(0);
      vi.advanceTimersByTime(200);
      expect(errs).toEqual(["Could not start the microphone."]);
      expect(ended).toBe(1);
      // one that does start is left alone
      listen({ continuous: true, onFinal: () => {}, onError: (m) => errs.push(m) }, { SpeechRecognition: RealRec });
      (FakeRec.last as any).onstart();
      vi.advanceTimersByTime(10_000);
      expect(errs).toHaveLength(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
