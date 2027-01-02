import {
  board,
  cell,
  EASY,
  EASY_ANSWER,
  expect,
  interrupt,
  kinds,
  messages,
  pasteText,
  press,
  test,
  type,
} from "./page";

const HARDEST = "800000000003600000070090200050007000000045700000100030001000068008500010090000400";

test("types a puzzle and solves it, keeping clues and answers apart", async ({ page }) => {
  await type(page, EASY);
  await expect.poll(() => board(page)).toBe(EASY);
  await page.keyboard.press("Enter");
  await expect(messages(page)).toContainText("Solved in");
  await expect(messages(page)).toContainText("Easy.");
  expect(await board(page)).toBe(EASY_ANSWER);
  expect(await kinds(page, "clue")).toBe(30);
  expect(await kinds(page, "answer")).toBe(51);
});

test("takes digits before Python has loaded, and solves once it has", async ({ page }) => {
  await expect(page.locator("html")).toHaveAttribute("data-engine", "loading");
  await type(page, EASY);
  expect(await board(page)).toBe(EASY);
  await press(page, "Solve");
  await expect(page.locator("html")).toHaveAttribute("data-engine", "loading");
  await expect(messages(page)).toContainText("still loading");
  await expect(messages(page)).toContainText("Solved in");
  expect(await board(page)).toBe(EASY_ANSWER);
});

test("moves and edits with the keyboard, and undoes", async ({ page }) => {
  await cell(page, "R5C5").click();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowLeft");
  await expect(cell(page, "R4C4")).toBeFocused();
  await page.keyboard.press("Home");
  await expect(cell(page, "R4C1")).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(cell(page, "R4C9")).toBeFocused();
  await page.keyboard.press("Control+Home");
  await page.keyboard.type("12");
  await expect(cell(page, "R1C3")).toBeFocused();
  await page.keyboard.press("Backspace");
  await expect(cell(page, "R1C2")).toHaveAccessibleName("R1C2, blank");
  await page.keyboard.press("Control+z");
  await expect(cell(page, "R1C2")).toHaveAccessibleName("R1C2, clue 2");
  await expect(page.locator('[role="gridcell"][tabindex="0"]')).toHaveCount(1);
});

test("points out clashes while typing, and explains an invalid puzzle", async ({ page }) => {
  await cell(page, "R9C8").click();
  await page.keyboard.type("55");
  await expect(messages(page)).toContainText("5 appears twice in row 9 and box 9: R9C8 and R9C9.");
  await expect(cell(page, "R9C8")).toHaveAccessibleName(/clashes/);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Some clues clash");
  await cell(page, "R9C9").click();
  await page.keyboard.press("Delete");
  await expect(cell(page, "R9C8")).toHaveAccessibleName("R9C8, clue 5");
});

test("explains puzzles with no answer", async ({ page }) => {
  // R1C9 sees all nine digits.
  await pasteText(page, `12345678${"0".repeat(9)}9${"0".repeat(63)}`.padStart(81, "0").slice(0, 81));
  await press(page, "Solve");
  await expect(messages(page)).toContainText("No answer fits these clues");
  await expect(messages(page)).toContainText("Nothing fits in R1C9");
  await expect(cell(page, "R1C9")).toHaveAccessibleName(/no digit fits/);

  // The 5 in R1C1 has become a 2. It clashes with nothing, but it leaves no answer.
  await pasteText(page, EASY.replace(/^5/, "2"));
  await press(page, "Solve");
  await expect(messages(page)).toContainText("It can be solved without the 2 at R1C1");
  await expect(cell(page, "R1C1")).toHaveAccessibleName(/may be the wrong clue/);
});

test("explains a puzzle with several answers", async ({ page }) => {
  await pasteText(page, `${EASY.slice(0, 60)}${"0".repeat(21)}`);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("More than one answer fits");
  await expect(messages(page)).toContainText(/R\dC\d could be \d or \d/);
  await expect(page.getByRole("gridcell", { name: /could be/ }).first()).toBeVisible();
  await press(page, "Fill in one of them");
  expect(await board(page)).not.toContain("0");
});

test("reads pasted text, and says what is wrong with it", async ({ page }) => {
  await press(page, "Paste text");
  await page.getByLabel("Puzzle text").fill("hello");
  await press(page, "Use this puzzle");
  await expect(page.getByRole("alert")).toContainText("Unexpected 'h' at line 1, column 1.");
  await page.getByLabel("Puzzle text").fill(EASY.match(/.{9}/g)!.join("\n"));
  await press(page, "Use this puzzle");
  await expect.poll(() => board(page)).toBe(EASY);

  // As copied from a spreadsheet, and then as left by an editor that strips the ends of lines.
  const rows = EASY.match(/.{9}/g)!.map((row) => [...row].join("\t").replaceAll("0", ""));
  await press(page, "Clear all");
  await pasteText(page, rows.join("\n"));
  await expect.poll(() => board(page)).toBe(EASY);
  await press(page, "Paste text");
  await page.getByLabel("Puzzle text").fill(rows.map((row) => row.trimEnd()).join("\n"));
  await press(page, "Use this puzzle");
  await expect(page.getByRole("alert")).toContainText("Expected 9 cells at line 1, not 5.");
  await press(page, "Cancel");

  await press(page, "Clear all");
  await page.evaluate((text) => {
    const clipboardData = new DataTransfer();
    clipboardData.setData("text/plain", text);
    document.body.dispatchEvent(new ClipboardEvent("paste", { clipboardData, bubbles: true }));
  }, EASY);
  await expect.poll(() => board(page)).toBe(EASY);
});

test("replays the search and ends on the answer", async ({ page }) => {
  await pasteText(page, HARDEST);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Expert.");
  const answer = await board(page);
  await press(page, "Watch it solve");
  await expect(messages(page)).toContainText("Solving it again");
  // Digits have to be visible as they come and go, and not waiting for an animation to start.
  await expect
    .poll(() =>
      page
        .locator("#grid .solver .digit")
        .evaluateAll((digits) => digits.filter((d) => getComputedStyle(d).opacity === "1").length),
    )
    .toBeGreaterThan(5);
  expect(await board(page)).toContain("0");
  await expect(messages(page)).toContainText(/\d+ guesses, \d+ of them undone/);
  expect(await board(page)).toBe(answer);
});

test("can be stopped when a puzzle takes too long", async ({ page }) => {
  // No known puzzle keeps the solver busy for long, so lose the first request to it instead.
  await interrupt(page, "solve");
  await pasteText(page, EASY);
  await press(page, "Solve");
  await press(page, "Stop");
  await expect(messages(page)).toContainText("Stopped");
  expect(await board(page)).toBe(EASY);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  expect(await board(page)).toBe(EASY_ANSWER);
});
