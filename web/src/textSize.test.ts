// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it } from "vitest";
import { guessCommand, parseCommand, runCommand, sayIn } from "./commands";
import { TEXT_KEY, TEXT_SIZES, setTextSize, stepTextSize, textScale } from "./textSize";

beforeEach(() => setTextSize(1));
const by = (t: string) => {
  const c = parseCommand(t);
  return c?.kind === "text" ? c.by : null;
};

describe("text size", () => {
  it("sets the factor on the page, keeps it, and stops at the ends", () => {
    setTextSize(1.3);
    expect(document.documentElement.style.getPropertyValue("--fs")).toBe("1.3");
    expect(localStorage.getItem(TEXT_KEY)).toBe("1.3");
    for (let i = 0; i < 9; i++) stepTextSize(1);
    expect(textScale()).toBe(TEXT_SIZES[TEXT_SIZES.length - 1]![0]);
    for (let i = 0; i < 9; i++) stepTextSize(-1);
    expect(textScale()).toBe(1);
  });
  it("follows a change made in another tab, and ignores a value it does not know", () => {
    localStorage.setItem(TEXT_KEY, "1.15");
    window.dispatchEvent(new StorageEvent("storage", { key: TEXT_KEY }));
    expect(textScale()).toBe(1.15);
    localStorage.setItem(TEXT_KEY, "40");
    window.dispatchEvent(new StorageEvent("storage", { key: TEXT_KEY }));
    expect(textScale()).toBe(1);
  });
  it("every font size in the style sheets grows with it", () => {
    for (const f of ["src/styles.css", "src/looks.css"])
      expect(readFileSync(f, "utf8").match(/font-size:\s*[\d.]+px|font:[^;{]*?(?<![(\d.])[\d.]+px/g) ?? []).toEqual([]);
  });
});

describe("text size by Jarvis", () => {
  it("reads bigger, smaller and normal, in three languages", () => {
    for (const t of ["bigger text", "increase the font size", "make the text bigger", "can you make the letters larger", "अक्षर बड़ा करो", "ಅಕ್ಷರ ದೊಡ್ಡದಾಗಿ ಮಾಡು"])
      expect(by(t), t).toBe(1);
    for (const t of ["smaller text", "reduce the font size", "अक्षर छोटा करो", "ಅಕ್ಷರ ಚಿಕ್ಕದಾಗಿ ಮಾಡು"]) expect(by(t), t).toBe(-1);
    for (const t of ["normal text", "reset the font size"]) expect(by(t), t).toBe(0);
  });
  it("leaves questions and trading talk alone", () => {
    for (const t of ["why is the text so small", "is gold going up", "bigger wins please", "big orders on btc"]) expect(by(t), t).toBe(null);
    expect(guessCommand("why is the text so small")).toBe(null);
  });
  it("does it and says so", () => {
    const c = parseCommand("bigger text")!;
    runCommand(c, { speakIt: false, lang: "en-IN" });
    expect(textScale()).toBe(1.15);
    expect(sayIn(c, "hi-IN")).toContain("बड़े");
  });
});
