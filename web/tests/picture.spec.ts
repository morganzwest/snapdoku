import { readFileSync } from "node:fs";
import type { Page, Request } from "@playwright/test";
import {
  board,
  cell,
  choose,
  EASY,
  EASY_ANSWER,
  EXAMPLE,
  EXAMPLE_ANSWER,
  expect,
  holdExample,
  holdFile,
  interrupt,
  kinds,
  messages,
  pasteText,
  press,
  test,
  type,
} from "./page";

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

for (const [degrees, way] of [[90, "on its side"], [180, "upside down"], [270, "on its side"]] as const) {
  test(`reads a picture turned by ${degrees} degrees, and says so`, async ({ page }) => {
    const picture = `data:image/png;base64,${readFileSync("public/example.png").toString("base64")}`;
    await page.evaluate(
      async ([picture, degrees]) => {
        const example = await createImageBitmap(await (await fetch(picture)).blob());
        const { width, height } = example;
        const canvas = degrees === 180 ? new OffscreenCanvas(width, height) : new OffscreenCanvas(height, width);
        const context = canvas.getContext("2d")!;
        context.translate(canvas.width / 2, canvas.height / 2);
        context.rotate((degrees * Math.PI) / 180);
        context.drawImage(example, -width / 2, -height / 2);
        const data = new DataTransfer();
        data.items.add(new File([await canvas.convertToBlob()], "turned.png", { type: "image/png" }));
        document.body.dispatchEvent(new DragEvent("drop", { bubbles: true, dataTransfer: data }));
      },
      [picture, degrees] as const,
    );
    await expect(messages(page)).toContainText("Read and solved");
    await expect(messages(page)).toContainText(`Your picture is ${way}, so it was turned to read the puzzle.`);
    await expect(messages(page)).toContainText("Every digit read clearly");
    expect(await board(page)).toBe(EXAMPLE_ANSWER);

    // The saved picture is as it was given.
    const { png } = await savePicture(page);
    const size = [png.readUInt32BE(16), png.readUInt32BE(20)];
    expect(size).toEqual(degrees === 180 ? [780, 1400] : [1400, 780]);
  });
}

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

/** The width of the picture on show, which tells the test pictures apart. The example is 780. */
const shownWidth = (page: Page) => page.locator("#picture image").getAttribute("width");

async function savePicture(page: Page) {
  const download = page.waitForEvent("download");
  await press(page, "Save the solved picture");
  const saved = await download;
  return { name: saved.suggestedFilename(), png: readFileSync(await saved.path()) };
}

test("undo takes a picture away with its puzzle", async ({ page }) => {
  await page.evaluate(() => {
    const [create, revoke] = [URL.createObjectURL, URL.revokeObjectURL];
    const live = new Set<string>();
    URL.createObjectURL = (source) => {
      const url = create.call(URL, source);
      live.add(url);
      return url;
    };
    URL.revokeObjectURL = (url) => {
      live.delete(url);
      revoke.call(URL, url);
    };
    Object.assign(window, { live });
  });
  const live = () => page.evaluate(() => (window as unknown as { live: Set<string> }).live.size);

  await type(page, EASY);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  await choose(page, "smudge.png");
  await expect(messages(page)).toContainText("Solved, but check the reading");

  await press(page, "Undo"); // the answer
  await expect.poll(() => board(page)).toBe(EXAMPLE);
  await expect(page.locator("#picture")).toBeVisible();
  await expect(cell(page, "R8C9")).toHaveAccessibleName(/in doubt/);
  expect(await live()).toBe(1);

  await press(page, "Undo"); // the picture
  await expect.poll(() => board(page)).toBe(EASY_ANSWER);
  await expect(page.locator("#picture")).toBeHidden();
  await expect(page.getByRole("gridcell", { name: /in doubt/ })).toHaveCount(0);
  expect(await live()).toBe(0);

  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  await expect(page.getByRole("button", { name: "Save the solved picture" })).toHaveCount(0);
});

test("undo brings a picture back with its puzzle", async ({ page }) => {
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("Read and solved");
  const first = await savePicture(page);

  const replacements = [
    () => press(page, "Clear all"),
    () => pasteText(page, EASY),
    async () => {
      await press(page, "New puzzle");
      await press(page, "Easy");
      await expect(messages(page)).toContainText(/An easy puzzle with \d\d clues/);
    },
  ];
  for (const replace of replacements) {
    await replace();
    await expect(page.locator("#picture")).toBeHidden();
    await press(page, "Undo");
    await expect.poll(() => board(page)).toBe(EXAMPLE_ANSWER);
    expect(await shownWidth(page)).toBe("780");
  }
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  expect((await savePicture(page)).png.equals(first.png)).toBe(true);
});

test("undo goes back through several pictures, and saves the one on show", async ({ page }) => {
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("Read and solved");
  const first = await savePicture(page);
  expect(first.name).toBe("example-solved.png");

  await choose(page, "blot.png");
  await expect(messages(page)).toContainText("Solved, after a correction");
  expect(await shownWidth(page)).not.toBe("780");
  const second = await savePicture(page);
  expect(second.name).toBe("blot-solved.png");
  expect(second.png.equals(first.png)).toBe(false);

  await press(page, "Undo");
  expect(await shownWidth(page)).not.toBe("780");
  await press(page, "Undo");
  expect(await shownWidth(page)).toBe("780");
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  // Python was last given the second picture, so it has to read the first one again.
  const again = await savePicture(page);
  expect(again.name).toBe("example-solved.png");
  expect(again.png.equals(first.png)).toBe(true);
});

test("a picture that cannot be read does not replace the one on show", async ({ page }) => {
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("Read and solved");
  const first = await savePicture(page);
  await choose(page, "no-grid.png");
  await expect(messages(page)).toContainText("No Sudoku grid found");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
  await expect.poll(() => shownWidth(page)).toBe("780");
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  expect((await savePicture(page)).png.equals(first.png)).toBe(true);
});

test("still saves the picture after something has been stopped", async ({ page }) => {
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("Read and solved");
  const first = await savePicture(page);

  // Stopping starts Python again, which then has to read the picture again. The second time round,
  // what is stopped is the saving itself.
  for (const [request, name] of [["solve", "Solve"], ["draw", "Save it again"]] as const) {
    await interrupt(page, request);
    await press(page, name);
    await press(page, "Stop");
    await expect(messages(page)).toContainText("Stopped");
    await press(page, "Solve");
    await expect(messages(page)).toContainText("Solved in");
    expect((await savePicture(page)).png.equals(first.png)).toBe(true);
  }
});

test("still saves the picture after the solver has broken down", async ({ page }) => {
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("Read and solved");
  const first = await savePicture(page);
  await interrupt(page, "draw", "break");
  await press(page, "Save it again");
  await expect(messages(page)).toContainText("The solver could not be downloaded");
  const download = page.waitForEvent("download");
  await press(page, "Try again");
  expect(readFileSync(await (await download).path()).equals(first.png)).toBe(true);
});

test("asks for the picture again when it cannot be opened a second time", async ({ page }) => {
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("Read and solved");
  await interrupt(page, "solve");
  await press(page, "Solve");
  await press(page, "Stop");
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  // As when the file has been deleted since.
  await page.evaluate(() => {
    window.createImageBitmap = () => Promise.reject(new DOMException("Gone", "InvalidStateError"));
  });
  await press(page, "Save the solved picture");
  await expect(messages(page)).toContainText("The picture could not be opened again");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  await expect(page.getByRole("button", { name: "Save the solved picture" })).toHaveCount(0);
});

const ready = (page: Page) => expect(page.locator("html")).toHaveAttribute("data-engine", "ready");

test("the example does not replace digits typed while it downloads", async ({ page }) => {
  const release = await holdExample(page);
  await press(page, "Try an example");
  await expect(messages(page)).toContainText("Getting the example");
  await type(page, "53");
  await expect(messages(page)).toContainText("Ready when you are");
  await release();
  await expect(messages(page)).toContainText("Ready when you are");
  expect(await board(page)).toBe("53".padEnd(81, "0"));
  await expect(page.locator("#picture")).toBeHidden();
});

test("the example gives way to anything else started while it downloads", async ({ page }) => {
  const started: [what: () => Promise<void>, said: string | RegExp][] = [
    [() => type(page, EASY[0]!), "Ready when you are"], // the digit that is there already
    [() => press(page, "Undo"), "Ready when you are"],
    [() => press(page, "Clear all"), "Add a picture, or type the clues"],
    [() => pasteText(page, EXAMPLE), "Ready when you are"],
    [() => press(page, "Solve"), "Solved in"],
    [
      async () => {
        await press(page, "New puzzle");
        await press(page, "Easy");
      },
      /An easy puzzle with \d\d clues/,
    ],
  ];
  await type(page, "1"); // so that there is something to undo
  for (const [start, said] of started) {
    await pasteText(page, EASY);
    const release = await holdExample(page);
    await press(page, "Try an example");
    await expect(messages(page)).toContainText("Getting the example");
    await start();
    await expect(messages(page)).toContainText(said);
    const kept = await board(page);
    await release();
    await expect(messages(page)).toContainText(said);
    expect(await board(page)).toBe(kept);
  }
});

test("says that the example could not be downloaded only while it is wanted", async ({ page }) => {
  let release = await holdExample(page, "abort");
  await press(page, "Try an example");
  await expect(messages(page)).toContainText("Getting the example");
  await type(page, "5");
  await release();
  await expect(messages(page)).toContainText("Ready when you are");

  release = await holdExample(page, "abort");
  await press(page, "Try an example");
  await release();
  await expect(messages(page)).toContainText("The example could not be downloaded");
});

test("text that is not a puzzle does not leave the page looking busy", async ({ page }) => {
  const release = await holdExample(page);
  await press(page, "Try an example");
  await expect(messages(page)).toContainText("Getting the example");
  await press(page, "Paste text");
  await page.getByLabel("Puzzle text").fill("hello");
  await press(page, "Use this puzzle");
  await expect(page.getByRole("alert")).toContainText("Unexpected 'h'");
  await press(page, "Cancel");
  await expect(messages(page)).toContainText("Add a picture, or type the clues");
  await release();
  await expect(messages(page)).toContainText("Add a picture, or type the clues");
});

test("a file that opens slowly does not replace anything started after it", async ({ page }) => {
  let release = await holdFile(page, "blot.png");
  await choose(page, "blot.png");
  await expect(messages(page)).toContainText("Opening your picture");
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("Read and solved");
  await release();
  await expect(messages(page)).toContainText("Read and solved");
  expect(await shownWidth(page)).toBe("780");

  // Nor does the page complain about one that turns out not to be a picture.
  release = await holdFile(page, "notes.txt");
  await page.locator("#file").setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("not a picture"),
  });
  await expect(messages(page)).toContainText("Opening your picture");
  await press(page, "Solve");
  await expect(messages(page)).toContainText("Solved in");
  await release();
  await expect(messages(page)).toContainText("Solved in");
  expect(await board(page)).toBe(EXAMPLE_ANSWER);
});

test("can be stopped while a picture is downloaded or opened", async ({ page }) => {
  await ready(page);
  const pictures = [
    [await holdExample(page), () => press(page, "Try an example"), "Getting the example"],
    [await holdFile(page, "blot.png"), () => choose(page, "blot.png"), "Opening your picture"],
  ] as const;
  for (const [release, add, said] of pictures) {
    await add();
    await expect(messages(page)).toContainText(said);
    await press(page, "Stop");
    await expect(messages(page)).toContainText("Stopped");
    // The solver has no part in this yet, so there is no need to load it again.
    expect(await page.locator("html").getAttribute("data-engine")).toBe("ready");
    await release();
    await expect(messages(page)).toContainText("Stopped");
    await expect(page.locator("#picture")).toBeHidden();
  }
});

test("trying a picture again does not replace digits typed while it opens", async ({ page }) => {
  await ready(page);
  await interrupt(page, "scan", "break");
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("The solver could not be downloaded");
  const release = await holdFile(page, "example.png");
  await press(page, "Try again");
  await expect(messages(page)).toContainText("Opening your picture");
  await type(page, "5");
  await release();
  await expect(messages(page)).toContainText("Ready when you are");
  expect(await board(page)).toBe("5".padEnd(81, "0"));
});

test("says so when a picture is gone by the time that it is tried again", async ({ page }) => {
  await ready(page);
  await interrupt(page, "scan", "break");
  await choose(page, "public/example.png");
  await expect(messages(page)).toContainText("The solver could not be downloaded");
  // As when the file has been deleted since.
  await page.evaluate(() => {
    window.createImageBitmap = () => Promise.reject(new DOMException("Gone", "InvalidStateError"));
  });
  await press(page, "Try again");
  await expect(messages(page)).toContainText("The picture could not be opened again");
  await expect(messages(page)).toContainText("To have it read, add it again.");
  await expect(page.getByRole("button", { name: "Choose another picture" })).toBeVisible();
});
