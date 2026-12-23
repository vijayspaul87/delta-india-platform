// What the AI is using, on the chart's top line, so the owner sees it while using the chart chat
// and Jarvis. On the Claude plan (claude -p): the plan's busiest usage window ("Claude 5h 23%"),
// since the plan costs nothing per call; on an API key: today's spend of the daily budget
// ("$1.27 of $3"). Tap: the Jarvis screen.
import { useQuery } from "../hooks";
import { budgetPct, budgetText } from "../jarvis";
import { Link } from "../router";

export type PlanWindow = {
  name: string;
  used: number;
  resets_at: number | null;
  status: string;
};

export type PlanUsage = {
  windows: PlanWindow[];
  top: PlanWindow | null;
  seen_at: number | null;
  today: {
    calls: number;
    input: number;
    output: number;
    cache_read: number;
    api_usd: number;
  } | null;
};

type Budget = { spent: number | null; limit: number; plan?: PlanUsage | null };

function resets(at: number | null): string {
  if (!at) return "";
  const mins = Math.round((at * 1000 - Date.now()) / 60_000);
  if (mins <= 0) return "";
  if (mins < 60) return ` · resets in ${mins} min`;
  if (mins < 48 * 60) return ` · resets in ${Math.round(mins / 60)} h`;
  return ` · resets ${new Date(at * 1000).toLocaleDateString([], { weekday: "short" })}`;
}

/** The pill's words and the hover text for the plan. */
export function planText(p: PlanUsage): {
  label: string;
  pct: number;
  title: string;
} {
  const top = p.top;
  const label = top
    ? `Claude ${top.name} ${Math.round(top.used)}%`
    : "Claude plan";
  const lines = p.windows.map(
    (w) => `${w.name}: ${Math.round(w.used)}% used${resets(w.resets_at)}`,
  );
  const t = p.today;
  if (t)
    lines.push(
      `Today: ${t.calls} calls, ${Math.round((t.input + t.output) / 1000)}k tokens ` +
        `(about $${t.api_usd.toFixed(2)} if it were the API)`,
    );
  if (!p.windows.length)
    lines.unshift(
      "Claude plan: no usage reported yet (the next AI call fills it)",
    );
  return {
    label,
    pct: top ? Math.min(100, top.used) : 0,
    title: lines.join("\n"),
  };
}

/** `floating`: the phone copy, at the bottom left by the Explain / Ask buttons (the top line
 * has no room for it there). `top`: in every page's top bar (Layout). */
export function AiSpend({
  floating = false,
  top = false,
  row = false,
}: {
  floating?: boolean;
  top?: boolean;
  /** the phone copy at the start of the Mindset row (shown on phones only) */
  row?: boolean;
}) {
  const q = useQuery<Budget>("/jarvis/budget", { pollMs: 30_000 });
  const b = q.data;
  if (!b) return null;
  const cls = `ai-spend${floating ? " floating" : ""}${top ? " top" : ""}${row ? " row" : ""}`;
  const testid = floating
    ? "ai-spend-floating"
    : top
      ? "ai-spend-top"
      : row
        ? "ai-spend-row"
        : "ai-spend";
  if (b.plan) {
    const p = planText(b.plan);
    return (
      <Link
        to="/jarvis"
        className={`${cls} plan${p.pct >= 80 ? " hot" : ""}`}
        title={p.title}
        aria-label={`AI on the Claude plan: ${p.label}`}
        data-testid={testid}
      >
        <i style={{ width: `${p.pct}%` }} />
        <span>{p.label}</span>
      </Link>
    );
  }
  const pct = budgetPct(b);
  return (
    <Link
      to="/jarvis"
      className={`${cls}${pct >= 90 ? " hot" : ""}`}
      title="Today's AI spend of the daily budget (Jarvis and the chart chat). The 💡 Explain popup is free."
      aria-label={`AI spend today ${budgetText(b)}`}
      data-testid={testid}
    >
      <i style={{ width: `${pct}%` }} />
      <span>{budgetText(b)}</span>
    </Link>
  );
}
