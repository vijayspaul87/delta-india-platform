/** GET /push/route (engine/common/alertroute.py): which trade ideas leave the app. */
export interface AlertRoute {
  strong_only: boolean;
  changed_at: string;
  changed_by: string;
  kept: { kind: string; name: string; n: number }[];
  last_strong: { ts: string; title: string } | null;
}

const STRONG = ["signal.strong", "signal.calm"];

/** A STRONG buy or sell (not a STRONG that says WAIT). */
export function isStrong(kind: string, d: Record<string, unknown>): boolean {
  const v = d.verdict as { call?: string } | undefined;
  return STRONG.includes(kind) && v?.call !== "WAIT";
}

/** Any other trade idea, or how one ended: it does not interrupt while STRONG only is on. */
export function isWeakerIdea(kind: string, d: Record<string, unknown>): boolean {
  return (kind === "setup" || kind.startsWith("signal.")) && !isStrong(kind, d);
}
