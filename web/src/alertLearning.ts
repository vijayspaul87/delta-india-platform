/** GET /bot/learning (engine/analysis/alertlearn.py). */
export interface LearnedKind {
  kind: string; // signal.confluence
  symbol: string;
  right: number;
  failed: number;
  missed: number; // said WAIT, the idea won
  saved: number; // said WAIT, the idea lost
  trades: number; // followed, one at a time
  avg_r: number | null; // per trade after fees
  verdict: "early" | "losing" | "unclear" | "earning";
  doubted: string | null;
}
export interface Lesson {
  id: number;
  title: string;
  why: string;
  status: "testing" | "on" | "dropped" | "off";
  note: string;
}
export interface Learning {
  days: number;
  min_trades: number;
  kinds: LearnedKind[];
  lessons: Lesson[];
  last: { ts: string; note: string } | null;
}

const KINDS: Record<string, string> = {
  "signal.strong": "STRONG",
  "signal.again": "Second chance",
  "signal.confirm": "Confirmed STRONG",
  "signal.claude": "Claude",
  "signal.confluence": "Confluence",
  "signal.ob": "OB zones",
  "signal.near": "Near miss",
  "signal.reversal": "Reversal",
  "signal.retest": "Retest",
  "signal.failed": "False break",
  "signal.frvp": "FRVP POC",
};
export const kindName = (k: string) => KINDS[k] ?? k.replace("signal.", "");

/** The badge: what the record means for the next alert. */
export function state(g: LearnedKind): [string, string] {
  if (g.doubted) return ["critical", "says WAIT"];
  if (g.verdict === "losing") return ["critical", "losing"];
  if (g.verdict === "earning") return ["ok", "earning, not proven"];
  return g.verdict === "early" ? ["", "too early"] : ["", "no clear result"];
}

/** One sentence over everything. */
export function headline(b: Learning): string {
  const sum = (f: (g: LearnedKind) => number) => b.kinds.reduce((a, g) => a + f(g), 0);
  const right = sum((g) => g.right);
  const calls = right + sum((g) => g.failed);
  if (!calls) return `No finished BUY or SELL alerts in the last ${b.days} days yet.`;
  const waits = sum((g) => g.saved);
  return (
    `${right} of ${calls} BUY and SELL alerts were right in the last ${b.days} days. ` +
    `WAIT avoided ${waits} loss${waits === 1 ? "" : "es"} and missed ${sum((g) => g.missed)} winners.`
  );
}
