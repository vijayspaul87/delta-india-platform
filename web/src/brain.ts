/** The free brain on the Jarvis page (engine/jarvis/brain.py). */

export interface BrainStats {
  days: number;
  asks: number;
  free: number;
  ai: number;
  voice: number;
  text: number;
  ai_usd: number;
  free_pct: number | null;
}

/** One line on how many of your questions went free (no AI) this week. */
export function brainLine(st: BrainStats): string {
  if (!st.asks) return `No questions in the last ${st.days} days yet.`;
  return (
    `Last ${st.days} days: ${st.asks} questions (${st.voice} spoken, ${st.text} typed) · ` +
    `${st.free} answered free (${st.free_pct ?? 0}%) · ${st.ai} by the AI ($${st.ai_usd.toFixed(2)})`
  );
}

