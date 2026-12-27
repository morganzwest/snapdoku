import { defineConfig } from "vite";

export default defineConfig({
  base: "/snapdoku/",
  build: { target: "es2022" },
  worker: { format: "es" },
  server: { fs: { allow: [".."] } }, // the benchmark results are outside this folder
  assetsInclude: ["**/*.whl"],
});
