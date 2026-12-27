// The words on every coloured button (LONG, SHORT, the selected filter, BUY / SELL / WAIT)
// must be readable in every theme: 4.5:1 or better, the usual minimum for text.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { THEMES } from "./theme";

const css = ["styles.css", "looks.css"]
  .map((f) => readFileSync(new URL(f, import.meta.url), "utf8"))
  .join("\n")
  .replace(/\/\*[\s\S]*?\*\//g, "");
const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1]!.trim(), body: m[2]! }));

function varsOf(theme: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const r of rules)
    if (r.sel === ":root" || r.sel === `:root[data-theme="${theme}"]`)
      for (const m of r.body.matchAll(/--([a-z-]+):\s*(#[0-9a-f]{6})\b/gi)) out[m[1]!] = m[2]!;
  return out;
}
const lum = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const n = parseInt(hex.slice(i, i + 2), 16) / 255;
    return n <= 0.03928 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
};

describe("words on coloured buttons", () => {
  it.each(THEMES.map(([t]) => t))("%s: readable on green, red, amber and the accent", (theme) => {
    const v = varsOf(theme);
    for (const k of ["pos", "neg", "warn", "accent"])
      expect(contrast(v[k]!, v[`on-${k}`]!), `${theme} ${k}`).toBeGreaterThanOrEqual(4.5);
  });

  it("no rule puts plain white on a theme's green, red or accent", () => {
    const bad = rules.filter(
      (r) => /background(-color)?:\s*var\(--(pos|neg|warn|accent)\b/.test(r.body) && /(^|[\s;])color:\s*(#fff(fff)?|white)\b/.test(r.body),
    );
    expect(bad.map((r) => r.sel)).toEqual([]);
  });
});
