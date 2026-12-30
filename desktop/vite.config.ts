import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The Python core serves the finished page, so it is built into the package.
export default defineConfig({
  root: "ui",
  plugins: [react()],
  build: { outDir: "../../src/speiihosting/webui", emptyOutDir: true, target: "es2022" },
});
