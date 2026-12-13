import type { Dec } from "../api";
import { inrText, useUsdInr } from "../inr";

/** "≈ ₹5,845" under or next to a dollar amount, when a USD -> INR rate is set. */
export function Inr({
  usd,
  signed = false,
}: {
  usd: Dec | null | undefined;
  signed?: boolean;
}) {
  const r = useUsdInr();
  const t = inrText(usd, r, signed);
  return t ? <span className="inr">{t}</span> : null;
}
