// Ask Jarvis about the chart you are looking at, in a floating chat window: drag it by its
// title bar anywhere on the screen (it stays where you leave it), resize it from the corner,
// shrink it to its title bar or close it. Each question carries the chart's symbol and
// timeframe, so "analyse this", "buy or sell now?" and "where is support?" are about that
// chart. Jarvis reads the chart with its tools and answers BUY, SELL or WAIT with entry, stop
// and target when asked for a call: a suggestion, it places nothing. The talk stays for the
// browser tab (sessionStorage); every answer is also on the Jarvis screen. On a page without a
// chart it is a general question; a screen command ("open gold 1 hour chart") runs at once.
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { ApiError, get, post } from "../api";
import { commandFrom, parseCommand, runCommand, type Command, type ScreenFields } from "../commands";
import { langOfText } from "../indic";
import { answerParts } from "../jarvis";
import { bcpOf, canSpeak, speak, speakable } from "../voice";
import { CHART_ASK_EVENT } from "./ChartStory";

type Msg = {
  who: "me" | "jv";
  text: string;
  at: string;
  chart: string;
  /** who wrote the answer: Claude, or the app's own data (no AI) */
  by?: string;
  pending?: boolean;
};
type Pos = { x: number; y: number };

const LOG_KEY = "chart-chat-log";
const POS_KEY = "chart-chat-pos";
const OPEN_KEY = "chart-chat-open";
const MAX_MSGS = 40;
const ANSWER_WAIT_MS = 270_000; // Claude may read the chart for up to 4 minutes
const POLL_MS = 2000;
const PANEL_W = 380;
const PANEL_H = 480;

export const CHAT_CHIPS = [
  "Analyse this chart",
  "Buy or sell now?",
  "Key support and resistance",
  "What does smart money say?",
  "Is the trend with me?",
];

export const PAGE_CHIPS = ["How is my day going?", "What is open?", "How are the bots doing?", "Any news to watch?"];

/** The BUY / SELL / WAIT call an answer makes, if it makes one (the first one it names). */
export function callOf(text: string): "BUY" | "SELL" | "WAIT" | null {
  // "BUY / SELL", "BUY, SELL or WAIT" name the choices: that is no call
  const said = text.replace(
    /\b(?:BUY|SELL|WAIT)\b(?:[\s*]*(?:\/|,|or)[\s*]*\b(?:BUY|SELL|WAIT)\b)+/g,
    "",
  );
  const m = /\b(BUY|SELL|WAIT)\b/.exec(said);
  return m ? (m[1] as "BUY" | "SELL" | "WAIT") : null;
}

/** Keep a dragged window on the screen: at least its title bar stays reachable. */
export function clampPos(
  p: Pos,
  w: number,
  _h: number,
  vw: number,
  vh: number,
): Pos {
  const keep = 48; // px of the window that must stay inside the screen
  return {
    x: Math.min(Math.max(p.x, keep - w), Math.max(vw - keep, 0)),
    y: Math.min(Math.max(p.y, 0), Math.max(vh - 40, 0)),
  };
}

function readLog(): Msg[] {
  try {
    const v = JSON.parse(sessionStorage.getItem(LOG_KEY) ?? "[]") as Msg[];
    // a question left waiting when the tab closed has no answer coming here any more
    return Array.isArray(v)
      ? v.map((m) =>
          m.pending
            ? {
                ...m,
                pending: false,
                text: "Not answered here: see the Jarvis screen.",
              }
            : m,
        )
      : [];
  } catch {
    return [];
  }
}

function saveLog(msgs: Msg[]) {
  try {
    sessionStorage.setItem(LOG_KEY, JSON.stringify(msgs.slice(-MAX_MSGS)));
  } catch {
    /* private mode / full: the talk just isn't kept */
  }
}

function startPos(): Pos {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const w = Math.min(PANEL_W, vw - 16);
  const h = Math.min(PANEL_H, Math.round(vh * 0.7));
  try {
    const saved = JSON.parse(
      localStorage.getItem(POS_KEY) ?? "null",
    ) as Pos | null;
    if (saved && Number.isFinite(saved.x) && Number.isFinite(saved.y))
      return clampPos(saved, w, h, vw, vh);
  } catch {
    /* fall through to the corner */
  }
  // under its button: in the top bar on a computer, bottom right on a phone
  const b = document.querySelector(".dock-btn-top")?.getBoundingClientRect();
  if (b) return { x: Math.max(b.right - w, 8), y: b.bottom + 6 };
  return { x: Math.max(vw - w - 16, 8), y: Math.max(vh - h - 60, 8) };
}

function nowHm(): string {
  return new Date().toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ChartChat({
  chart: at,
  launch,
  onLaunch,
  toggle,
}: {
  /** the chart on the page, if it has one */
  chart: { symbol: string; res: string } | null;
  /** show the Ask button (the dock is open) */
  launch: boolean;
  onLaunch: () => void;
  /** set to a function that opens / closes the window from the button at that place (Dock.tsx) */
  toggle: RefObject<((from: DOMRect) => void) | null>;
}) {
  const [open, setOpen] = useState(
    () => localStorage.getItem(OPEN_KEY) === "1",
  );
  const [small, setSmall] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>(readLog);
  const [text, setText] = useState("");
  const [pos, setPos] = useState<Pos>(startPos);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const box = useRef<HTMLDivElement | null>(null);
  const list = useRef<HTMLDivElement | null>(null);
  const busy = msgs.some((m) => m.pending);
  const chart = at ? `${at.symbol} ${at.res}` : "";
  const name = at ? "Ask Jarvis about this chart" : "Ask Jarvis";

  // the window grows out of the button that opened it, so it is clear where it came from
  const from = useRef<DOMRect | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    const b = from.current;
    from.current = null;
    if (!open || !el || !b || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const r = el.getBoundingClientRect();
    el.animate(
      [
        {
          transformOrigin: "0 0",
          transform: `translate(${b.left - r.left}px, ${b.top - r.top}px) scale(${b.width / r.width}, ${b.height / r.height})`,
          opacity: 0.4,
        },
        { transformOrigin: "0 0", transform: "none", opacity: 1 },
      ],
      { duration: 240, easing: "cubic-bezier(0.16, 1, 0.3, 1)" },
    );
  }, [open]);

  const show = (v: boolean) => {
    if (v) setPos(startPos()); // where it was left, or beside the button on this page
    setOpen(v);
    localStorage.setItem(OPEN_KEY, v ? "1" : "0");
  };
  useEffect(() => {
    toggle.current = (r) => {
      if (open && small) return setSmall(false);
      if (!open) from.current = r;
      show(!open);
    };
  });

  const update = (fn: (m: Msg[]) => Msg[]) =>
    setMsgs((cur) => {
      const next = fn(cur).slice(-MAX_MSGS);
      saveLog(next);
      return next;
    });

  // the newest message in view
  useEffect(() => {
    const el = list.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs, open, small]);

  // the screen got smaller (phone turned, window resized): pull the window back on screen
  useEffect(() => {
    const fit = () => {
      const el = box.current;
      if (!el) return;
      setPos((p) =>
        clampPos(
          p,
          el.offsetWidth,
          el.offsetHeight,
          window.innerWidth,
          window.innerHeight,
        ),
      );
    };
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);

  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("button")) return; // the title bar's buttons
    drag.current = { dx: e.clientX - pos.x, dy: e.clientY - pos.y };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    const el = box.current;
    if (!d || !el) return;
    setPos(
      clampPos(
        { x: e.clientX - d.dx, y: e.clientY - d.dy },
        el.offsetWidth,
        el.offsetHeight,
        window.innerWidth,
        window.innerHeight,
      ),
    );
  };
  const onUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    drag.current = null;
    e.currentTarget.releasePointerCapture(e.pointerId);
    localStorage.setItem(POS_KEY, JSON.stringify(pos));
  };

  const answer = (a: string, by?: string) =>
    update((cur) => {
      const i = cur.findIndex((m) => m.pending);
      if (i < 0) return cur;
      const next = [...cur];
      next[i] = { ...(cur[i] as Msg), who: "jv", text: a, by, pending: false, at: nowHm() };
      return next;
    });

  const ask = async (q: string) => {
    const question = q.trim();
    if (question.length < 2 || busy) return;
    setText("");
    update((cur) => [
      ...cur,
      { who: "me", text: question, at: nowHm(), chart },
      {
        who: "jv",
        text: at ? "Claude is reading the chart… (up to a minute or two)" : "Thinking…",
        at: nowHm(),
        chart,
        pending: true,
      },
    ]);
    const go = (c: Command) => {
      answer(c.say);
      runCommand(c, { speakIt: false, lang: bcpOf(langOfText(question)) });
    };
    const cmd = at ? null : parseCommand(question);
    if (cmd) return go(cmd);
    try {
      type Asked = {
        id: number;
        status: string;
        screen?: ScreenFields;
        why_free?: string | null;
      };
      const body = {
        text: question,
        lang: langOfText(question),
        via: "text",
        chat: true,
        ...(at ? { chart: { symbol: at.symbol, res: at.res } } : {}),
      };
      let r = await post<Asked>("/jarvis/ask", body);
      let why = r.why_free ?? "";
      const sc = r.screen ? commandFrom(r.screen) : null;
      if (sc) return go(sc);
      const until = Date.now() + ANSWER_WAIT_MS;
      for (;;) {
        const t = await get<{
          status: string;
          trigger: string;
          answer: string | null;
          error: string | null;
        }>(`/jarvis/tasks/${r.id}`);
        if (t.status !== "queued" && t.status !== "running") {
          if (t.status === "failed" && at && !why) {
            // Claude could not (the plan is used up, or it took too long): the app's own reading
            why = `Claude could not answer (${t.error ?? "no reason given"})`;
            r = await post<Asked>("/jarvis/ask", { ...body, free: true });
            continue;
          }
          const text = t.answer ?? t.error ?? "No answer.";
          const ai = t.trigger === "ask";
          answer(
            why && !ai ? `${why}. The app's own reading, no AI:\n\n${text}` : text,
            ai ? "Claude" : "app data, no AI",
          );
          return;
        }
        if (Date.now() > until) {
          answer("Still thinking: the answer will be on the Jarvis screen.");
          return;
        }
        await new Promise((ok) => setTimeout(ok, POLL_MS));
      }
    } catch (e) {
      answer(
        e instanceof ApiError || e instanceof Error
          ? `Could not ask: ${e.message}`
          : "Could not ask Jarvis.",
      );
    }
  };

  // "Ask Jarvis for more" in the What's happening popup: open the chat and ask
  const askRef = useRef(ask);
  askRef.current = ask;
  useEffect(() => {
    const on = (e: Event) => {
      const q = (e as CustomEvent<string>).detail;
      setOpen(true);
      localStorage.setItem(OPEN_KEY, "1");
      setSmall(false);
      void askRef.current(q);
    };
    window.addEventListener(CHART_ASK_EVENT, on);
    return () => window.removeEventListener(CHART_ASK_EVENT, on);
  }, []);

  const readAloud = (a: string) => {
    if (canSpeak()) speak(speakable(a), { lang: bcpOf(langOfText(a)) });
  };

  if (!open)
    return !launch ? null : (
      <button
        type="button"
        className="primary chart-chat-launch"
        aria-label={name}
        onClick={(e) => {
          from.current = e.currentTarget.getBoundingClientRect();
          show(true);
          onLaunch();
        }}
      >
        💬 {at ? "Ask about this chart" : "Ask"}
      </button>
    );

  return (
    <div
      ref={box}
      className={`chart-chat${small ? " small" : ""}`}
      style={{ left: pos.x, top: pos.y }}
      role="dialog"
      aria-label={name}
      data-testid="chart-chat"
    >
      <div
        className="chart-chat-bar"
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
      >
        <span className="chart-chat-title">
          Jarvis{at && <> · <b>{chart}</b></>}
        </span>
        <button
          type="button"
          className="small-btn"
          aria-label={small ? "Show the chat" : "Shrink the chat"}
          onClick={() => setSmall(!small)}
        >
          {small ? "▴" : "▾"}
        </button>
        <button
          type="button"
          className="small-btn"
          aria-label="Close the chat"
          onClick={() => show(false)}
        >
          ×
        </button>
      </div>
      {!small && (
        <>
          <div className="chart-chat-list" ref={list} aria-live="polite">
            {msgs.length === 0 && (
              <p className="muted small">
                {at
                  ? `Ask anything about this chart: the trend, levels, smart money, or "buy or sell now?". Jarvis answers with a call and its reasons; it places no order.`
                  : "Ask anything: your trades, the bots, the market, or \"open the gold chart\". Jarvis places no order from here."}
              </p>
            )}
            {msgs.map((m, i) => {
              const call = m.who === "jv" && !m.pending ? callOf(m.text) : null;
              return (
                <div
                  key={i}
                  className={`chart-chat-msg ${m.who}${m.pending ? " pending" : ""}`}
                >
                  <div className="chart-chat-meta">
                    {m.who === "me" ? "You" : "Jarvis"} · {m.chart && `${m.chart} · `}
                    {m.at}
                    {m.by && ` · ${m.by}`}
                    {call && (
                      <span className={`chart-chat-call ${call.toLowerCase()}`}>
                        {call}
                      </span>
                    )}
                  </div>
                  <div className="chart-chat-text">
                    {answerParts(m.text).map((line, n) => (
                      <span key={n}>
                        {n > 0 && "\n"}
                        {line.map((p, k) => (p.bold ? <b key={k}>{p.text}</b> : p.text))}
                      </span>
                    ))}
                  </div>
                  {m.who === "jv" && !m.pending && canSpeak() && (
                    <button
                      type="button"
                      className="chart-chat-speak"
                      aria-label="Read the answer aloud"
                      onClick={() => readAloud(m.text)}
                    >
                      🔊
                    </button>
                  )}
                </div>
              );
            })}
          </div>
          <div className="chart-chat-chips">
            {(at ? CHAT_CHIPS : PAGE_CHIPS).map((c) => (
              <button
                key={c}
                type="button"
                className="small-btn"
                disabled={busy}
                onClick={() => void ask(c)}
              >
                {c}
              </button>
            ))}
          </div>
          <form
            className="chart-chat-form"
            onSubmit={(e) => {
              e.preventDefault();
              void ask(text);
            }}
          >
            <textarea
              aria-label={at ? "Your question about the chart" : "Your question to Jarvis"}
              placeholder={
                busy ? "Jarvis is answering…" : at ? `Ask about ${at.symbol}…` : "Ask Jarvis…"
              }
              rows={2}
              value={text}
              maxLength={2000}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void ask(text);
                }
              }}
            />
            <button type="submit" disabled={busy || text.trim().length < 2}>
              Send
            </button>
          </form>
          <p className="muted small chart-chat-note">
            A suggestion, not an order: you decide and place it.
          </p>
        </>
      )}
    </div>
  );
}
