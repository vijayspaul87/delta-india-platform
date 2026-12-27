import { Suspense, lazy, useCallback, useEffect, useState, type ComponentType, type ReactNode } from "react";
import {
  ApiError,
  get,
  setAuthLostHandler,
  type AppConfig,
  type KillState,
  type Me,
} from "./api";
import { Layout } from "./components/Layout";
import { LiveStatus } from "./components/LiveStatus";
import { forgetAll, useSettled } from "./hooks";
import { StepUpDialog } from "./components/StepUp";
import { Toasts } from "./components/ui";
import { useIdleLock } from "./lock";
import { Dashboard } from "./pages/Dashboard";
import { MultiChart } from "./pages/MultiChart";
import { EconCalendar, MarketNews } from "./components/MarketNews";
import { UrgentPopups } from "./components/UrgentPopups";
import { soundsFor } from "./sounds";
import { setUsdInr } from "./inr";
import { Lock } from "./pages/Lock";
import { Login } from "./pages/Login";
import { Orders } from "./pages/Orders";
import { Positions } from "./pages/Positions";
import { Trade } from "./pages/Trade";
import { match, usePath } from "./router";
import { Dock } from "./components/Dock";
import { JarvisAnywhere } from "./components/JarvisAnywhere";
import { Charts } from "./pages/Charts";
import { live } from "./stream";

/** A screen that is downloaded when first opened (the charts and trading screens load with
 * the app). After a deploy the old file is gone from the server: reload once to get the new
 * app instead of showing an error. */
const pageLoaders: (() => Promise<unknown>)[] = [];

/** After sign-in, fetch every screen's file in the background (one at a time, when the browser
 * is idle), so opening any screen later is instant. */
function preloadPages(): void {
  const idle = (cb: () => void) =>
    "requestIdleCallback" in window ? window.requestIdleCallback(cb) : setTimeout(cb, 300);
  const next = (i: number) => {
    const load = pageLoaders[i];
    if (load) idle(() => void load().catch(() => undefined).then(() => next(i + 1)));
  };
  next(0);
}

function lazyPage<P>(load: () => Promise<ComponentType<P>>) {
  pageLoaders.push(load);
  return lazy(async () => {
    try {
      const page = await load();
      sessionStorage.removeItem("page-reload");
      return { default: page };
    } catch (e) {
      if (!sessionStorage.getItem("page-reload")) {
        sessionStorage.setItem("page-reload", "1");
        window.location.reload();
        return { default: (() => null) as ComponentType<P> };
      }
      throw e;
    }
  });
}
const BotPage = lazyPage(() => import("./pages/Bot").then((m) => m.BotPage));
const JarvisPage = lazyPage(() => import("./pages/Jarvis").then((m) => m.JarvisPage));
const Server = lazyPage(() => import("./pages/Server").then((m) => m.Server));
const Audit = lazyPage(() => import("./pages/Audit").then((m) => m.Audit));
const Journal = lazyPage(() => import("./pages/Journal").then((m) => m.Journal));
const Commands = lazyPage(() => import("./pages/Commands").then((m) => m.Commands));
const History = lazyPage(() => import("./pages/History").then((m) => m.History));
const Risk = lazyPage(() => import("./pages/Risk").then((m) => m.Risk));
const Review = lazyPage(() => import("./pages/Review").then((m) => m.Review));
const Settings = lazyPage(() => import("./pages/Settings").then((m) => m.Settings));
const Strategies = lazyPage(() => import("./pages/Strategies").then((m) => m.Strategies));

type Boot =
  | { state: "loading"; offline?: boolean }
  | { state: "out" }
  | { state: "in"; me: Me; cfg: AppConfig };

export function App() {
  const [boot, setBoot] = useState<Boot>({ state: "loading" });
  // the window's path: moving between the chart tab, the multi-chart window and the app is a
  // client-side switch (no page reload, no second boot of the app)
  const path = usePath();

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
          if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
            setBoot({ state: "out" });
            return;
          }
          // no answer (waking up, wifi, a restart) is not a logout: wait and try again
          setBoot({ state: "loading", offline: true });
        }),
    [],
  );

  useEffect(() => {
    const lost = () => {
      live.stop();
      forgetAll();
      setBoot({ state: "out" });
    };
    setAuthLostHandler(lost);
    live.onUnauthorized = lost;
    void load();
    return () => setAuthLostHandler(null);
  }, [load]);

  const offline = boot.state === "loading" && !!boot.offline;
  useEffect(() => {
    if (!offline) return;
    const id = setInterval(() => void load(), 4000);
    return () => clearInterval(id);
  }, [offline, load]);

  const idleMin = boot.state === "in" ? boot.cfg.session_idle_min : 60;
  const { locked, unlock } = useIdleLock(boot.state === "in", idleMin);

  useEffect(() => {
    if (locked) live.stop();
  }, [locked]);
  const signedIn = boot.state === "in";
  useEffect(() => {
    if (signedIn) preloadPages();
  }, [signedIn]);

  if (boot.state === "loading")
    return (
      <div className="center muted" role="status">
        {boot.offline ? "Can't reach the server. Trying again…" : "Loading…"}
      </div>
    );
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
          onSignedOut={() => {
            forgetAll();
            setBoot({ state: "out" });
          }}
        />
        <StepUpDialog />
        <Toasts />
      </>
    );
  if (path === "/multichart/full")
    // the multi-chart in its own tab: the whole window, no app menu
    return (
      <>
        <MultiChart cfg={boot.cfg} standalone />
        <Dock />
        <StepUpDialog />
        <LiveStatus floating />
        <UrgentPopups />
        <Toasts />
      </>
    );
  const tab = match("/chart/:symbol", path);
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
        <Dock />
        <JarvisAnywhere path="/chart" />
        <StepUpDialog />
        <LiveStatus floating />
        <UrgentPopups />
        <Toasts />
      </>
    );
  return (
    <>
      <Layout env={boot.cfg.env} user={boot.me.user}>
        <Suspense fallback={<p className="muted">Loading…</p>}>
          <Routes
            cfg={boot.cfg}
            onSignedOut={() => {
              forgetAll();
              setBoot({ state: "out" });
            }}
          />
        </Suspense>
      </Layout>
      <Dock />
      <StepUpDialog />
      <UrgentPopups />
      <OrderSounds />
      <Toasts />
    </>
  );
}

/** A screen made of cards that load on their own: shown once they are filled (400 ms at most). The
 * trading screens never wait. */
function Whole({ children }: { children: ReactNode }) {
  return <div className={useSettled() ? "whole" : "whole wait"}>{children}</div>;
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
  if (path === "/") return <Whole key="home"><Dashboard /></Whole>;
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
  if (path === "/bot") return <Whole key="bot"><BotPage /></Whole>;
  if (path === "/jarvis") return <Whole key="jarvis"><JarvisPage /></Whole>;
  if (path === "/server") return <Server />;
  if (path === "/commands") return <Commands />;
  if (path === "/multichart") return <MultiChart cfg={cfg} />;
  // the chart lives on the Trade screen now; old /charts links still work
  if ((m = match("/charts/:symbol?", path)))
    return <Trade cfg={cfg} symbol={m.symbol} />;
  if ((m = match("/strategies/:name?", path)))
    return <Whole key="strategies"><Strategies name={m.name} /></Whole>;
  if (path === "/review") return <Whole key="review"><Review /></Whole>;
  if (path === "/risk") return <Whole key="risk"><Risk /></Whole>;
  if (path === "/audit") return <Audit />;
  if ((m = match("/settings/:tab?", path)))
    return <Whole key="settings"><Settings tab={m.tab} cfg={cfg} onSignedOut={onSignedOut} /></Whole>;
  return <p className="muted">Not found: {path}</p>;
}

/** Sounds and vibration for order events (src/sounds.ts). */
function OrderSounds() {
  useEffect(() => soundsFor((cb) => live.onEvent(cb)), []);
  return null;
}

