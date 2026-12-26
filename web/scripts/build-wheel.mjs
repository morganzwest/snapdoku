// Builds the snapdoku wheel from this repo and puts it where the page can import it.
// The file name is fixed so that the code can refer to it; Vite adds a hash when it bundles it.
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const web = dirname(dirname(fileURLToPath(import.meta.url)));
const repo = dirname(web);
const cache = join(web, ".cache");

const local = ["Scripts/python.exe", "bin/python"].map((path) => join(repo, ".venv", path));
const python = process.env.PYTHON ?? local.find(existsSync) ?? "python";

mkdirSync(cache, { recursive: true });
const out = mkdtempSync(join(cache, "wheel-"));
try {
  execFileSync(python, ["-m", "pip", "wheel", "--quiet", "--no-deps", "--wheel-dir", out, repo], {
    stdio: "inherit",
  });
  const [wheel, ...others] = readdirSync(out).filter((name) => name.endsWith(".whl"));
  if (!wheel || others.length) throw new Error("Expected pip to build exactly one wheel.");
  copyFileSync(join(out, wheel), join(cache, "snapdoku.whl"));
  console.log(`Built ${wheel}`);
} finally {
  rmSync(out, { recursive: true, force: true });
}
