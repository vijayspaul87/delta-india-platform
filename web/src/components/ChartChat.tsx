// Ask Jarvis about the chart you are looking at, in a floating chat window: drag it by its
// title bar anywhere on the screen (it stays where you leave it), resize it from the corner,
// shrink it to its title bar or close it. Each question carries the chart's symbol and
// timeframe, so "analyse this", "buy or sell now?" and "where is support?" are about that
// chart. Jarvis reads the chart with its tools and answers BUY, SELL or WAIT with entry, stop
// and target when asked for a call: a suggestion, it places nothing. The talk stays for the
// browser tab (sessionStorage); every answer is also on the Jarvis screen.
import { useEffect, useRef, useState } from "react";
import { ApiError, get, post } from "../api";
import { langOfText } from "../indic";
import { bcpOf, canSpeak, speak, speakable } from "../voice";
import { CHART_ASK_EVENT } from "./ChartStory";

type Msg = {
  who: "me" | "jv";
  text: string;
  at: string;
  chart: string;
  pending?: boolean;
};
type Pos = { x: number; y: number };

const LOG_KEY = "chart-chat-log";
const POS_KEY = "chart-chat-pos";
const OPEN_KEY = "chart-chat-open";
const MAX_MSGS = 40;
const ANSWER_WAIT_MS = 180_000;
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

/** The BUY / SELL / WAIT call an answer makes, if it makes one (the first one it names). */
export function callOf(text: string): "BUY" | "SELL" | "WAIT" | null {
  const m = /\b(BUY|SELL|WAIT)\b/.exec(text);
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
  return { x: Math.max(vw - w - 16, 8), y: Math.max(vh - h - 88, 8) };
}

function nowHm(): string {
  return new Date().toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ChartChat({ symbol, res }: { symbol: string; res: string }) {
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
  const chart = `${symbol} ${res}`;

  const show = (v: boolean) => {
    setOpen(v);
    localStorage.setItem(OPEN_KEY, v ? "1" : "0");
  };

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

  const answer = (a: string) =>
    update((cur) => {
      const i = cur.findIndex((m) => m.pending);
      if (i < 0) return cur;
      const next = [...cur];
      next[i] = { ...(cur[i] as Msg), who: "jv", text: a, pending: false, at: nowHm() };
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
        text: "Reading the chart…",
        at: nowHm(),
        chart,
        pending: true,
      },
    ]);
    try {
      const r = await post<{ id: number; status: string }>("/jarvis/ask", {
        text: question,
        lang: langOfText(question),
        via: "text",
        chart: { symbol, res },
      });
      const until = Date.now() + ANSWER_WAIT_MS;
      for (;;) {
        const t = await get<{
          status: string;
          answer: string | null;
          error: string | null;
        }>(`/jarvis/tasks/${r.id}`);
        if (t.status !== "queued" && t.status !== "running") {
          answer(t.answer ?? t.error ?? "No answer.");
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
    return (
      <button
        type="button"
        className="primary chart-chat-launch"
        aria-label="Ask Jarvis about this chart"
        onClick={() => show(true)}
      >
        💬 Ask
      </button>
    );

  return (
    <div
      ref={box}
      className={`chart-chat${small ? " small" : ""}`}
      style={{ left: pos.x, top: pos.y }}
      role="dialog"
      aria-label="Ask Jarvis about this chart"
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
          Jarvis · <b>{chart}</b>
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
                Ask anything about this chart: the trend, levels, smart money,
                or "buy or sell now?". Jarvis answers with a call and its
                reasons; it places no order.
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
                    {m.who === "me" ? "You" : "Jarvis"} · {m.chart} · {m.at}
                    {call && (
                      <span className={`chart-chat-call ${call.toLowerCase()}`}>
                        {call}
                      </span>
                    )}
                  </div>
                  <div className="chart-chat-text">{m.text}</div>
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
            {CHAT_CHIPS.map((c) => (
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
              aria-label="Your question about the chart"
              placeholder={
                busy ? "Jarvis is answering…" : `Ask about ${symbol}…`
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
