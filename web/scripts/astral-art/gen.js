// Draws the Astral space backdrops (web/src/assets/astral-*.webp) in headless Chromium.
// Run from web/: node scripts/astral-art/gen.js src/assets
const { chromium } = require("playwright");
const fs = require("fs");
const T = {
  nebula: { seed: 7, cx: 0.5, cy: 0.48, cols: [[10,5,20],[96,60,190],[200,70,190],[225,210,255]], tint: [255,150,240] },
  solar: { seed: 21, cx: 0.55, cy: 0.5, cols: [[13,7,4],[170,50,20],[240,150,30],[255,232,190]], tint: [255,190,90], gain: 0.62 },
  pulsar: { seed: 33, cx: 0.45, cy: 0.52, cols: [[3,11,8],[0,120,110],[100,220,70],[215,255,225]], tint: [160,255,140], gain: 0.55 },
};
(async () => {
  const b = await chromium.launch(); const p = await b.newPage();
  await p.goto("file://" + __dirname + "/gen.html");
  for (const [k, o] of Object.entries(T)) {
    const url = await p.evaluate((o) => window.make(o), o);
    fs.writeFileSync(`${process.argv[2]}/astral-${k}.webp`, Buffer.from(url.split(",")[1], "base64"));
  }
  await b.close();
})();
