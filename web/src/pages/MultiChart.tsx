import { DockSlot } from "../components/DockSlot";
import { useState } from "react";
import type { AppConfig, Product } from "../api";
import { ChartOrderCard } from "../components/ChartOrderCard";
import { WindowBrand } from "../components/Logo";
import { KillSwitch } from "../components/KillSwitch";
import { useQuery } from "../hooks";
import { useIsPhone } from "./QuickTrade";
import { Card, Tabs } from "../components/ui";
import { Charts, MULTI_TAB_URL } from "./Charts";

export interface Panel {
  symbol: string;
  res: string;
}

const KEY = "ta.multichart";
const LAYOUTS = [
  ["1", "1 chart"],
  ["2", "2 side by side"],
  ["4", "2 × 2"],
] as const;
type LayoutN = (typeof LAYOUTS)[number][0];

/** Four panels by default: the trade timeframes of the strategies, BTC first. */
export function defaultPanels(
  symbols: string[],
  resolutions: string[],
): Panel[] {
  const sym = symbols[0] ?? "BTCUSD";
  const pick = (r: string, fallback: string) =>
    resolutions.includes(r) ? r : fallback;
  const any = resolutions[0] ?? "1m";
  return [
    { symbol: sym, res: pick("7m", any) },
    { symbol: sym, res: pick("30m", any) },
    { symbol: sym, res: pick("4h", pick("1h", any)) },
    { symbol: sym, res: pick("15m", any) },
  ];
}

function load(cfg: AppConfig): { n: LayoutN; panels: Panel[] } {
  const base = defaultPanels(cfg.symbols, cfg.resolutions);
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "null") as {
      n?: string;
      panels?: Panel[];
    } | null;
    const n = (["1", "2", "4"].includes(v?.n ?? "") ? v!.n : "2") as LayoutN;
    const panels = base.map((p, i) => {
      const s = v?.panels?.[i];
      if (!s || !cfg.symbols.includes(s.symbol)) return p;
      // a timeframe that is gone (3m): the panel keeps its symbol, on 7m
      const res = cfg.resolutions.includes(s.res) ? s.res : "7m";
      return cfg.resolutions.includes(res) ? { ...s, res } : p;
    });
    return { n, panels };
  } catch {
    return { n: "2", panels: base };
  }
}

/** Several charts at once (like Delta's multi-chart): 1, 2 or 4, each with its own symbol and
 * timeframe; the layout is remembered on this device. */
export function MultiChart({
  cfg,
  standalone = false,
}: {
  cfg: AppConfig;
  standalone?: boolean;
}) {
  const [state, setState] = useState(() => load(cfg));
  const save = (s: { n: LayoutN; panels: Panel[] }) => {
    setState(s);
    try {
      localStorage.setItem(KEY, JSON.stringify(s));
    } catch {
      /* storage blocked */
    }
  };
  // a phone shows one chart (side by side does not fit), the trading band docked at the bottom
  const phone = useIsPhone(700);
  const shown = state.panels.slice(0, phone ? 1 : Number(state.n));
  // the trading band (full window): collapsed to one line, opens on a click
  const [tradeSym, setTradeSym] = useState<string | null>(null);
  const bandSym =
    tradeSym && shown.some((p) => p.symbol === tradeSym) ? tradeSym : (shown[0]?.symbol ?? "BTCUSD");
  const products = useQuery<Product[]>(standalone ? "/market/products" : null);
  const tabs = (
    <Tabs
      tabs={LAYOUTS}
      value={state.n}
      onChange={(n) => save({ ...state, n })}
    />
  );
  return (
    <div className={`${standalone ? "multi-full" : ""}${phone ? " multi-phone" : ""}`.trim() || undefined}>
      {standalone ? (
        <div className="row multi-bar">
          <WindowBrand />
          <b>Multi-chart</b>
          {!phone && tabs}
          <span className="spacer" />
          <DockSlot />
          <KillSwitch />
        </div>
      ) : (
        <Card
          title="Multi-chart"
          actions={
            <>
              {!phone && tabs}
              <a
                className="button small"
                href={MULTI_TAB_URL}
                target="_blank"
                rel="noopener"
                aria-label="Multi-chart full window (new tab)"
              >
                ⤢ Full window
              </a>
            </>
          }
        >
          <p className="muted small">
            Each chart has its own symbol and timeframe (and its own ⤢ Full
            screen tab). Indicators and drawings are shared settings.
          </p>
        </Card>
      )}
      {standalone && (
        <div className="multi-band">
          <ChartOrderCard
            key={bandSym /* a new symbol starts a clean ticket: no sizes or stops carried over */}
            sym={bandSym}
            product={products.data?.find((p) => p.symbol === bandSym)}
            openKey="ta.co.open.multi"
            startOpen={false}
            symbols={shown.map((p) => p.symbol)}
            onSymbol={setTradeSym}
          />
        </div>
      )}
      <div className={`multi-grid n${phone ? "1" : state.n}`} data-testid="multichart">
        {shown.map((p, i) => (
          <div
            key={`${i}-${p.symbol}`}
            className="multi-panel"
            data-testid={`panel-${i}`}
          >
            <Charts
              cfg={cfg}
              symbol={p.symbol}
              initialRes={p.res}
              rail
              onRes={(res) =>
                save({
                  ...state,
                  panels: state.panels.map((x, j) => (j === i ? { ...x, res } : x)),
                })
              }
              onSymbol={(symbol) =>
                save({
                  ...state,
                  panels: state.panels.map((x, j) =>
                    j === i ? { ...x, symbol } : x,
                  ),
                })
              }
            />
          </div>
        ))}
      </div>
    </div>
  );
}
