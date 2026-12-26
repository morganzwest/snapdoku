import { defineConfig } from "vite";

// Test mode adds a stand-in for the image reader. It is built apart so that it cannot be deployed.
export default defineConfig(({ mode }) => ({
  base: "/Sudoku-Solver/",
  build: { outDir: mode === "test" ? "dist-test" : "dist", target: "es2022" },
  worker: { format: "es" },
  assetsInclude: ["**/*.whl"],
}));
