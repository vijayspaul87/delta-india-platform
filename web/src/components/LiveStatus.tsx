import { useNow } from "../hooks";
import { Link } from "../router";
import { useLive } from "../stream";
import { trouble } from "../trouble";

/** One line that shows only while something is wrong. `floating`: the full-screen charts, which
 * have no app header. */
export function LiveStatus({ floating = false }: { floating?: boolean }) {
  const connected = useLive((s) => s.connected);
  const since = useLive((s) => s.since);
  const health = useLive((s) => s.health);
  const now = useNow(2000);
  // read with the clock, not subscribed: prices arrive many times a second
  const priceAt = useLive((s) => (s.priceAt === null ? null : Math.floor(s.priceAt / 5000) * 5000));
  const t = trouble({ connected, since, health, priceAt }, now);
  if (!t) return null;
  return (
    <div className={`live-status ${t.tone} ${floating ? "floating" : "banner"}`} role="alert" data-testid="live-status">
      <span>{t.text}</span> {connected && <Link to="/server">See Server →</Link>}
    </div>
  );
}
