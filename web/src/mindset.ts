// Trading-psychology nudges for the scrolling strip: one or two that fit how the day is
// going (streaks, the day's result, an open position), then general discipline reminders.
// Plain text written for this app; not financial advice.

export interface MindsetInput {
  dayChange: number | null; // equity change today (USD)
  dayStart: number | null; // equity at the start of the day
  recent: number[]; // net result of the latest closed trades, newest first
  openUpnl: number | null; // unrealized PnL of open positions
}

export type Mood = "stop" | "careful" | "steady" | "good";

export interface Nudge {
  mood: Mood;
  text: string;
}

function streak(recent: number[], win: boolean): number {
  let n = 0;
  for (const r of recent) {
    if (r > 0 === win && r !== 0) n += 1;
    else break;
  }
  return n;
}

/** The nudges that fit right now, most important first. */
export function nudges(i: MindsetInput): Nudge[] {
  const out: Nudge[] = [];
  const losses = streak(i.recent, false);
  const wins = streak(i.recent, true);
  const dayPct =
    i.dayChange !== null && i.dayStart
      ? (i.dayChange / i.dayStart) * 100
      : null;

  if (dayPct !== null && dayPct <= -3)
    out.push({
      mood: "stop",
      text: `Down ${Math.abs(dayPct).toFixed(1)}% today. The job now is protecting the account: consider stopping for the day and reviewing the Journal tomorrow with fresh eyes.`,
    });
  if (losses >= 3)
    out.push({
      mood: "stop",
      text: `${losses} losses in a row. Step away for 15 minutes before the next trade. The market will still be here; a calm head is worth more than the next setup.`,
    });
  else if (losses === 2)
    out.push({
      mood: "careful",
      text: "Two losses in a row: next trade at half size, or wait for a clean A+ setup. No revenge trades.",
    });
  else if (losses === 1 && (dayPct === null || dayPct > -3))
    out.push({
      mood: "careful",
      text: "Last trade was a loss. That is the cost of doing business: the stop did its job. Next setup, same rules.",
    });
  if (wins >= 3)
    out.push({
      mood: "careful",
      text: `${wins} wins in a row. Confidence is high, which is exactly when size creeps up. Same lot, same stop, same plan.`,
    });
  else if (wins >= 1 && out.length === 0)
    out.push({
      mood: "good",
      text: "Nice trade. Bank the lesson, not just the profit: one line in the Journal about why it worked.",
    });
  if (dayPct !== null && dayPct >= 3)
    out.push({
      mood: "good",
      text: `Up ${dayPct.toFixed(1)}% today. Protect it: no new risk just to make more. A green day kept is better than a great day given back.`,
    });
  if (i.openUpnl !== null && i.openUpnl > 0)
    out.push({
      mood: "steady",
      text: "In profit: let the stop and target do the work. Snatching profits early turns a 1:2 plan into 1:1.",
    });
  else if (i.openUpnl !== null && i.openUpnl < 0)
    out.push({
      mood: "careful",
      text: "Position against you: the stop is the plan you made with a clear head. Never move it further away.",
    });
  return out;
}

export const GENERAL: string[] = [
  "Plan the trade, trade the plan.",
  "Risk first: decide what you can lose before you think about what you can win.",
  "One trade is one of the next hundred. Judge the process, not the outcome.",
  "Missing a move costs nothing. Chasing one often does.",
  "No setup, no trade. Waiting is a position too.",
  "After a big win or a big loss, take one slow breath before the next click.",
  "Same lot, same rules, every trade. Consistency is the edge.",
  "Breathe in for 4, hold for 4, out for 6. Calm hands make better entries.",
  "Fees are real: fewer, better trades.",
  "Losses are tuition, not identity.",
  "Your edge shows up over many trades, never in a single one.",
  "If you would not take this trade with half the size, do not take it at full size.",
  "Write one line in the Journal after each trade: what you saw and what you felt.",
  "The goal today is good decisions. Profits follow good decisions over time.",
];

/** Overall tone for the strip's colour: the most serious nudge wins. */
export function overallMood(n: Nudge[]): Mood {
  const order: Mood[] = ["stop", "careful", "good", "steady"];
  for (const m of order) if (n.some((x) => x.mood === m)) return m;
  return "steady";
}
