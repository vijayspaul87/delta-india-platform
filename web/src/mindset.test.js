import { describe, expect, it } from "vitest";
import { nudges, overallMood } from "./mindset";
const base = { dayChange: null, dayStart: null, recent: [], openUpnl: null };
describe("mindset nudges", () => {
    it("calls for a break after a losing streak or a bad day", () => {
        const n = nudges({ ...base, recent: [-5, -3, -2, 4] });
        expect(n[0].text).toContain("3 losses in a row");
        expect(overallMood(n)).toBe("stop");
        const day = nudges({ ...base, dayChange: -40, dayStart: 1000 });
        expect(day[0].text).toContain("Down 4.0% today");
    });
    it("reduces size after two losses, warns about size creep after wins", () => {
        expect(nudges({ ...base, recent: [-1, -1, 3] })[0].text).toContain("half size");
        const w = nudges({ ...base, recent: [2, 1, 3, -1] });
        expect(w[0].text).toContain("3 wins in a row");
        expect(overallMood(w)).toBe("careful");
    });
    it("protects a green day and open profits; holds the stop when against you", () => {
        const g = nudges({ ...base, dayChange: 50, dayStart: 1000, openUpnl: 5 });
        expect(g.map((x) => x.text).join(" ")).toContain("Up 5.0% today");
        expect(g.map((x) => x.text).join(" ")).toContain("let the stop and target do the work");
        expect(nudges({ ...base, openUpnl: -3 })[0].text).toContain("Never move it further away");
        expect(nudges(base)).toEqual([]);
    });
});
