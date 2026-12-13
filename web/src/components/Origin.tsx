import { Badge } from "./ui";

/** Who placed an order / opened a position: the bot and the guard get badges. */
export function Origin({ origin }: { origin: string | null | undefined }) {
  const o = origin ?? "—";
  if (o === "bot") return <Badge kind="critical">🤖 BOT</Badge>;
  if (o === "guard") return <Badge kind="important">🛡 GUARD</Badge>;
  return <>{o}</>;
}
