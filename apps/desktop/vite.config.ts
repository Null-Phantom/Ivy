import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig(({ mode }) => {
  const isProd = mode === "production";
  const isStaging = mode === "staging";

  return {
    plugins: [react(), tailwindcss()],
    clearScreen: false,
    resolve: {
      alias: {
        "@": path.resolve(import.meta.dirname, "./src"),
      },
    },
    build: {
      // Production omits public source maps; staging generates hidden maps for symbolication only.
      sourcemap: isProd ? false : isStaging ? "hidden" : true,
    },
    server: {
      port: 1420,
      strictPort: true,
      host: "127.0.0.1",
    },
  };
});
