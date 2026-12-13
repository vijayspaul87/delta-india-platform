/** Writes engine/tests/fixtures/bayes_parity.json from this file's indicator: the Python port
 * (engine/strategies/bayes.py) must match it bar for bar (engine/tests/unit/test_strategy_ta.py).
 * Runs only with GEN_PARITY=1:  GEN_PARITY=1 npx vitest run src/indicator/parity.gen.test.ts */
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { it } from "vitest";
import {
  DEFAULTS,
  computeBayes,
  type BayesBar,
  type BayesSettings,
} from "./bayes";

// run from web/
const PATH = resolve(
  process.cwd(),
  "../engine/tests/fixtures/bayes_parity.json",
);

it.runIf(process.env.GEN_PARITY === "1")("write the parity fixture", () => {
  const old = JSON.parse(readFileSync(PATH, "utf8")) as {
    note: string;
    bars: BayesBar[];
    cases: { settings: Partial<BayesSettings> }[];
  };
  const extra: Partial<BayesSettings>[] = [
    // hysteresis with the trend gates off: confirmed entries to compare
    {
      use_trend_stack: false,
      use_slope_gate: false,
      use_adx_gate: false,
      cooldown_bars: 3,
    },
  ];
  const settings = [...old.cases.map((c) => c.settings), ...extra].slice(0, 3);
  const idx = (xs: boolean[]) => xs.flatMap((v, i) => (v ? [i] : []));
  const cases = settings.map((p) => {
    const r = computeBayes(old.bars, { ...DEFAULTS, ...p });
    return {
      settings: p,
      posterior: r.posterior.map((x) => Math.round(x * 1e9) / 1e9),
      raw_long: idx(r.rawLong),
      raw_short: idx(r.rawShort),
      long_entry: idx(r.longEntry),
      short_entry: idx(r.shortEntry),
      tp_long: idx(r.tpLong),
      tp_short: idx(r.tpShort),
      zones: r.zones.map((z) => [z.side, z.top, z.btm, z.loc, z.breaker]),
    };
  });
  writeFileSync(
    PATH,
    JSON.stringify({ note: old.note, bars: old.bars, cases }) + "\n",
  );
});
