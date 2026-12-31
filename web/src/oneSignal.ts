/** "One signal" (owner, 2026-12-31: too many arrows): only the running STRONG or PROBABLE trade is
 * drawn. It is the normal state of the chart; the layers it switches off are remembered on this
 * device and come back when it is switched off. Your own trades and drawings are never touched. */
export const BOX_LAYER = "ta.chart.box";
/** Every layer that draws its own signs, levels or lines, and whether it is on by default. */
export const NOISE: Record<string, boolean> = {
  "ta.chart.signals": false,
  "ta.chart.strong": true,
  "ta.chart.patterns": true,
  "ta.chart.ob": true,
  "ta.chart.smc": false,
  "ta.chart.big": false,
  "ta.chart.zones": true,
  "ta.chart.va": true,
  "ta.chart.livefrvp": true,
  "ta.chart.trendlines": true,
  "ta.chart.table": false,
};
const BEFORE = "ta.chart.before-one";
export const STARTED = "ta.chart.one-signal.v1";
type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const on = (s: Store, k: string, dflt: boolean) => {
  const v = s.getItem(k);
  return v === null ? dflt : v === "1";
};

export function isOne(s: Store): boolean {
  return on(s, BOX_LAYER, true) && Object.entries(NOISE).every(([k, d]) => !on(s, k, d));
}

/** Switch it on or off; asking twice changes nothing. */
export function setOne(want: boolean, s: Store = localStorage): void {
  try {
    if (isOne(s) === want) return;
    if (want) {
      s.setItem(BEFORE, JSON.stringify(Object.keys(NOISE).filter((k) => on(s, k, NOISE[k]!))));
      for (const k of Object.keys(NOISE)) s.setItem(k, "0");
      s.setItem(BOX_LAYER, "1");
      return;
    }
    let was: string[] = [];
    try {
      was = JSON.parse(s.getItem(BEFORE) ?? "[]") as string[];
    } catch {
      /* unreadable: the usual layers */
    }
    for (const [k, d] of Object.entries(NOISE))
      s.setItem(k, (was.length ? was.includes(k) : d) ? "1" : "0");
  } catch {
    /* storage blocked */
  }
}

/** The first time on a device: start with one signal. */
export function startOne(s: Store = localStorage): void {
  try {
    if (s.getItem(STARTED)) return;
    s.setItem(STARTED, "1");
    setOne(true, s);
  } catch {
    /* storage blocked */
  }
}
