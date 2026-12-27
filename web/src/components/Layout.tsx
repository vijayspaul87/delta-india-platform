import { useEffect, useRef, useState, type ReactNode } from "react";
import { deadmanStatus } from "../deadman";
import { useNow } from "../hooks";
import { Link, usePath } from "../router";
import { watchTables } from "../stackTables";
import { useLive } from "../stream";
import { TextSizePick } from "./TextSize";
import { THEMES, setTheme, useTheme, type Theme } from "../theme";
import { AiSpend } from "./AiSpend";
import { Clock } from "./Clock";
import { DockSlot } from "./DockSlot";
import { JarvisHeadsUp } from "./JarvisHeadsUp";
import { JarvisAnywhere } from "./JarvisAnywhere";
import { ICONS } from "./icons";
import { KillSwitch } from "./KillSwitch";
import { LiveStatus } from "./LiveStatus";
import { LogoMark, Wordmark } from "./Logo";
import { MindsetTicker } from "./Mindset";

// Shown in the phone bottom bar; the rest sit behind "More".
export const PHONE_NAV = new Set(["/", "/trade", "/positions", "/news"]);
/** Seldom needed: behind "More" on a desktop too. */
const RARE_NAV = new Set(["/strategies", "/audit", "/server", "/commands"]);

export const NAV: [string, string][] = [
  ["/", "Dashboard"],
  ["/trade", "Trade"],
  ["/positions", "Positions"],
  ["/orders", "Orders"],
  ["/history", "History"],
  ["/journal", "Journal"],
  ["/news", "News"],
  ["/bot", "Bot"],
  ["/jarvis", "Jarvis"],
  ["/review", "Weekly review"],
  ["/risk", "Risk"],
  ["/multichart", "Multi-chart"],
  ["/settings", "Settings"],
  ["/strategies", "Strategies"],
  ["/audit", "Audit"],
  ["/server", "Server"],
  ["/commands", "Commands"],
];

const COLLAPSE_KEY = "ta.nav.collapsed";

function initialCollapsed(): boolean {
  try {
    const v = localStorage.getItem(COLLAPSE_KEY);
    if (v !== null) return v === "1";
  } catch {
    /* storage blocked: fall back to the window width */
  }
  return typeof window !== "undefined" && window.innerWidth < 1400;
}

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
  const theme = useTheme();
  const [collapsed, setCollapsed] = useState(initialCollapsed);
  const [more, setMore] = useState(false);
  const mainRef = useRef<HTMLElement>(null);
  useEffect(
    () => (mainRef.current ? watchTables(mainRef.current) : undefined),
    [],
  );
  const toggle = () =>
    setCollapsed((c) => {
      try {
        localStorage.setItem(COLLAPSE_KEY, c ? "0" : "1");
      } catch {
        /* ignore */
      }
      return !c;
    });
  const section = "/" + (path.split("/")[1] ?? "");
  return (
    <div className={`app ${collapsed ? "nav-collapsed" : ""}`}>
      <header className="top">
        <Link to="/" className="brand" aria-label="TradeArena">
          <LogoMark size={30} />
          <Wordmark />
        </Link>
        <span className={`badge ${env === "testnet" ? "testnet" : "prod"}`}>
          {env === "testnet" ? (
            <>
              <span className="hide-phone">DEMO / </span>TESTNET
            </>
          ) : (
            "LIVE"
          )}
        </span>
        <span
          className={`dot ${connected ? "on" : "off"}`}
          title={connected ? "live" : "reconnecting"}
          aria-label={connected ? "live" : "offline"}
        />
        <span className="spacer" />
        <AiSpend top />
        {path !== "/jarvis" && <DockSlot />}
        <Clock className="top-clock" />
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
        <TextSizePick className="theme-pick text-pick" />
        <select
          className="theme-pick"
          aria-label="Theme"
          value={theme}
          onChange={(e) => setTheme(e.target.value as Theme)}
        >
          {THEMES.map(([t, label]) => (
            <option key={t} value={t}>
              {label}
            </option>
          ))}
        </select>
        <KillSwitch />
      </header>
      {env !== "testnet" && (
        <div className="banner live" role="status" data-testid="live-bar">
          LIVE · REAL MONEY on Delta Exchange India · every order is real
        </div>
      )}
      <LiveStatus />
      {kill && (
        <div className="banner danger" role="alert">
          Kill switch is active: only cancels and reduce-only closes are
          allowed.
        </div>
      )}
      <div className="shell">
        <nav className={`nav ${more ? "more-open" : ""}`} aria-label="Main">
          {NAV.map(([to, label]) => (
            <Link
              key={to}
              to={to}
              className={`${section === to ? "on" : ""} ${PHONE_NAV.has(to) ? "pm" : ""} ${RARE_NAV.has(to) ? "rare" : ""}`}
              title={label}
              onClick={() => setMore(false)}
            >
              {ICONS[to]}
              <span className="label">{label}</span>
            </Link>
          ))}
          <button
            type="button"
            className={`nav-more ${more ? "on" : ""} ${!PHONE_NAV.has(section) ? "here" : ""}`}
            aria-expanded={more}
            onClick={() => setMore((m) => !m)}
          >
            {ICONS.more}
            <span className="label">More</span>
          </button>
          {more && (
            <select
              className="nav-theme"
              aria-label="Theme (menu)"
              value={theme}
              onChange={(e) => setTheme(e.target.value as Theme)}
            >
              {THEMES.map(([t, label]) => (
                <option key={t} value={t}>
                  Theme: {label}
                </option>
              ))}
            </select>
          )}
          {more && <TextSizePick className="nav-theme" label="Text size (menu)" />}
          <button
            type="button"
            className="nav-toggle"
            onClick={toggle}
            aria-label={collapsed ? "Expand menu" : "Collapse menu"}
            title={collapsed ? "Expand menu" : "Collapse menu"}
          >
            {collapsed ? ICONS.expand : ICONS.collapse}
          </button>
        </nav>
        <div className="content">
          <MindsetTicker />
          <main ref={mainRef}>{children}</main>
        </div>
      </div>
      <JarvisHeadsUp />
      <JarvisAnywhere />
    </div>
  );
}
