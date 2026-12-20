/** "Trail stop" and "Part profit" boxes for an order that opens or adds to a position. A box
 * starts as the Risk page switch says (my_trail_all / my_partial_all); ticking or unticking it
 * decides for this order only. Both need a stop-loss (R is measured from it). */
export function PlanBoxes({
  limits,
  trail,
  partial,
  onTrail,
  onPartial,
  disabled,
}: {
  limits: Record<string, unknown> | undefined;
  trail: boolean | undefined;
  partial: boolean | undefined;
  onTrail: (on: boolean) => void;
  onPartial: (on: boolean) => void;
  disabled?: boolean;
}) {
  const pct = Number(limits?.order_partial_pct ?? 50);
  const r = Number(limits?.order_partial_r ?? 1);
  const why = disabled ? "Needs a stop-loss" : undefined;
  return (
    <div className="plan-boxes">
      <label
        className="check trail-box"
        title={
          why ??
          "Moves your stop to break-even (plus fees) at +1R, then follows the price from +1.5R (Risk page: 'Your orders'). Off: the stop stays where you put it."
        }
      >
        <input
          type="checkbox"
          checked={!disabled && (trail ?? limits?.my_trail_all === true)}
          disabled={disabled}
          onChange={(e) => onTrail(e.target.checked)}
        />{" "}
        Trail stop
      </label>
      <label
        className="check trail-box"
        title={
          why ??
          `Closes ${pct}% of the position once the price is ${r}R in profit; the stop and the target keep the rest.`
        }
      >
        <input
          type="checkbox"
          checked={!disabled && (partial ?? limits?.my_partial_all === true)}
          disabled={disabled}
          onChange={(e) => onPartial(e.target.checked)}
        />{" "}
        Part profit ({pct}% at +{r}R)
      </label>
    </div>
  );
}

/** Now is one of your losing hours (Risk page / Report card). Warn: tick "Trade anyway" for
 * this order; block: Risk refuses orders that add risk (closing is still allowed). */
export function BadHourNotice({
  badHour,
  ok,
  onOk,
}: {
  badHour: { mode: "warn" | "block"; hour: number } | null | undefined;
  ok: boolean;
  onOk: (v: boolean) => void;
}) {
  if (!badHour) return null;
  const h = String(badHour.hour).padStart(2, "0");
  if (badHour.mode === "block")
    return (
      <p className="warn" data-testid="bad-hour">
        {h}:00 IST is one of your losing hours: new orders are blocked (Risk page).
      </p>
    );
  return (
    <div className="warn bad-hour" data-testid="bad-hour">
      <span>{h}:00 IST is one of your losing hours (Report card).</span>{" "}
      <label className="check">
        <input type="checkbox" checked={ok} onChange={(e) => onOk(e.target.checked)} /> Trade anyway
      </label>
    </div>
  );
}

/** The order may go: not in a warned losing hour, or you ticked "Trade anyway". */
export function hourCleared(badHour: { mode: string } | null | undefined, ok: boolean): boolean {
  return !badHour || badHour.mode !== "warn" || ok;
}
