// "Monkey, …" (WAKE_WORD) from any screen: with Always listening on (the Jarvis screen's switch), the mic
// keeps listening on every page, not only on Jarvis's own (which runs its own, fuller listener).
// Screen commands ("Monkey, open the gold 1 hour chart", "Monkey, plot trendlines") run at once;
// a question goes to Jarvis and its answer is shown in a card and read aloud. A small pill shows
// that the mic is on, with a button to turn it off. Speech stays in the browser.
import { useEffect, useRef, useState } from "react";
import { get, post } from "../api";
import { askIn, type Command, commandFrom, confirmByVoice, guessCommand, logScreenCommand, parseCommand, runCommand, sayIn, type ScreenFields } from "../commands";
import type { JState } from "../jarvis";
import { Link, usePath } from "../router";
import { toast } from "./ui";
import { langOfText } from "../indic";
import {
  bcpOf,
  canListen,
  canSpeak,
  isStopWord,
  JV_LANG_KEY,
  jvLang,
  listen,
  speak,
  speakable,
  SILENT_HELP,
  tooUnsure,
  wakeCommand,
  WAKE_WORD,
} from "../voice";

const WAKE_KEY = "jv-wake";
const ANSWER_WAIT_MS = 180_000;

type Busy = "idle" | "question" | "thinking" | "speaking";

/** Where the app-wide listener runs: everywhere but the Jarvis screen (it has its own). */
export function anywhereRuns(path: string, wakeOn: boolean, canHear: boolean): boolean {
  return wakeOn && canHear && path !== "/jarvis";
}

export function JarvisAnywhere({ path: forced }: { path?: string } = {}) {
  const routed = usePath();
  const path = forced ?? routed;
  const [wake, setWake] = useState(() => localStorage.getItem(WAKE_KEY) === "on");
  const [busy, setBusy] = useState<Busy>("idle");
  const [tick, setTick] = useState(0);
  const [live, setLive] = useState(false);
  const [card, setCard] = useState<{ q: string; a: string | null } | null>(null);
  const rec = useRef<{ stop: () => void; abort: () => void } | null>(null);
  const next = useRef<string | null>(null);
  const fails = useRef(0);
  const lang = jvLang(localStorage.getItem(JV_LANG_KEY));
  const bcp = bcpOf(lang);
  const voiceOn = () => localStorage.getItem("jv-voice") !== "off";

  // the Jarvis screen's switch may have changed while we were there
  useEffect(() => {
    const read = () => setWake(localStorage.getItem(WAKE_KEY) === "on");
    read();
    window.addEventListener("storage", read);
    return () => window.removeEventListener("storage", read);
  }, [path]);

  const say = (text: string, done: () => void) => {
    if (voiceOn() && canSpeak() && speak(speakable(text), { lang: bcpOf(langOfText(text)), onEnd: done, onSilent: () => toast("error", SILENT_HELP) })) setBusy("speaking");
    else done();
  };

  // said back in the language of what was heard (English words, English reply), not the mic's
  const runIt = (c: Command, heard: string) => {
    const bl = bcpOf(langOfText(heard));
    toast("ok", sayIn(c, bl));
    setCard(null);
    setBusy("idle");
    setTick((n) => n + 1); // listen again (on the page it opens)
    runCommand(c, { speakIt: voiceOn(), lang: bl });
  };

  const handle = (heard: string, guessed = false) => {
    const c = parseCommand(heard);
    if (c) return runIt(c, heard);
    // a near miss: "Did you mean …?" out loud, then yes runs it, anything else asks Jarvis
    const g = guessed ? null : guessCommand(heard);
    if (g && voiceOn() && canSpeak()) {
      setBusy("speaking");
      setCard({ q: heard, a: askIn(g, bcpOf(langOfText(heard))) });
      confirmByVoice(g, {
        lang: bcpOf(langOfText(heard)),
        onAnswer: (a) => {
          if (a === "yes") {
            logScreenCommand(heard, g, "guess");
            runIt(g, heard);
          } else if (a === "no") handle(heard, true);
          else {
            setCard(null);
            setBusy("idle");
          }
        },
      });
      return;
    }
    // a question: Jarvis answers it (the mic waits so it never hears itself)
    setBusy("thinking");
    setCard({ q: heard, a: null });
    void (async () => {
      try {
        const r = await post<{ id: number; screen?: ScreenFields }>("/jarvis/ask", { text: heard, lang: langOfText(heard), via: "voice" });
        const sc = r.screen ? commandFrom(r.screen) : null;
        if (sc) return runIt(sc, heard);
        const until = Date.now() + ANSWER_WAIT_MS;
        while (Date.now() < until) {
          await new Promise((ok) => setTimeout(ok, 2000));
          const s = await get<JState>("/jarvis");
          const t = s.tasks.find((x) => x.id === r.id);
          if (t && t.status !== "queued" && t.status !== "running") {
            const a = t.answer ?? t.error ?? "No answer.";
            setCard({ q: heard, a });
            say(a, () => setBusy("idle"));
            return;
          }
        }
        setCard({ q: heard, a: "Still thinking: the answer will be on the Jarvis screen." });
      } catch (e) {
        toast("error", e instanceof Error ? e.message : String(e));
      }
      setBusy("idle");
    })();
  };

  const runs = anywhereRuns(path, wake, canListen());
  useEffect(() => {
    if (!runs || busy !== "idle" || document.visibilityState !== "visible") return;
    let alive = true;
    let errored = false;
    next.current = null;
    rec.current = listen({
      lang: bcp,
      continuous: true,
      onFinal: () => undefined,
      onSegment: (t, conf) => {
        if (tooUnsure(conf)) return;
        const cmd = wakeCommand(t);
        if (cmd === null || isStopWord(cmd)) return;
        fails.current = 0;
        next.current = cmd;
        rec.current?.stop();
      },
      onEnd: () => {
        rec.current = null;
        setLive(false);
        const cmd = next.current;
        next.current = null;
        if (cmd !== null) {
          if (cmd.length > 1) handle(cmd);
          else {
            // just the wake word: listen once for what comes next
            setBusy("question");
            let got = false;
            const one = listen({
              lang: bcp,
              onFinal: (q) => {
                if (q.length > 1 && !isStopWord(q)) {
                  got = true;
                  handle(q);
                }
              },
              onEnd: () => {
                if (!got) setBusy("idle");
              },
              onError: () => undefined,
            });
            if (!one) setBusy("idle");
          }
          return;
        }
        if (!alive) return;
        const wait = errored ? Math.min(30_000, 2_000 * 2 ** Math.min(fails.current, 4)) : 250;
        setTimeout(() => setTick((n) => n + 1), wait);
      },
      onError: (msg) => {
        if (msg.startsWith("I did not hear")) return;
        errored = true;
        fails.current += 1;
        if (msg.startsWith("Microphone blocked") || msg.startsWith("Speech recognition is not allowed") || msg.startsWith("No microphone")) {
          alive = false;
          setWake(false);
          localStorage.setItem(WAKE_KEY, "off");
          toast("error", `${msg} Always listening is off.`);
        }
      },
    });
    setLive(!!rec.current);
    // the browser refused to start (the mic is still held, e.g. by the page just left): try again
    const retry = rec.current ? null : setTimeout(() => setTick((n) => n + 1), Math.min(30_000, 1_000 * 2 ** Math.min(fails.current++, 4)));
    return () => {
      alive = false;
      if (retry) clearTimeout(retry);
      if (next.current === null) rec.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- restart on these only
  }, [runs, busy, tick, bcp]);
  useEffect(() => {
    const again = () => setTick((n) => n + 1);
    document.addEventListener("visibilitychange", again);
    return () => document.removeEventListener("visibilitychange", again);
  }, []);

  const off = () => {
    localStorage.setItem(WAKE_KEY, "off");
    setWake(false);
    rec.current?.stop();
    toast("ok", "Always listening is off (turn it on again on the Jarvis screen)");
  };

  if (!runs) return null;
  return (
    <>
      <div className="jv-anywhere" role="status" data-testid="jv-anywhere">
        <span className={`jv-anywhere-dot ${live || busy !== "idle" ? "on" : ""}`} aria-hidden="true" />
        <span className="small">
          {busy === "question"
            ? "Jarvis is listening…"
            : busy === "thinking"
              ? "Jarvis is thinking…"
              : busy === "speaking"
                ? "Jarvis is answering"
                : `Say “${WAKE_WORD}, …”`}
        </span>
        <button className="link" aria-label="Stop always listening" title="Stop always listening" onClick={off}>
          ✕
        </button>
      </div>
      {card && (
        <div className="jv-headsup" role="status" data-testid="jv-anywhere-answer">
          <div className="jv-headsup-head">
            <b>JARVIS</b>
            <span>You asked: {card.q}</span>
            <button className="link" aria-label="Close" onClick={() => setCard(null)}>
              ✕
            </button>
          </div>
          <p className="small">{card.a === null ? "Thinking…" : speakable(card.a, 600)}</p>
          <Link to="/jarvis" className="small" onClick={() => setCard(null)}>
            Open Jarvis
          </Link>
        </div>
      )}
    </>
  );
}
