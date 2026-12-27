// Takes the screenshots in web/screenshots. Build first, then run `npm run screenshots`.
import { mkdirSync } from "node:fs";
import { chromium } from "@playwright/test";
import { preview } from "vite";

const server = await preview({ preview: { port: 4176, strictPort: true } });
const browser = await chromium.launch();
const desktop = { width: 1280, height: 800 };
const phone = { width: 360, height: 740 };
const heading = (page, text) => page.locator("#print h2", { hasText: text }).waitFor({ timeout: 80_000 });

const shots = {
  "desktop-light-solved": [desktop, "light", async (page) => {
    await page.locator("#example").click();
    await heading(page, "Read and solved");
  }],
  "desktop-dark-steps": [desktop, "dark", async (page) => {
    await page.locator("#example").click();
    await heading(page, "Read and solved");
    await page.locator("#steps").click();
    await page.locator("#working li button", { hasText: "Claiming" }).first().click();
  }],
  "desktop-light-performance": [desktop, "light", async (page) => {
    await page.locator("#example").click();
    await heading(page, "Read and solved");
    await page.locator("[aria-controls=performance]").click();
    await page.locator("#performance .figures").first().waitFor();
  }],
  "phone-light-corrected": [phone, "light", async (page) => {
    await page.locator("#file").setInputFiles("tests/pictures/blot.png");
    await heading(page, "after a correction");
  }],
  "phone-dark-hint": [phone, "dark", async (page) => {
    await page.locator("#example").click();
    await heading(page, "Read and solved");
    await page.locator("#hint").click();
    await page.locator("[data-mode=hint]").waitFor();
  }],
};

mkdirSync("screenshots", { recursive: true });
await Promise.all(
  Object.entries(shots).map(async ([name, [viewport, colorScheme, act]]) => {
    const small = viewport === phone;
    const page = await browser.newPage({
      viewport, colorScheme, deviceScaleFactor: small ? 2 : 1, hasTouch: small, isMobile: small,
    });
    await page.goto("http://localhost:4176/snapdoku/");
    await act(page);
    await page.waitForTimeout(1500); // for the pen to finish, and any scrolling
    await page.mouse.move(0, 0);
    await page.screenshot({ path: `screenshots/${name}.png` });
  }),
);
await browser.close();
await server.close();
