import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { type BrowserContext, chromium, expect, type Page, type Request, test as base } from "@playwright/test";

export { expect };
export const URL = "http://localhost:4173/snapdoku/";

export const EASY = "530070000600195000098000060800060003400803001700020006060000280000419005000080079";
export const EASY_ANSWER =
  "534678912672195348198342567859761423426853791713924856961537284287419635345286179";
/** The puzzle in the example, from `snapdoku generate --seed 8`, and its answer. */
export const EXAMPLE = "000010048000670000091500200000000000307000000800000092000900006040820003160300084";
export const EXAMPLE_ANSWER =
  "573219648284673159691584237429168375357492861816735492738941526945826713162357984";

/** One browser profile for each worker, so that Pyodide is only downloaded once in each. */
export const test = base.extend<{ page: Page }, { profile: BrowserContext }>({
  profile: [
    async ({}, use) => {
      const folder = mkdtempSync(join(tmpdir(), "snapdoku-"));
      const context = await chromium.launchPersistentContext(folder, {
        viewport: { width: 1280, height: 800 },
      });
      await use(context);
      await context.close();
      rmSync(folder, { recursive: true, force: true, maxRetries: 5 });
    },
    { scope: "worker" },
  ],
  page: async ({ profile }, use, testInfo) => {
    const page = await profile.newPage();
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    const log: string[] = [];
    page.on("console", (message) => log.push(`${message.type()}: ${message.text()}`));
    page.on("requestfailed", (request) => log.push(`${request.url()}: ${request.failure()?.errorText}`));
    await page.goto(URL);
    await use(page);
    if (testInfo.status !== testInfo.expectedStatus) console.log(log.join("\n"));
    await page.close();
    expect(errors).toEqual([]);
  },
});

export const cell = (page: Page, name: string) => {
  const [, row, column] = /^R(\d)C(\d)$/.exec(name)!;
  return page.getByRole("gridcell").nth((Number(row) - 1) * 9 + Number(column) - 1);
};

/** The 81 digits on show, read from the page the way a screen reader would get them. */
export const board = (page: Page) =>
  page
    .getByRole("gridcell")
    .evaluateAll((cells) =>
      cells
        .map((cell) => /(?:clue|answer) (\d)/.exec(cell.getAttribute("aria-label")!)?.[1] ?? "0")
        .join(""),
    );

export const kinds = (page: Page, kind: "clue" | "answer") =>
  page
    .getByRole("gridcell")
    .evaluateAll(
      (cells, kind) => cells.filter((c) => c.getAttribute("aria-label")!.includes(kind)).length,
      kind,
    );

export async function type(page: Page, line: string) {
  await cell(page, "R1C1").click();
  await page.keyboard.type(line);
}

export async function pasteText(page: Page, line: string) {
  await page.getByRole("button", { name: "Paste text" }).click();
  await page.getByLabel("Puzzle text").fill(line);
  await page.getByRole("button", { name: "Use this puzzle" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
}

/**
 * Lose the next request of one kind, so that it goes on until it is stopped. Or have the worker
 * break down when it gets the request.
 */
export const interrupt = (page: Page, name: string, how: "lose" | "break" = "lose") =>
  page.evaluate(
    ([name, how]) => {
      const send = Worker.prototype.postMessage;
      Worker.prototype.postMessage = function (message: { name?: string }, options?: object) {
        if (message.name !== name) return send.call(this, message, options);
        Worker.prototype.postMessage = send;
        if (how === "break") this.dispatchEvent(new ErrorEvent("error", { message: "Broken by a test" }));
      };
    },
    [name, how] as const,
  );

/**
 * Keep the example from downloading until the function given back is called. That one returns once
 * the page has had time to deal with the download, or with its failure.
 */
export async function holdExample(page: Page, how: "continue" | "abort" = "continue") {
  const address = "**/example.png";
  let letGo!: () => void;
  const held = new Promise<void>((resolve) => (letGo = resolve));
  await page.route(address, async (route) => {
    await held;
    await route[how]();
  });
  return async () => {
    const isExample = (request: Request) => request.url().endsWith("/example.png");
    const ended =
      how === "continue"
        ? page.waitForEvent("requestfinished", isExample)
        : page.waitForEvent("requestfailed", isExample);
    letGo();
    await ended;
    // Do the same work as the page. It started first, so it is done by the time that this is.
    await page.evaluate(async () => {
      const response = await fetch("example.png").catch(() => null);
      if (response) await createImageBitmap(await response.blob());
      await new Promise((resolve) => setTimeout(resolve));
    });
    await page.unroute(address);
  };
}

/** The same for opening a file with this name, once it has been added. */
export async function holdFile(page: Page, name: string) {
  await page.evaluate((name) => {
    const open = window.createImageBitmap as (source: ImageBitmapSource) => Promise<ImageBitmap>;
    let letGo!: () => void;
    const held = new Promise<void>((resolve) => (letGo = resolve));
    const opened: Promise<ImageBitmap>[] = [];
    window.createImageBitmap = (source: ImageBitmapSource) => {
      if (!(source instanceof File) || source.name !== name) return open(source);
      const late = held.then(() => open(source));
      opened.push(late);
      return late;
    };
    const release = async () => {
      letGo();
      await Promise.allSettled(opened);
      await new Promise((resolve) => setTimeout(resolve)); // let the page deal with it
    };
    Object.assign(window, { release });
  }, name);
  return () => page.evaluate(() => (window as unknown as { release(): Promise<void> }).release());
}

export const press = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true }).click();
export const messages = (page: Page) => page.getByRole("region", { name: "Messages" });
export const choose = (page: Page, path: string) =>
  page.locator("#file").setInputFiles(path.includes("/") ? path : `tests/pictures/${path}`);
