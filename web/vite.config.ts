import { defineConfig } from "vite";

export default defineConfig({
  base: "/Sudoku-Solver/",
  build: { target: "es2022" },
  worker: { format: "es" },
  assetsInclude: ["**/*.whl"],
});
