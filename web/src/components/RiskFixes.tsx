import { post, type IntentResult, type Preview, type Quote } from "../api";
import { fmt, num } from "../format";
import { useAction } from "../hooks";
import { navigate } from "../router";
import { toast } from "./ui";

export interface Fix {
  check: string;
  title: string;
  hint: string;
  leverage?: number; // one tap: set this leverage
  riskPage?: boolean; // the fix is a limit on the Risk page
}

/** Plain-language reason and the fix for each failed Risk check of a preview. */
export function fixesFor(p: Preview, quote?: Quote): Fix[] {
  const lev = num(p.leverage) ?? num(quote?.leverage ?? null);
  // your Risk limit (the preview's max_leverage is Delta's own maximum)
  const riskMax = num(quote?.risk_max_leverage ?? null);
  return p.risk.checks
    .filter((c) => !c.ok)
    .map((c): Fix => {
      const d = c.detail ? ` (${c.detail})` : "";
      const name = c.check;
      if (name === "max_leverage")
        return {
          check: name,
          title: `Leverage ${fmt(lev, 0)}x is above your limit of ${fmt(riskMax, 0)}x`,
          hint: "Lower the leverage for this symbol, or raise Max leverage on the Risk page.",
          leverage: riskMax ? Math.floor(riskMax) : undefined,
          riskPage: true,
        };
      if (name === "liquidation_distance")
        return {
          check: name,
          title: `Your position is too close to liquidation${d}`,
          hint: "Adding to it is blocked. Lower leverage (adds margin), reduce the position, or lower the minimum distance on the Risk page.",
          leverage: lev && lev > 2 ? Math.max(1, Math.floor(lev / 2)) : undefined,
          riskPage: true,
        };
      if (["max_order_size", "max_order_notional", "max_position_notional", "max_total_exposure"].includes(name) || name.startsWith("correlation_group"))
        return {
          check: name,
          title: `Too large for your limits: ${name.replace(/_/g, " ").replace("correlation group.", "group ")}${d}`,
          hint: "Use a smaller size, or raise that limit on the Risk page.",
          riskPage: true,
        };
      if (name.startsWith("price_band"))
        return { check: name, title: `Price too far from the market${d}`, hint: "Move the limit / stop closer to the current price, or use Market." };
      if (name === "mark_price")
        return { check: name, title: `No fresh price for this symbol${d}`, hint: "The market data feed is behind. Check the agents (server status) and try again in a moment." };
      if (name === "kill_switch")
        return { check: name, title: "The kill switch is on", hint: "Only closing is allowed. Release it from the header when you are ready." };
      if (name === "daily_loss")
        return { check: name, title: `Daily loss limit reached${d}`, hint: "New risk is blocked until tomorrow (UTC), or review the limit on the Risk page.", riskPage: true };
      if (name === "stop_loss_required")
        return { check: name, title: "A stop-loss is required", hint: "Turn the bracket on and set a stop-loss." };
      if (name === "max_open_orders" || name === "order_rate")
        return { check: name, title: `Too many orders${d}`, hint: "Cancel some open orders or wait a minute.", riskPage: name === "max_open_orders" };
      return { check: name, title: `${name.replace(/_/g, " ")}${d}`, hint: "" };
    });
}

/** The largest size that passes the failed size / value limits ("1000 > 50" details), or null. */
export function maxAllowedSize(p: Preview, size: number): number | null {
  let best: number | null = null;
  for (const c of p.risk.checks) {
    if (c.ok) continue;
    const m = /([\d.]+)\s*>\s*([\d.]+)/.exec(c.detail ?? "");
    if (!m) continue;
    const have = Number(m[1]);
    const cap = Number(m[2]);
    let lots: number | null = null;
    if (c.check === "max_order_size") lots = Math.floor(cap);
    else if (have > 0 && (c.check.startsWith("max_") || c.check.startsWith("correlation_group")))
      lots = Math.floor((size * cap) / have); // value grows with size
    if (lots !== null) best = best === null ? lots : Math.min(best, lots);
  }
  return best !== null && best >= 1 && best < size ? best : null;
}

/** The failed checks with one-tap fixes (set leverage, largest allowed size, Risk page). */
export function RiskFixes({
  preview,
  quote,
  symbol,
  onChanged,
  size,
  onSize,
}: {
  preview: Preview | null;
  quote?: Quote;
  symbol: string;
  onChanged: () => void;
  size?: number;
  onSize?: (lots: number) => void;
}) {
  const a = useAction();
  if (!preview || preview.risk.approved) return null;
  const fixes = fixesFor(preview, quote);
  const maxLots = size && onSize ? maxAllowedSize(preview, size) : null;
  const riskPage = fixes.some((f) => f.riskPage);
  const setLev = (x: number) =>
    a.run(async () => {
      const r = await post<IntentResult>("/leverage?wait_s=8", { symbol, leverage: String(x) });
      if (r.status === "done") toast("ok", `Leverage for ${symbol} set to ${x}x`);
      else toast("error", `Leverage: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}`);
      onChanged();
    });
  return (
    <div className="risk-fixes" role="alert" data-testid="risk-fixes">
      <b>Risk would refuse this order:</b>
      <ul>
        {fixes.map((f) => (
          <li key={f.check}>
            <div>{f.title}</div>
            {f.hint && <div className="muted small">{f.hint}</div>}
            <div className="row">
              {f.leverage !== undefined && (
                <button type="button" className="small primary" disabled={a.busy} onClick={() => void setLev(f.leverage ?? 1)}>
                  Set leverage {f.leverage}x
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      <div className="row">
        {maxLots !== null && onSize && (
          <button type="button" className="small primary" onClick={() => onSize(maxLots)}>
            Use {maxLots} lots (largest allowed)
          </button>
        )}
        {riskPage && (
          <button type="button" className="small" onClick={() => navigate("/risk")}>
            Risk limits →
          </button>
        )}
      </div>
      {a.error && <p className="error small">{a.error}</p>}
    </div>
  );
}

/** Leverage choices within Delta's maximum and your Risk limit. */
export function leverageChoices(productMax: number | null, riskMax: number | null): number[] {
  const cap = Math.min(productMax ?? 100, riskMax ?? productMax ?? 100);
  return [1, 2, 3, 5, 10, 15, 20, 25, 50, 75, 100, 150, 200].filter((x) => x <= cap);
}
