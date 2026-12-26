import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { cell, choose, EASY, expect, messages, pasteText, press, test, URL } from "./page";

async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => `${id}: ${nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
}

for (const colorScheme of ["light", "dark"] as const) {
  test(`has no accessibility faults that axe can find, in ${colorScheme} mode`, async ({ page }) => {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await expectAccessible(page);
    await choose(page, "misprint.png");
    await expect(messages(page)).toContainText("Solved, after a correction");
    await expectAccessible(page);
    await press(page, "Show steps");
    await page.getByRole("button", { name: /narrows/ }).first().click();
    await expectAccessible(page);
  });
}

test("fits a 360 px phone, and works by touch", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  expect(await overflow()).toBeLessThanOrEqual(0);
  await cell(page, "R5C5").click();
  await page.getByRole("group", { name: "Digit pad" }).getByRole("button", { name: "7" }).click();
  await expect(cell(page, "R5C5")).toHaveAccessibleName("R5C5, clue 7");
  for (const button of await page.locator(".pad button").all()) {
    const box = (await button.boundingBox())!;
    expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
  }

  await choose(page, "hopeless.png");
  await expect(messages(page)).toContainText("some digits look wrong");
  expect(await overflow()).toBeLessThanOrEqual(0);
  // The explanation belongs on the screen with the board.
  await expect(messages(page).getByRole("heading")).toBeInViewport();
  await expect(cell(page, "R1C1")).toBeInViewport();

  await press(page, "Try an example");
  await expect(messages(page)).toContainText("Read and solved");
  await press(page, "Hint");
  await expect(messages(page)).toContainText("R1C4 must be 2");
  await expect(cell(page, "R1C4")).toBeInViewport({ ratio: 1 });
  await expect(messages(page).getByRole("button", { name: "Write in the 2" })).toBeInViewport({ ratio: 1 });
});

test("reads results out, and moves nothing when motion is off", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await pasteText(page, EASY);
  await press(page, "Solve");
  await expect(page.getByRole("status")).toContainText("Solved in");
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});

test("says so when Python cannot be downloaded, and recovers", async ({ browser }) => {
  const page = await browser.newPage();
  await page.route("https://cdn.jsdelivr.net/**", (route) => route.abort());
  await page.goto(URL);
  await expect(messages(page)).toContainText("The solver could not be downloaded");
  await cell(page, "R1C1").click();
  await page.keyboard.type("5"); // the grid still works
  await expect(cell(page, "R1C1")).toHaveAccessibleName("R1C1, clue 5");
  await page.unroute("https://cdn.jsdelivr.net/**");
  await press(page, "Solve");
  await press(page, "Try again");
  await expect(messages(page)).toContainText("More than one answer fits");
  await page.close();
});

test("says so when the picture reader cannot be downloaded, and recovers", async ({ browser }) => {
  const page = await browser.newPage();
  await page.route("**/opencv_python*", (route) => route.abort());
  await page.goto(URL);
  await expect(page.locator("html")).toHaveAttribute("data-engine", "ready");
  let tries = 0;
  page.on("request", (request) => (tries += Number(request.url().includes("opencv_python"))));
  await press(page, "Try an example");
  await expect(messages(page)).toContainText("could not be downloaded");
  expect(tries).toBe(3); // it does not give up at once
  await page.unroute("**/opencv_python*");
  await press(page, "Try again");
  await expect(messages(page)).toContainText("Read and solved");
  await page.close();
});
