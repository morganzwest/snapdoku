// Measures download sizes and times in Chromium, with a new profile and an empty cache.
// Build first, then run `npm run measure`. It uses the network, so times vary with the connection.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { cpus, platform, release, tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "@playwright/test";
import { preview } from "vite";

const PUZZLE = "530070000600195000098000060800060003400803001700020006060000280000419005000080079";
const RUNS = 7;

const server = await preview({ preview: { port: 4175, strictPort: true } });
const url = "http://localhost:4175/Sudoku-Solver/";
const profile = mkdtempSync(join(tmpdir(), "snapdoku-measure-"));
const context = await chromium.launchPersistentContext(profile, { viewport: { width: 1280, height: 800 } });

const pending = [];
let bytes = { page: 0, cdn: 0 };
context.on("requestfinished", (request) => {
  pending.push(
    request.sizes().then(({ responseBodySize, responseHeadersSize }) => {
      const where = request.url().startsWith(url) ? "page" : request.url().startsWith("http") ? "cdn" : null;
      if (where) bytes[where] += responseBodySize + responseHeadersSize;
    }),
  );
});
const takeBytes = async () => {
  await Promise.all(pending.splice(0));
  const taken = { page_kB: Math.round(bytes.page / 1e3), cdn_kB: Math.round(bytes.cdn / 1e3) };
  bytes = { page: 0, cdn: 0 };
  return taken;
};

/** Time from adding a picture until its answer is on the grid, measured inside the page. */
const readPicture = (page, picture, width, height) =>
  page.evaluate(
    async ([picture, width, height]) => {
      const example = await createImageBitmap(await (await fetch(picture)).blob());
      const canvas = new OffscreenCanvas(width, height);
      const pen = canvas.getContext("2d");
      const scale = Math.min(width / example.width, height / example.height);
      pen.fillStyle = "#6b5a48";
      pen.fillRect(0, 0, width, height);
      pen.drawImage(example, 0, 0, example.width * scale, example.height * scale);
      const blob = await canvas.convertToBlob({ type: "image/jpeg", quality: 0.9 });
      const data = new DataTransfer();
      data.items.add(new File([blob], "picture.jpg", { type: "image/jpeg" }));
      const start = performance.now();
      document.body.dispatchEvent(new DragEvent("drop", { bubbles: true, dataTransfer: data }));
      return new Promise((resolve) => {
        const timer = setInterval(() => {
          const heading = document.querySelector("#print h2").textContent;
          if (heading !== "Read and solved") return;
          clearInterval(timer);
          resolve(performance.now() - start);
        }, 4);
      });
    },
    [picture, width, height],
  );

const solveTyped = async (page) => {
  const start = Date.now();
  await page.goto(url);
  await page.getByRole("gridcell").first().click();
  await page.keyboard.type(PUZZLE);
  const typed = Date.now() - start;
  await page.keyboard.press("Enter");
  await page.locator("#print h2", { hasText: "Solved in" }).waitFor({ timeout: 60_000 });
  return { typed_ms: typed, solved_ms: Date.now() - start };
};

const page = await context.newPage();
const first = await solveTyped(page);
const solverSize = await takeBytes();
const picture = `data:image/png;base64,${readFileSync("public/example.png").toString("base64")}`;
const firstPicture = Math.round(await readPicture(page, picture, 780, 1400));
const readerSize = await takeBytes();

const repeat = async (width, height) => {
  const times = [];
  for (let run = 0; run < RUNS; run++) {
    await page.getByRole("button", { name: "Clear all" }).click();
    times.push(await readPicture(page, picture, width, height));
  }
  times.sort((a, b) => a - b);
  return { median_ms: Math.round(times[RUNS >> 1]), slowest_ms: Math.round(times.at(-1)), runs: RUNS };
};
const screenshot = await repeat(780, 1400);
const large = await repeat(4000, 3000);
const second = await context.newPage();
const cached = await solveTyped(second);

const results = {
  date: new Date().toISOString().slice(0, 10),
  machine: `${cpus()[0].model.trim()}, ${platform()} ${release()}`,
  browser: `Chromium ${context.browser()?.version() ?? (await second.evaluate(() => navigator.userAgent.match(/Chrome\/([\d.]+)/)[1]))}`,
  download_for_typing: solverSize,
  download_for_pictures: readerSize,
  first_visit: { ...first, first_picture_including_download_ms: firstPicture },
  later_visit: cached,
  picture_to_answer_once_loaded: { "780x1400": screenshot, "4000x3000": large },
};
writeFileSync("measurements.json", `${JSON.stringify(results, null, 2)}\n`);
console.log(JSON.stringify(results, null, 2));

await context.close();
await server.close();
rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
