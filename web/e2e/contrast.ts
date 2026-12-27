import type { Page } from "@playwright/test";
import { HUD_THEMES, isLight, THEMES } from "../src/theme";

/** Coloured buttons and tags on this page whose words are hard to read (under 4.5:1), in every
 * theme, measured on the real screen: "astral-pulsar: LONG 1.3". */
export async function hardToRead(page: Page): Promise<{ checked: number; bad: string[] }> {
  return page.evaluate(
    (themes) => {
      const canvas = document.createElement("canvas");
      const g = canvas.getContext("2d", { willReadFrequently: true })!;
      const paint = (layers: string[]) => {
        g.clearRect(0, 0, 1, 1);
        for (const c of layers) {
          g.fillStyle = c;
          g.fillRect(0, 0, 1, 1);
        }
        const [r, gr, b] = [...g.getImageData(0, 0, 1, 1).data].map((n) =>
          n / 255 <= 0.03928 ? n / 255 / 12.92 : ((n / 255 + 0.055) / 1.055) ** 2.4,
        ) as [number, number, number];
        return 0.2126 * r + 0.7152 * gr + 0.0722 * b;
      };
      const root = document.documentElement;
      for (const e of document.querySelectorAll<HTMLElement>("body, body *")) if (e.style) e.style.transition = "none"; // no half-faded colours
      const before = { ...root.dataset };
      const bad: string[] = [];
      let checked = 0;
      for (const { theme, tone, look } of themes) {
        root.dataset.theme = theme;
        root.dataset.tone = tone;
        if (look) root.dataset.look = look;
        else delete root.dataset.look;
        for (const e of document.querySelectorAll<HTMLElement>(
          "button:is(.on, .primary, .buy, .sell, .kill, .co-buy, .co-sell, [aria-pressed=true], [aria-selected=true]), .co-side",
        )) {
          if (!e.checkVisibility() || !e.innerText.trim()) continue;
          checked += 1;
          const layers: string[] = [];
          for (let n: Element | null = e; n; n = n.parentElement) layers.unshift(getComputedStyle(n).backgroundColor);
          layers.unshift(getComputedStyle(root).getPropertyValue("--bg"));
          const bg = paint(layers);
          const fg = paint([...layers, getComputedStyle(e).color]);
          const c = (Math.max(bg, fg) + 0.05) / (Math.min(bg, fg) + 0.05);
          if (c < 4.5) bad.push(`${theme}: ${e.innerText.trim().slice(0, 20)} ${c.toFixed(1)}`);
        }
      }
      for (const k of ["theme", "tone", "look"])
        if (before[k] === undefined) delete root.dataset[k];
        else root.dataset[k] = before[k];
      return { checked, bad };
    },
    THEMES.map(([t]) => ({ theme: t, tone: isLight(t) ? "light" : "dark", look: HUD_THEMES.includes(t) ? "hud" : "" })),
  );
}
