/** GET /push/route (engine/common/alertroute.py): which trade ideas leave the app. */
export interface AlertRoute {
  strong_only: boolean;
  changed_at: string;
  changed_by: string;
  kept: { kind: string; name: string; n: number }[];
  last_sent: { ts: string; title: string } | null;
}

const STRONG = ["signal.strong", "signal.calm", "signal.again", "signal.confirm"];

/** A STRONG or PROBABLE buy or sell (not one that says WAIT). */
export function isBest(kind: string, d: Record<string, unknown>): boolean {
  if (d.in_trade) return false; // a second chance, and you are in that symbol already
  const v = d.verdict as { call?: string } | undefined;
  return (STRONG.includes(kind) || (kind === "signal.confluence" && d.strong === true)) && v?.call !== "WAIT";
}

/** Any other trade idea, or how one ended: it does not interrupt while the switch is on. */
export function isWeakerIdea(kind: string, d: Record<string, unknown>): boolean {
  return (kind === "setup" || kind.startsWith("signal.")) && !isBest(kind, d);
}
