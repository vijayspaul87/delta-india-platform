/** Pine Script–style series helpers. `NaN` plays Pine's `na`: comparisons with it are false,
 * arithmetic with it gives NaN, as in Pine. Each function returns one value per bar. */
export const isNa = (v) => Number.isNaN(v);
export const nz = (v, r = 0) => (Number.isNaN(v) ? r : v);
/** ta.sma: na until `len` bars, and while any value in the window is na. */
export function sma(src, len) {
    const out = new Array(src.length).fill(NaN);
    let sum = 0;
    let nas = 0;
    for (let i = 0; i < src.length; i++) {
        const v = src[i];
        if (isNa(v))
            nas++;
        else
            sum += v;
        if (i >= len) {
            const old = src[i - len];
            if (isNa(old))
                nas--;
            else
                sum -= old;
        }
        if (i >= len - 1 && nas === 0)
            out[i] = sum / len;
    }
    return out;
}
/** Pine's recursive average, seeded with ta.sma (the reference implementation of ta.ema and
 * ta.rma in the Pine manual): sum := na(sum[1]) ? sma(src, len) : a * src + (1 - a) * sum[1]. */
function seeded(src, len, alpha) {
    const seed = sma(src, len);
    const out = new Array(src.length).fill(NaN);
    let prev = NaN;
    for (let i = 0; i < src.length; i++) {
        prev = isNa(prev) ? seed[i] : alpha * src[i] + (1 - alpha) * prev;
        out[i] = prev;
    }
    return out;
}
export const ema = (src, len) => seeded(src, len, 2 / (len + 1));
export const rma = (src, len) => seeded(src, len, 1 / len);
export function vwma(src, vol, len) {
    const pv = sma(src.map((v, i) => v * vol[i]), len);
    const v = sma(vol, len);
    return pv.map((x, i) => x / v[i]);
}
/** ta.tr (handle_na = false): na on the first bar. */
export function trueRange(high, low, close) {
    return high.map((h, i) => i === 0 ? NaN : Math.max(h - low[i], Math.abs(h - close[i - 1]), Math.abs(low[i] - close[i - 1])));
}
export const change = (src) => src.map((v, i) => (i === 0 ? NaN : v - src[i - 1]));
/** ta.highest / ta.lowest over the last `len` bars including this one; na until `len` bars. */
export function highest(src, len) {
    return src.map((_, i) => (i < len - 1 ? NaN : Math.max(...src.slice(i - len + 1, i + 1))));
}
export function lowest(src, len) {
    return src.map((_, i) => (i < len - 1 ? NaN : Math.min(...src.slice(i - len + 1, i + 1))));
}
/** Value `back` bars ago (Pine's src[back]); na before the first bar. */
export const at = (src, i, back = 0) => (i - back < 0 ? NaN : src[i - back]);
export const crossover = (a, level, i) => at(a, i) > level && at(a, i, 1) <= level;
export const crossunder = (a, level, i) => at(a, i) < level && at(a, i, 1) >= level;
/** ta.barssince: bars since `cond` was last true; na if it never was. */
export function barssince(cond) {
    const out = new Array(cond.length).fill(NaN);
    let last = -1;
    for (let i = 0; i < cond.length; i++) {
        if (cond[i])
            last = i;
        out[i] = last < 0 ? NaN : i - last;
    }
    return out;
}
export function hex(h, transparency = 0) {
    const n = parseInt(h.replace("#", ""), 16);
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255, a: 1 - transparency / 100 };
}
/** color.from_gradient: linear blend of two colours by where `v` sits in [lo, hi] (clamped). */
export function gradient(v, lo, hi, c1, c2) {
    const t = hi === lo || isNa(v) ? 0 : Math.min(1, Math.max(0, (v - lo) / (hi - lo)));
    const mix = (x, y) => x + (y - x) * t;
    return { r: mix(c1.r, c2.r), g: mix(c1.g, c2.g), b: mix(c1.b, c2.b), a: mix(c1.a, c2.a) };
}
export const css = (c) => `rgba(${Math.round(c.r)}, ${Math.round(c.g)}, ${Math.round(c.b)}, ${Math.round(c.a * 1000) / 1000})`;
