import { describe, expect, it } from "vitest";
import { DEFAULTS, cleanSettings, computeBayes, warmupBars, } from "./bayes";
import { barssince, crossover, ema, gradient, hex, highest, rma, sma, trueRange, vwma, } from "./series";
describe("Pine series helpers", () => {
    it("sma is na until full and while the window holds na", () => {
        expect(sma([1, 2, 3, 4], 2)).toEqual([NaN, 1.5, 2.5, 3.5]);
        expect(sma([1, NaN, 3, 4, 5], 2)).toEqual([NaN, NaN, NaN, 3.5, 4.5]);
    });
    it("ema and rma are seeded with the sma (Pine's reference implementation)", () => {
        expect(ema([1, 2, 3, 4, 5], 3)).toEqual([NaN, NaN, 2, 3, 4]);
        expect(rma([1, 2, 3, 4], 2)).toEqual([NaN, 1.5, 2.25, 3.125]);
    });
    it("vwma, true range, highest, barssince, crossover", () => {
        expect(vwma([10, 20], [1, 3], 2)[1]).toBeCloseTo(17.5);
        expect(trueRange([5, 7], [4, 6], [4.5, 6.5])).toEqual([NaN, 2.5]);
        expect(highest([1, 3, 2, 5], 2)).toEqual([NaN, 3, 3, 5]);
        expect(barssince([false, true, false, false, true])).toEqual([
            NaN,
            0,
            1,
            2,
            0,
        ]);
        expect(crossover([0.4, 0.6], 0.5, 1)).toBe(true);
        expect(crossover([0.5, 0.6], 0.5, 1)).toBe(true);
        expect(crossover([0.6, 0.7], 0.5, 1)).toBe(false);
        expect(crossover([0.4, 0.6], 0.5, 0)).toBe(false); // no previous bar
    });
    it("color.from_gradient clamps and blends", () => {
        const a = hex("#000000");
        const b = hex("#ffffff", 50);
        expect(gradient(-1, 0, 1, a, b)).toEqual(a);
        expect(gradient(2, 0, 1, a, b)).toEqual(b);
        expect(gradient(0.5, 0, 1, a, b)).toEqual({
            r: 127.5,
            g: 127.5,
            b: 127.5,
            a: 0.75,
        });
    });
});
function bars(prices) {
    return prices.map((p, i) => ({
        time: 1_765_000_000 + i * 420,
        open: p,
        high: p * 1.002,
        low: p * 0.998,
        close: p,
        volume: 10,
    }));
}
const SMALL = {
    ...DEFAULTS,
    length: 40,
    gap_length: 30,
    gap: 20,
};
const NO_FILTERS = {
    ...SMALL,
    use_hysteresis: false,
    use_trend_stack: false,
    use_slope_gate: false,
    use_adx_gate: false,
    use_atr_gate: false,
    cooldown_bars: 0,
};
describe("Bayesian + OB indicator", () => {
    it("posterior goes to 1 in an uptrend and 0 in a downtrend; candles take the trend colour", () => {
        const up = computeBayes(bars(Array.from({ length: 400 }, (_, i) => 100 + i)), SMALL);
        expect(up.posterior.at(-1)).toBeGreaterThan(0.95);
        expect(up.candleColor.at(-1)).toBe("rgba(15, 172, 22, 1)"); // #0fac16 at the top
        expect(up.table?.posterior).toBeGreaterThan(0.95);
        const down = computeBayes(bars(Array.from({ length: 400 }, (_, i) => 500 - i)), SMALL);
        expect(down.posterior.at(-1)).toBeLessThan(0.05);
        expect(down.candleColor.at(-1)).toBe("rgba(197, 18, 18, 1)"); // #c51212 at the bottom
    });
    it("without filters, entries are exactly the first bar of each threshold cross", () => {
        const prices = [
            ...Array.from({ length: 200 }, (_, i) => 300 - i),
            ...Array.from({ length: 200 }, (_, i) => 100 + i),
            ...Array.from({ length: 200 }, (_, i) => 300 - i),
        ];
        const r = computeBayes(bars(prices), NO_FILTERS);
        const longs = r.longEntry.flatMap((v, i) => (v ? [i] : []));
        const shorts = r.shortEntry.flatMap((v, i) => (v ? [i] : []));
        expect(longs).toEqual(r.rawLong.flatMap((v, i) => (v ? [i] : [])));
        expect(shorts).toEqual(r.rawShort.flatMap((v, i) => (v ? [i] : [])));
        expect(longs.length).toBeGreaterThan(0);
        expect(shorts.length).toBeGreaterThan(0);
        // the long comes in the rising leg, the last short in the falling leg
        expect(longs.some((i) => i > 200 && i < 400)).toBe(true);
        expect(shorts.some((i) => i > 400)).toBe(true);
    });
    it("filters only ever remove entries; cooldown spaces them out", () => {
        const wiggle = Array.from({ length: 900 }, (_, i) => 200 + 30 * Math.sin(i / 25) + i * 0.05);
        const loose = computeBayes(bars(wiggle), NO_FILTERS);
        // without hysteresis the entries are raw crosses that pass the gates
        const strict = computeBayes(bars(wiggle), {
            ...SMALL,
            use_hysteresis: false,
        });
        const count = (xs) => xs.filter(Boolean).length;
        expect(count(strict.longEntry)).toBeLessThanOrEqual(count(loose.longEntry));
        strict.longEntry.forEach((v, i) => v && expect(loose.rawLong[i]).toBe(true));
        const cooled = computeBayes(bars(wiggle), {
            ...NO_FILTERS,
            cooldown_bars: 100,
        });
        const idx = cooled.longEntry
            .map((v, i) => (v || cooled.shortEntry[i] ? i : -1))
            .filter((i) => i >= 0);
        idx.slice(1).forEach((i, k) => expect(i - idx[k]).toBeGreaterThan(100));
    });
    it("order blocks: zones are well formed; TP marks need a marker mode", () => {
        const wiggle = Array.from({ length: 900 }, (_, i) => 200 + 30 * Math.sin(i / 15));
        const r = computeBayes(bars(wiggle), {
            ...SMALL,
            marker_mode: "Debug – inside any OB",
        });
        expect(r.zones.length).toBeGreaterThan(0);
        expect(r.zones.length).toBeLessThanOrEqual(2 * SMALL.ob_lookback);
        r.zones.forEach((z) => expect(z.top).toBeGreaterThanOrEqual(z.btm));
        const off = computeBayes(bars(wiggle), { ...SMALL, marker_mode: "Off" });
        expect(off.tpLong.some(Boolean) || off.tpShort.some(Boolean)).toBe(false);
        const none = computeBayes(bars(wiggle), { ...SMALL, show_ob: false });
        expect(none.zones).toEqual([]);
    });
    it("is fast enough for 3000 bars with the default settings", () => {
        const prices = Array.from({ length: 3000 }, (_, i) => 50_000 + 500 * Math.sin(i / 40) + (i % 7));
        const t0 = performance.now();
        const r = computeBayes(bars(prices), DEFAULTS);
        expect(r.posterior).toHaveLength(3000);
        expect(performance.now() - t0).toBeLessThan(2000);
        expect(warmupBars(DEFAULTS)).toBe(1510);
    });
    it("cleans settings saved on the server", () => {
        const s = cleanSettings({
            length: 5,
            bayes_thr: 0.6,
            use_adx_gate: "yes",
            marker_mode: "Off",
            junk: 1,
        });
        expect(s.length).toBe(10); // clamped to the input's minimum
        expect(s.bayes_thr).toBe(0.6);
        expect(s.use_adx_gate).toBe(true); // wrong type: default kept
        expect(s.marker_mode).toBe("Off");
        expect(cleanSettings(null)).toEqual(DEFAULTS);
    });
    it("with hysteresis, entries fire on the bar the hold is confirmed (not on the raw cross)", () => {
        const wiggle = Array.from({ length: 1500 }, (_, i) => 200 + 30 * Math.sin(i / 40) + i * 0.02);
        const s = { ...NO_FILTERS, use_hysteresis: true, confirm_bars: 2 };
        const r = computeBayes(bars(wiggle), s);
        const p = r.posterior;
        const lower = s.bayes_thr - s.hyst_margin;
        const upper = s.bayes_thr + s.hyst_margin;
        const shorts = r.shortEntry.flatMap((v, i) => (v ? [i] : []));
        const longs = r.longEntry.flatMap((v, i) => (v ? [i] : []));
        expect(shorts.length).toBeGreaterThan(0);
        expect(longs.length).toBeGreaterThan(0);
        for (const i of shorts) {
            expect(p[i]).toBeLessThan(lower); // held below the band for 2 bars...
            expect(p[i - 1]).toBeLessThan(lower);
            expect(p[i - 2]).toBeGreaterThanOrEqual(lower); // ...and not 3: the first confirmed bar
        }
        for (const i of longs) {
            expect(p[i]).toBeGreaterThan(upper);
            expect(p[i - 1]).toBeGreaterThan(upper);
            expect(p[i - 2]).toBeLessThanOrEqual(upper);
        }
    });
    it("the default filters can fire (they never did: the hold could not pass on the cross bar)", () => {
        // a seeded random walk with slow waves, 7m-like
        let x = 7;
        let px = 50_000;
        const prices = Array.from({ length: 3000 }, (_, i) => {
            x = (x * 1103515245 + 12345) % 2147483648;
            px *= 1 + (x / 2147483648 - 0.5) * 0.006 + Math.sin(i / 120) * 0.0008;
            return px;
        });
        const base = { ...DEFAULTS, length: 100, gap_length: 100, gap: 60 };
        const r = computeBayes(bars(prices), base);
        const n = r.longEntry.filter(Boolean).length + r.shortEntry.filter(Boolean).length;
        expect(n).toBeGreaterThan(0);
    });
});
