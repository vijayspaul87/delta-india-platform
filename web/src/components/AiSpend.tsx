// Today's AI spend against the daily budget ("$1.27 of $3"), on the chart's top line, so the
// owner sees what the chart chat and Jarvis cost while using them. Tap: the Jarvis screen.
import { useQuery } from "../hooks";
import { budgetPct, budgetText } from "../jarvis";
import { Link } from "../router";

/** `floating`: the phone copy, at the bottom left by the Explain / Ask buttons (the top line
 * has no room for it there). */
export function AiSpend({ floating = false }: { floating?: boolean }) {
  const q = useQuery<{ spent: number | null; limit: number }>("/jarvis/budget", {
    pollMs: 30_000,
  });
  const b = q.data;
  if (!b) return null;
  const pct = budgetPct(b);
  return (
    <Link
      to="/jarvis"
      className={`ai-spend${floating ? " floating" : ""}${pct >= 90 ? " hot" : ""}`}
      title="Today's AI spend of the daily budget (Jarvis and the chart chat). The 💡 Explain popup is free."
      aria-label={`AI spend today ${budgetText(b)}`}
      data-testid={floating ? "ai-spend-floating" : "ai-spend"}
    >
      <i style={{ width: `${pct}%` }} />
      <span>{budgetText(b)}</span>
    </Link>
  );
}
