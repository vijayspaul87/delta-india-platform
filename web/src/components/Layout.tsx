import type { ReactNode } from "react";
import { Link, usePath } from "../router";
import { deadmanStatus } from "../deadman";
import { useNow } from "../hooks";
import { useLive } from "../stream";
import { KillSwitch } from "./KillSwitch";

export const NAV: [string, string][] = [
  ["/", "Dashboard"],
  ["/trade", "Trade"],
  ["/positions", "Positions"],
  ["/orders", "Orders"],
  ["/history", "History"],
  ["/strategies", "Strategies"],
  ["/risk", "Risk"],
  ["/audit", "Audit"],
  ["/settings", "Settings"],
];

export function Layout({
  env,
  user,
  children,
}: {
  env: string;
  user: string;
  children: ReactNode;
}) {
  const path = usePath();
  const connected = useLive((s) => s.connected);
  const kill = useLive((s) => s.kill?.active === true);
  const health = useLive((s) => s.health);
  const now = useNow(5000);
  const dm = deadmanStatus(health, now / 1000);
  const section = "/" + (path.split("/")[1] ?? "");
  return (
    <div className="app">
      <header className="top">
        <Link to="/" className="brand">
          Delta India
        </Link>
        <span className={`badge ${env === "testnet" ? "testnet" : "prod"}`}>
          {env === "testnet" ? "DEMO / TESTNET" : env.toUpperCase()}
        </span>
        <span
          className={`dot ${connected ? "on" : "off"}`}
          title={connected ? "live" : "reconnecting"}
          aria-label={connected ? "live" : "offline"}
        />
        <span className="spacer" />
        <Link
          to="/"
          className={`badge deadman ${dm.state}`}
          title={dm.detail}
          data-testid="deadman"
        >
          <span className="dm-long">{dm.label}</span>
          <span className="dm-short" aria-hidden="true">
            {dm.state === "ok"
              ? "Dead-man ✓"
              : dm.state === "off"
                ? "Trading off"
                : "Dead-man ✗"}
          </span>
        </Link>
        <span className="muted user">{user}</span>
        <KillSwitch />
      </header>
      {kill && (
        <div className="banner danger" role="alert">
          Kill switch is active: only cancels and reduce-only closes are
          allowed.
        </div>
      )}
      <nav className="nav">
        {NAV.map(([to, label]) => (
          <Link key={to} to={to} className={section === to ? "on" : ""}>
            {label}
          </Link>
        ))}
      </nav>
      <main>{children}</main>
    </div>
  );
}
