/* eslint-disable @typescript-eslint/no-explicit-any */
import { describe, expect, it, vi } from "vitest";
import {
  bcpOf,
  canListen,
  canSpeak,
  hasVoice,
  isStopWord,
  jvLang,
  listen,
  primeSpeech,
  speak,
  speakable,
  stopSpeaking,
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
    expect(synth.cancel).toHaveBeenCalled();
    const u = spoken[0];
    expect(u.voice.name).toBe("in");
    u.onboundary();
    u.onend();
    expect(words).toHaveBeenCalledOnce();
    expect(end).toHaveBeenCalledOnce();
    expect(speak("  ", {}, w)).toBe(false);
    expect(speak("hi", {}, {})).toBe(false);
    primeSpeech(w);
    expect(spoken[1].volume).toBe(0);
    stopSpeaking(w);
    expect(synth.cancel).toHaveBeenCalledTimes(2);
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
