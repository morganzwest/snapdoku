// Draws the example and the pictures that the tests use, so that all of them are our own work.
// The puzzle comes from `snapdoku generate --seed 8`. Run with `node scripts/make-pictures.mjs`.
import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const web = dirname(dirname(fileURLToPath(import.meta.url)));
const PUZZLE = "000010048000670000091500200000000000307000000800000092000900006040820003160300084";

const font = readFileSync(
  join(web, "node_modules/@fontsource-variable/libre-franklin/files/libre-franklin-latin-wght-normal.woff2"),
).toString("base64");

const css = `
  @font-face { font-family: F; src: url(data:font/woff2;base64,${font}); font-weight: 100 900 }
  * { box-sizing: border-box } body { margin: 0; font-family: F; background: #fff; color: #222b3a }
  .grid { display: grid; grid-template: repeat(9, 1fr) / repeat(9, 1fr); width: 366px; height: 366px;
    border: 2px solid #222b3a; background: #fff }
  .grid div { display: grid; place-items: center; font-size: 25px; font-weight: 500;
    border: solid #b9c1cf; border-width: 0 1px 1px 0 }
  .grid div:nth-child(9n) { border-right: 0 } .grid div:nth-child(n + 73) { border-bottom: 0 }
  .grid div:nth-child(9n + 3), .grid div:nth-child(9n + 6) { border-right: 2px solid #222b3a }
  .grid div:nth-child(n + 19):nth-child(-n + 27), .grid div:nth-child(n + 46):nth-child(-n + 54) {
    border-bottom: 2px solid #222b3a }
  .phone { width: 390px; height: 700px; padding: 14px 12px; background: #f2f4f8 }
  .bar, .facts, .keys { display: flex; justify-content: space-between; align-items: center }
  .bar { font-weight: 600; font-size: 14px } h1 { font-size: 26px; margin: 26px 0 14px }
  .facts { color: #5b6678; font-size: 14px; margin-bottom: 10px }
  .keys { margin-top: 28px; font-size: 30px; font-weight: 500; color: #3056c9; padding: 0 10px }
  .tools { display: flex; gap: 10px; margin-top: 30px }
  .tools span { flex: 1; text-align: center; padding: 14px 0; border-radius: 12px; background: #fff;
    font-weight: 600; font-size: 14px }`;

const grid = (line, edit = {}) =>
  `<div class="grid">${[...line].map((digit, cell) => `<div>${edit[cell] ?? (digit === "0" ? "" : digit)}</div>`).join("")}</div>`;
const swap = (line, cell, digit) => line.slice(0, cell) + digit + line.slice(cell + 1);

// A 3 with a mark across its open side, which reads as an 8, though not for sure.
const BLOT = `<span style="grid-area: 1/1">3</span><span style="grid-area: 1/1; width: 3px; height: 9px;
  translate: -3.5px 3px; background: #222b3a; border-radius: 2px"></span>`;

const screenshot = `<div class="phone">
  <div class="bar"><span>9:41</span><span>100%</span></div><h1>Daily puzzle</h1>
  <div class="facts"><span>Medium</span><span>Mistakes 0 of 3</span><span>00:07</span></div>
  ${grid(PUZZLE)}
  <div class="keys">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map((digit) => `<span>${digit}</span>`).join("")}</div>
  <div class="tools"><span>Undo</span><span>Erase</span><span>Notes</span></div></div>`;

const pictures = {
  "public/example.png": screenshot,
  // There is another 8 in the row, so the solver can tell that it is not one.
  "tests/pictures/blot.png": grid(PUZZLE, { 71: BLOT }),
  // The same 3 clearly printed as an 8. The mistake is in the puzzle, not in the reading.
  "tests/pictures/misprint.png": grid(swap(PUZZLE, 71, "8")),
  // A 3 or an 8? Part of it is missing, so it cannot be read for sure.
  "tests/pictures/smudge.png": grid(PUZZLE, {
    71: `<span style="grid-area: 1/1">8</span><span style="grid-area: 1/1; place-self: start; width: 22%;
      height: 23%; translate: 90.9% 167.4%; background: #fff"></span>`,
  }),
  // The mark again, and three digits swapped for others, so there is no telling what was meant.
  "tests/pictures/hopeless.png": grid(swap(swap(swap(PUZZLE, 7, "1"), 20, "7"), 80, "6"), { 71: BLOT }),
  // Three clues left out. Every digit is right, but there are several answers.
  "tests/pictures/several.png": grid(swap(swap(swap(PUZZLE, 4, "0"), 60, "0"), 80, "0")),
  "tests/pictures/no-grid.png": `<div style="padding: 40px; font-size: 20px; width: 600px">
    <h1>Shopping</h1><p>Flour, 2 lemons, 500 g of butter, 6 eggs</p></div>`,
};

mkdirSync(join(web, "tests/pictures"), { recursive: true });
const browser = await chromium.launch();
await Promise.all(
  Object.entries(pictures).map(async ([file, html]) => {
    const page = await browser.newPage({ deviceScaleFactor: 2 });
    await page.setContent(`<style>${css}</style><div id="all" style="width: max-content; padding: ${file.includes("example") ? 0 : 16}px">${html}</div>`);
    await page.evaluate(() => document.fonts.ready);
    await page.locator("#all").screenshot({ path: join(web, file) });
  }),
);
await browser.close();
