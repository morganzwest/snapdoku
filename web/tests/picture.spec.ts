import { readFileSync } from "node:fs";
import type { Page, Request } from "@playwright/test";
import { board, cell, choose, EXAMPLE, EXAMPLE_ANSWER, expect, kinds, messages, press, test } from "./page";

const CDN = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

/** Record everything that the page, its worker included, asks the network for. */
function recordRequests(page: Page) {
  const requests: Request[] = [];
  // Requests from a worker are reported by the context, and not always by the page.
  page.context().on("request", (request) => requests.push(request));
  return requests;
}

function expectNothingSent(requests: Request[]) {
  for (const request of requests) {
    const url = request.url();
    if (url.startsWith("blob:")) continue; // a picture shown from memory
    expect.soft(request.method(), url).toBe("GET");
    expect.soft(request.postDataBuffer(), url).toBeNull();
    expect.soft(url.startsWith(CDN) || url.startsWith("http://localhost:4173/snapdoku/"), url).toBe(true);
    expect.soft(new URL(url).search, "nothing hidden in the address").toBe("");
    expect.soft(url.length).toBeLessThan(200);
  }
}

test("goes from the example picture to the right answer, uploading nothing", async ({ page }) => {
  const requests = recordRequests(page);
  await press(page, "Try an example");
  await expect(messages(page)).toContainText("Read and solved");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
  expect(await kinds(page, "clue")).toBe(EXAMPLE.replaceAll("0", "").length);
  await expect(page.getByRole("img", { name: /cropped to its puzzle/ })).toBeVisible();

  const download = page.waitForEvent("download");
  await press(page, "Save the solved picture");
  const saved = await download;
  expect(saved.suggestedFilename()).toBe("example-solved.png");
  const png = readFileSync(await saved.path());
  expect(png.subarray(1, 4).toString()).toBe("PNG");
  expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([780, 1400]);
  expect(png.equals(readFileSync("public/example.png"))).toBe(false);

  // If this saw nothing, it would prove nothing.
  expect(requests.some((request) => request.url().includes("opencv_python"))).toBe(true);
  expect(requests.some((request) => request.url().endsWith("/example.png"))).toBe(true);
  expectNothingSent(requests);
});

test("reads a picture with the network cut off", async ({ page }) => {
  await press(page, "Try an example"); // loads everything that is needed
  await expect(messages(page)).toContainText("Read and solved");
  await press(page, "Clear all");
  await page.context().setOffline(true);
  try {
    await choose(page, "public/example.png");
    await expect(messages(page)).toContainText("Read and solved");
    expect(await board(page)).toBe(EXAMPLE_ANSWER);
  } finally {
    await page.context().setOffline(false);
  }
});

test("says what it corrected, and marks it", async ({ page }) => {
  await choose(page, "blot.png");
  await expect(messages(page)).toContainText("Solved, after a correction");
  await expect(messages(page)).toContainText("Read R8C9 as 8, corrected to 3.");
  await expect(cell(page, "R8C9")).toHaveAccessibleName("R8C9, clue 3, was 8, corrected");
  await expect(cell(page, "R8C9")).toContainText("was 8");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
});

test("never corrects a digit that is clearly printed", async ({ page }) => {
  await choose(page, "misprint.png");
  await expect(messages(page)).toContainText("Read, but the puzzle has no answer");
  await expect(messages(page)).toContainText("8 appears twice in row 8");
  await expect(messages(page)).toContainText("the puzzle itself may have a mistake");
  await expect(cell(page, "R8C9")).toHaveAccessibleName(/clue 8/);
  expect(await kinds(page, "answer")).toBe(0);
});

test("says what it doubts, and marks it", async ({ page }) => {
  await choose(page, "smudge.png");
  await expect(messages(page)).toContainText("Solved, but check the reading");
  await expect(messages(page)).toContainText(/R8C9 \(read as 3, 8\d% sure\)/);
  await expect(cell(page, "R8C9")).toHaveAccessibleName(/clue 3, in doubt/);
  await messages(page).getByRole("button", { name: "R8C9" }).click();
  await expect(cell(page, "R8C9")).toBeFocused();
});

test("shows a refused read, so that it can be fixed and solved", async ({ page }) => {
  await choose(page, "hopeless.png");
  await expect(messages(page)).toContainText("Read, but some digits look wrong");
  await expect(messages(page)).toContainText("1 appears twice in row 1: R1C5 and R1C8.");
  expect(await kinds(page, "answer")).toBe(0);
  for (const [name, digit] of [["R1C8", "4"], ["R3C3", "1"], ["R8C9", "3"], ["R9C9", "4"]] as const) {
    await cell(page, name).click();
    await page.keyboard.type(digit);
  }
  await expect.poll(() => board(page)).toBe(EXAMPLE);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
  const download = page.waitForEvent("download");
  await press(page, "Save the solved picture");
  await download;
});

test("does not blame the reading when a picture has several answers", async ({ page }) => {
  await choose(page, "several.png");
  await expect(messages(page)).toContainText("Read, but more than one answer fits");
  await expect(messages(page)).toContainText("the puzzle itself has several answers");
  await expect(messages(page)).not.toContainText("wrong");
  await press(page, "Fill in one of them");
  await expect(messages(page)).toContainText("One of several answers");
  await expect(page.getByRole("button", { name: "Save the solved picture" })).toBeHidden();
});

test("reads a 12 megapixel picture taken at an angle", async ({ page }) => {
  const picture = `data:image/png;base64,${readFileSync("public/example.png").toString("base64")}`;
  await page.evaluate(async (picture) => {
    const example = await createImageBitmap(await (await fetch(picture)).blob());
    const canvas = new OffscreenCanvas(4000, 3000);
    const context = canvas.getContext("2d")!;
    context.fillStyle = "#6b5a48";
    context.fillRect(0, 0, 4000, 3000);
    context.translate(2000, 1500);
    context.rotate(0.07);
    context.drawImage(example, -780, -1400, 1560, 2800);
    const data = new DataTransfer();
    const blob = await canvas.convertToBlob({ type: "image/jpeg", quality: 0.85 });
    data.items.add(new File([blob], "phone.jpg", { type: "image/jpeg" }));
    document.body.dispatchEvent(new DragEvent("drop", { bubbles: true, dataTransfer: data }));
  }, picture);
  await expect(messages(page)).toContainText("Reading your picture");
  await expect(messages(page)).toContainText("Read and solved");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
  const download = page.waitForEvent("download");
  await press(page, "Save the solved picture");
  await download;
});

test("says so when there is no grid, or no picture", async ({ page }) => {
  await choose(page, "no-grid.png");
  await expect(messages(page)).toContainText("No Sudoku grid found");
  await page.locator("#file").setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("not a picture"),
  });
  await expect(messages(page)).toContainText("That file is not a picture");
  await expect(messages(page)).toContainText("notes.txt");
});

test("takes dropped and pasted pictures", async ({ page }) => {
  const picture = readFileSync("public/example.png").toString("base64");
  for (const type of ["drop", "paste"] as const) {
    await page.evaluate(
      async ([type, picture]) => {
        const bytes = await (await fetch(`data:image/png;base64,${picture}`)).blob();
        const data = new DataTransfer();
        data.items.add(new File([bytes], "shot.png", { type: "image/png" }));
        const init = { bubbles: true, cancelable: true };
        document.body.dispatchEvent(
          type === "drop"
            ? new DragEvent("drop", { ...init, dataTransfer: data })
            : new ClipboardEvent("paste", { ...init, clipboardData: data }),
        );
      },
      [type, picture] as const,
    );
    await expect(messages(page)).toContainText("Read and solved");
    expect(await board(page)).toBe(EXAMPLE_ANSWER);
    await press(page, "Clear all");
  }
});
