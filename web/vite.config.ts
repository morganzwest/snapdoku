import { defineConfig } from "vite";

export default defineConfig({
  base: "/snapdoku/",
  build: { target: "es2022" },
  worker: { format: "es" },
  assetsInclude: ["**/*.whl"],
});
