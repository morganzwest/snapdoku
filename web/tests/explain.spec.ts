import { board, cell, EASY, EASY_ANSWER, EXAMPLE, EXAMPLE_ANSWER, expect, messages, pasteText, press, test } from "./page";

test("gives a hint, highlights it and writes it in", async ({ page }) => {
  await pasteText(page, EASY);
  await press(page, "Hint");
  await expect(messages(page)).toContainText("R5C5 must be 5");
  await expect(cell(page, "R5C5")).toHaveAccessibleName("R5C5, blank, this step");
  await expect(cell(page, "R5C5")).toHaveClass(/lit-target/);
  await press(page, "Write in the 5");
  await expect(cell(page, "R5C5")).toHaveAccessibleName("R5C5, answer 5");
  await press(page, "Hint");
  await expect(messages(page)).not.toContainText("R5C5 must be 5");
  await expect(messages(page)).toContainText(/must be \d/);
});

test("names a wrong answer instead of giving a hint that relies on it", async ({ page }) => {
  await pasteText(page, EASY);
  await page.getByRole("radio", { name: "My answers" }).check();
  await cell(page, "R1C3").click();
  await page.keyboard.type("1");
  await press(page, "Hint");
  await expect(messages(page)).toContainText("Clear R1C3 first");
  await cell(page, "R1C1").click();
  await page.keyboard.type("4");
  await expect(messages(page)).toContainText("R1C1 is a clue");
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Your answer in R1C3 was not right");
  expect(await board(page)).toBe(EASY_ANSWER);
});

test("walks through every step to the answer", async ({ page }) => {
  await pasteText(page, EXAMPLE);
  await press(page, "Show steps");
  const steps = page.getByRole("region", { name: "Steps" });
  const heading = steps.getByRole("heading", { level: 2 });
  await expect(heading).toHaveText("Step 1 of 63");
  expect((await board(page)).replaceAll("0", "").length).toBe(26);

  // A step that only rules digits out has to show which.
  await steps.getByRole("button", { name: /narrows/ }).first().click();
  await expect(steps).toContainText("medium");
  await expect(page.getByRole("gridcell", { name: /, not \d/ }).first()).toBeVisible();

  await steps.getByRole("listitem").last().getByRole("button").click();
  await expect(heading).toHaveText("Step 63 of 63");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
  await press(page, "Next step");
  await expect(steps).toContainText("Rated medium");
  await press(page, "Back");
  await press(page, "Close");
  expect(await board(page)).toBe(EXAMPLE);
  await expect(page.getByRole("button", { name: "Show steps" })).toBeFocused();
});

test("makes a puzzle to play, and can be stopped while it looks", async ({ page }) => {
  await press(page, "New puzzle");
  await press(page, "Easy");
  await expect(messages(page)).toContainText(/An easy puzzle with \d\d clues/);
  const puzzle = await board(page);
  expect(puzzle).toContain("0");
  await expect(page.getByRole("radio", { name: "My answers" })).toBeChecked();

  // A hard puzzle can turn up at once, so look for a kind that never does.
  await page.evaluate(() => {
    const send = Worker.prototype.postMessage;
    Worker.prototype.postMessage = function (message: { name?: string; args?: unknown[] }) {
      send.call(this, message.name === "generate" ? { ...message, args: ["never"] } : message);
    };
  });
  await press(page, "Hard");
  await expect(messages(page)).toContainText("Making a hard puzzle");
  await press(page, "Stop");
  await expect(messages(page)).toContainText("Stopped");
  expect(await board(page)).toBe(puzzle);
  await press(page, "Solve"); // still works straight away
  await expect(messages(page)).toContainText("Solved in");
});
