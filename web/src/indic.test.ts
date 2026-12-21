// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { askIn, guessCommand, parseCommand, sayIn, yesNo } from "./commands";
import { langOfText, toEnglish } from "./indic";

describe("Hindi and Kannada screen commands", () => {
  it("reads Kannada script, with endings and joiners", () => {
    expect(toEnglish("ಬಿಟ್‌ಕಾಯಿನ್ ಹದಿನೈದು ನಿಮಿಷದ ಚಾರ್ಟ್ ತೆರೆ")).toBe("btc 15 minute chart open");
    expect(toEnglish("ಚಿನ್ನದ ಚಾರ್ಟನ್ನು ಫುಲ್ ಸ್ಕ್ರೀನ್ ತೋರಿಸು")).toBe("gold chart full screen show");
    expect(toEnglish("एकदम")).toBe("एकदम"); // एक (one) only as a whole word
    expect(toEnglish("೧೫ ನಿಮಿಷ")).toBe("15 minute");
  });

  it("opens charts and pages said in Kannada", () => {
    expect(parseCommand("ಬಿಟ್‌ಕಾಯಿನ್ ಹದಿನೈದು ನಿಮಿಷದ ಚಾರ್ಟ್ ತೆರೆ")).toMatchObject({ kind: "chart", symbol: "BTCUSD", res: "15m", full: false });
    expect(parseCommand("ಚಿನ್ನದ ಚಾರ್ಟನ್ನು ಫುಲ್ ಸ್ಕ್ರೀನ್ ತೋರಿಸು")).toMatchObject({ kind: "chart", symbol: "XAUTUSD", full: true });
    expect(parseCommand("ಬಿಟ್‌ಕಾಯಿನ್ ಐದು ನಿಮಿಷದ ಚಾರ್ಟ್ ಟ್ರೆಂಡ್‌ಲೈನ್ ಜೊತೆ ತೆರೆಯಿರಿ")).toMatchObject({ res: "5m", overlays: { trend: true } });
    expect(parseCommand("ಚಾರ್ಟ್ ತೆರೆ")).toMatchObject({ kind: "chart", symbol: "BTCUSD" });
    expect(parseCommand("ಚಿನ್ನದ ಚಾರ್ಟ್ ಸ್ಮಾರ್ಟ್ ಮನಿ ತೋರಿಸು")).toMatchObject({ symbol: "XAUTUSD", overlays: { smc: true } });
    expect(parseCommand("गोल्ड चार्ट पर स्मार्ट मनी दिखाओ")).toMatchObject({ symbol: "XAUTUSD", overlays: { smc: true } });
    expect(parseCommand("बिटकॉइन चार्ट पर बड़े ऑर्डर दिखाओ")).toMatchObject({ symbol: "BTCUSD", overlays: { big: true } });
    expect(parseCommand("ಗೋಲ್ಡ್ ಚಾರ್ಟ್ ನಲ್ಲಿ ದೊಡ್ಡ ಆರ್ಡರ್ ತೋರಿಸು")).toMatchObject({ symbol: "XAUTUSD", overlays: { big: true } });
    expect(parseCommand("ಪೊಸಿಷನ್ ಪೇಜ್ ತೆರೆ")).toMatchObject({ kind: "page", path: "/positions" });
    expect(parseCommand("ನ್ಯೂಸ್ ತೋರಿಸು")).toMatchObject({ kind: "page", path: "/news" });
  });

  it("opens charts and pages said in Hindi", () => {
    expect(parseCommand("बिटकॉइन का पंद्रह मिनट का चार्ट खोलो")).toMatchObject({ kind: "chart", symbol: "BTCUSD", res: "15m" });
    expect(parseCommand("गोल्ड का एक घंटे का चार्ट फुल स्क्रीन में दिखाओ")).toMatchObject({ symbol: "XAUTUSD", res: "1h", full: true });
    expect(parseCommand("पोजीशन पेज खोलो")).toMatchObject({ kind: "page", path: "/positions" });
  });

  it("leaves questions to Jarvis", () => {
    expect(parseCommand("ಬಿಟ್‌ಕಾಯಿನ್ ಟ್ರೆಂಡ್ ಏನು")).toBeNull();
    expect(parseCommand("सोने की कीमत क्या है")).toBeNull();
    expect(guessCommand("ಯಾಕೆ ಇವತ್ತು ಟ್ರೇಡ್ ಇಲ್ಲ")).toBeNull();
  });

  it("answers in the owner's language and hears ಹೌದು / ಇಲ್ಲ, हाँ / नहीं", () => {
    const c = parseCommand("ಚಿನ್ನದ ಹದಿನೈದು ನಿಮಿಷದ ಚಾರ್ಟ್ ತೆರೆ")!;
    expect(sayIn(c, "kn-IN")).toBe("ಚಿನ್ನದ 15m ಚಾರ್ಟ್ ತೆರೆಯುತ್ತಿದ್ದೇನೆ");
    expect(sayIn(c, "hi-IN")).toBe("गोल्ड का 15m चार्ट खोल रहा हूँ");
    expect(sayIn(c, "en-IN")).toBe("Opening the gold 15m chart");
    expect(askIn(c, "kn-IN", true)).toContain("ಹೌದು ಅಥವಾ ಇಲ್ಲ");
    expect(yesNo("ಹೌದು")).toBe("yes");
    expect(yesNo("ಇಲ್ಲ")).toBe("no");
    expect(yesNo("हाँ")).toBe("yes");
    expect(yesNo("नहीं")).toBe("no");
  });
});

describe("the answer's language follows the words, not the mic", () => {
  // the same cases as engine/tests/unit/test_indic.py REPLY_CASES
  const cases: [string, string][] = [
    ["what is the btc price", "en"],
    ["BTC 15m chart", "en"],
    ["how is gold doing today?", "en"],
    ["btc price kya hai", "hi"],
    ["sona kaisa hai?", "hi"],
    ["btc bele eshtu", "kn"],
    ["gold bele hege ide", "kn"],
    ["ಬಿಟ್‌ಕಾಯಿನ್ ಬೆಲೆ ಎಷ್ಟು", "kn"],
    ["बिटकॉइन की कीमत", "hi"],
    ["show me the gold chart torisu", "en"],
    ["btc chart torisu", "kn"],
    ["ok", "en"],
    ["", "en"],
  ];
  it.each(cases)("%s -> %s", (text, want) => expect(langOfText(text)).toBe(want));
});
