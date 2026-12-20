import { useCallback, useEffect, useState } from "react";
import { BotPage } from "./pages/Bot";
import { JarvisPage } from "./pages/Jarvis";
import { Server } from "./pages/Server";
import {
  ApiError,
  get,
  setAuthLostHandler,
  type AppConfig,
  type KillState,
  type Me,
} from "./api";
import { Layout } from "./components/Layout";
import { StepUpDialog } from "./components/StepUp";
import { Toasts, toast } from "./components/ui";
import { useIdleLock } from "./lock";
import { Audit } from "./pages/Audit";
import { Dashboard } from "./pages/Dashboard";
import { Journal } from "./pages/Journal";
import { MultiChart } from "./pages/MultiChart";
import { Commands } from "./pages/Commands";
import { EconCalendar, MarketNews } from "./components/MarketNews";
import { UrgentPopups } from "./components/UrgentPopups";
import { soundsFor } from "./sounds";
import { setUsdInr } from "./inr";
import { History } from "./pages/History";
import { Lock } from "./pages/Lock";
import { Login } from "./pages/Login";
import { Orders } from "./pages/Orders";
import { Positions } from "./pages/Positions";
import { Risk } from "./pages/Risk";
import { Settings } from "./pages/Settings";
import { Strategies } from "./pages/Strategies";
import { Trade } from "./pages/Trade";
import { BASE, match, usePath } from "./router";
import { JarvisAnywhere } from "./components/JarvisAnywhere";
import { Charts } from "./pages/Charts";
import { live } from "./stream";

type Boot =
  | { state: "loading" }
  | { state: "out" }
  | { state: "in"; me: Me; cfg: AppConfig };

export function App() {
  const [boot, setBoot] = useState<Boot>({ state: "loading" });

  const load = useCallback(
    () =>
      Promise.all([
        get<Me>("/auth/me"),
        get<AppConfig>("/app-config"),
        get<KillState>("/kill-switch"),
      ])
        .then(([me, cfg, kill]) => {
          live.setKill(kill);
          live.start();
          setUsdInr(cfg.usd_inr);
          setBoot({ state: "in", me, cfg });
        })
        .catch((e: unknown) => {
          if (!(e instanceof ApiError && e.status === 401))
            toast(
              "error",
              `Cannot reach the API: ${e instanceof Error ? e.message : String(e)}`,
            );
          setBoot({ state: "out" });
        }),
    [],
  );

  useEffect(() => {
    const lost = () => {
      live.stop();
      setBoot({ state: "out" });
    };
    setAuthLostHandler(lost);
    live.onUnauthorized = lost;
    void load();
    return () => setAuthLostHandler(null);
  }, [load]);

  const idleMin = boot.state === "in" ? boot.cfg.session_idle_min : 15;
  const { locked, unlock } = useIdleLock(boot.state === "in", idleMin);

  useEffect(() => {
    if (locked) live.stop();
  }, [locked]);

  if (boot.state === "loading")
    return <div className="center muted">Loading…</div>;
  if (boot.state === "out")
    return (
      <>
        <Login onDone={() => void load()} />
        <Toasts />
      </>
    );
  if (locked)
    return (
      <>
        <Lock
          user={boot.me.user}
          onUnlocked={() => {
            unlock();
            live.start();
          }}
          onSignedOut={() => setBoot({ state: "out" })}
        />
        <StepUpDialog />
        <Toasts />
      </>
    );
  if (pathNow() === "/multichart/full")
    // the multi-chart in its own tab: the whole window, no app menu
    return (
      <>
        <MultiChart cfg={boot.cfg} standalone />
        <StepUpDialog />
        <UrgentPopups />
        <Toasts />
      </>
    );
  const tab = match("/chart/:symbol", pathNow());
  if (tab)
    // the chart in its own browser tab ("⤢ Full screen"): the whole window, no app menu
    return (
      <>
        <Charts
          cfg={boot.cfg}
          symbol={tab.symbol}
          standalone
          initialRes={new URLSearchParams(window.location.search).get("res") ?? undefined}
        />
        <JarvisAnywhere path="/chart" />
        <StepUpDialog />
        <UrgentPopups />
        <Toasts />
      </>
    );
  return (
    <>
      <Layout env={boot.cfg.env} user={boot.me.user}>
        <Routes cfg={boot.cfg} onSignedOut={() => setBoot({ state: "out" })} />
      </Layout>
      <StepUpDialog />
      <UrgentPopups />
      <OrderSounds />
      <Toasts />
    </>
  );
}

function Routes({
  cfg,
  onSignedOut,
}: {
  cfg: AppConfig;
  onSignedOut: () => void;
}) {
  const path = usePath();
  let m: Record<string, string> | null;
  if (path === "/") return <Dashboard />;
  if ((m = match("/trade/:symbol?", path)))
    // keyed: a new symbol starts a clean ticket (no limit price, stop or size carried over)
    return <Trade key={m.symbol ?? ""} cfg={cfg} symbol={m.symbol} />;
  if (path === "/positions") return <Positions />;
  if (path === "/orders") return <Orders />;
  if ((m = match("/history/:tab?", path))) return <History tab={m.tab} />;
  if ((m = match("/journal/:tab?", path))) return <Journal cfg={cfg} tab={m.tab} />;
  if (path === "/news")
    return (
      <>
        <EconCalendar />
        <MarketNews />
      </>
    );
  if (path === "/bot") return <BotPage />;
  if (path === "/jarvis") return <JarvisPage />;
  if (path === "/server") return <Server />;
  if (path === "/commands") return <Commands />;
  if (path === "/multichart") return <MultiChart cfg={cfg} />;
  // the chart lives on the Trade screen now; old /charts links still work
  if ((m = match("/charts/:symbol?", path)))
    return <Trade cfg={cfg} symbol={m.symbol} />;
  if ((m = match("/strategies/:name?", path)))
    return <Strategies name={m.name} />;
  if (path === "/risk") return <Risk />;
  if (path === "/audit") return <Audit />;
  if ((m = match("/settings/:tab?", path)))
    return <Settings tab={m.tab} cfg={cfg} onSignedOut={onSignedOut} />;
  return <p className="muted">Not found: {path}</p>;
}

/** Sounds and vibration for order events (src/sounds.ts). */
function OrderSounds() {
  useEffect(() => soundsFor((cb) => live.onEvent(cb)), []);
  return null;
}

/** The app path now (without /app), for the top-level choice of the chart tab. */
function pathNow(): string {
  const p = window.location.pathname;
  const rest = p.startsWith(BASE) ? p.slice(BASE.length) : p;
  return rest.replace(/\/+$/, "") || "/";
}
