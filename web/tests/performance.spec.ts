import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { cell, choose, EASY, expect, messages, pasteText, press, test } from "./page";

const HARDEST = "800000000003600000070090200050007000000045700000100030001000068008500010090000400";

const panel = (page: Page) => page.getByRole("region", { name: "Performance" });
const figure = (page: Page, name: string) =>
  panel(page).locator("dl > div", { has: page.getByText(name, { exact: true }) }).locator("dd");

async function solve(page: Page, line: string) {
  await pasteText(page, line);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
}

test("keeps the performance hidden until asked, and hides it for the next solve", async ({ page }) => {
  await solve(page, EASY);
  const toggle = messages(page).getByRole("button", { name: /performance/ });
  await expect(toggle).toHaveText("Show performance");
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(panel(page)).toBeHidden();

  await toggle.click();
  await expect(toggle).toHaveText("Hide performance");
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(panel(page)).toContainText("in all");
  await expect(panel(page)).toBeInViewport();
  await expect(page.getByRole("status")).toContainText(/Performance\. .+ in all\./);
  await toggle.click();
  await expect(panel(page)).toBeHidden();

  await toggle.click();
  await expect(panel(page)).toContainText("in all");
  await panel(page).getByRole("button", { name: "Close" }).click();
  await expect(panel(page)).toBeHidden();
  await expect(toggle).toBeFocused();

  await toggle.click();
  await press(page, "Solve");
  await expect(toggle).toHaveText("Show performance");
  await expect(panel(page)).toBeHidden();
});

test("counts what the solver did on a very hard puzzle", async ({ page }) => {
  await solve(page, HARDEST);
  await press(page, "Show performance");
  await expect(panel(page)).toContainText("in all");
  // These are the same on every machine. Together the first two are the 265 in the benchmarks.
  await expect(figure(page, "Steps to find the answer")).toHaveText("141");
  await expect(figure(page, "More steps to prove it")).toHaveText("124");
  await expect(figure(page, "This puzzle")).toHaveText("265");
  await expect(figure(page, "Built to be very hard")).toHaveText("265");
  await expect(figure(page, "Squares filled before guessing")).toHaveText("0 of 60");
  await expect(figure(page, "Guesses")).toHaveText("172");
  await expect(figure(page, "Guesses undone")).toHaveText("162");
  await expect(figure(page, "Digits written, with undone ones")).toHaveText("1,577");
  await expect(figure(page, "Timed over")).toHaveText(/^\d+ solves$/);
  await expect(figure(page, "Fastest")).toHaveText(/ m?s$/);
  await expect(panel(page)).toContainText("it takes trial and error from the start");
  await expect(panel(page)).not.toContainText("Reading the picture");

  await panel(page).getByRole("img", { name: /From 21 squares filled to 81/ }).hover();
  await expect(panel(page)).toContainText(/Move [\d,]+: \d+ filled/);
});

test("times each part of reading a picture, until the clues are changed", async ({ page }) => {
  await choose(page, "blot.png");
  await expect(messages(page)).toContainText("Solved, after a correction");
  await press(page, "Show performance");
  await expect(figure(page, "Finding the grid")).toHaveText(/ m?s$/);
  await expect(figure(page, "Reading the digits")).toHaveText(/ m?s$/);
  await expect(figure(page, "Finding the misread")).toHaveText(/ m?s$/);
  await expect(figure(page, "Digits read")).toHaveText("25");
  await expect(figure(page, "Least sure digit")).toHaveText(/^R8C9, \d+%$/);
  await expect(figure(page, "Corrected")).toHaveText("1");
  await expect(figure(page, "Naked single")).toHaveText("49");

  await cell(page, "R1C1").click();
  await page.keyboard.type("5"); // right, but not in the picture
  await expect(panel(page)).toBeHidden();
  await press(page, "Solve");
  await press(page, "Show performance");
  await expect(panel(page)).toContainText("in all");
  await expect(panel(page)).not.toContainText("Finding the grid");
});

test("goes away when the page moves on to something else", async ({ page }) => {
  await solve(page, EASY);
  await press(page, "Show performance");
  await press(page, "Show steps"); // while it is still measuring
  await expect(page.getByRole("region", { name: "Steps" })).toContainText("Step 1 of");
  await expect(panel(page)).toBeHidden();
});

test("offers no performance for a puzzle with several answers", async ({ page }) => {
  await pasteText(page, `${EASY.slice(0, 60)}${"0".repeat(21)}`);
  await press(page, "Solve");
  await press(page, "Fill in one of them");
  await expect(messages(page)).toContainText("One of several answers");
  await expect(messages(page).getByRole("button", { name: "Show performance" })).toHaveCount(0);
});

for (const [colorScheme, width] of [["light", 1280], ["dark", 360]] as const) {
  test(`shows performance accessibly, in ${colorScheme} mode at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await press(page, "Try an example");
    await expect(messages(page)).toContainText("Read and solved");
    await press(page, "Show performance");
    await expect(panel(page)).toContainText("in all");
    await expect(figure(page, "Guesses")).toBeVisible();
    const speed = figure(page, "Typical time");
    if (width === 360) {
      await expect(speed).toBeHidden();
      await panel(page).getByText("More detail").click();
    }
    await expect(speed).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations.map(({ id, nodes }) => `${id}: ${nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
  });
}
