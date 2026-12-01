import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

const WORKER_FILE = "sw.js";

async function shortDigest(text: string): Promise<string> {
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
  return Array.from(bytes.slice(0, 6), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

// The service worker is its own entry (src/shared/offline/sw.ts), so it keeps a fixed name
// and sits at the root, where its scope covers the whole app. This fills in the files of
// the build, to save them on install, and a name taken from their content: every deploy
// ships a different worker, which is how the browser finds out there is a new version.
function serviceWorker(): Plugin {
  return {
    name: "twochi-service-worker",
    apply: "build",
    generateBundle: {
      // After Vite has emitted index.html.
      order: "post",
      async handler(_options, bundle) {
        const worker = bundle[WORKER_FILE];
        if (worker?.type !== "chunk") throw new Error(`The build has no ${WORKER_FILE} entry.`);
        // A classic script cannot import: a chunk shared with the app would break it silently.
        if (worker.imports.length > 0) throw new Error(`${WORKER_FILE} must not import chunks: ${worker.imports.join(", ")}.`);
        const names = Object.keys(bundle).filter((name) => name !== WORKER_FILE && !name.endsWith(".map"));
        // A hashed name already carries its file's content; index.html is the one that does not.
        const content = names.map((name) => {
          const output = bundle[name];
          return output?.type === "asset" && name.endsWith(".html") ? `${name}:${String(output.source)}` : name;
        });
        const fills = {
          __BUILD__: await shortDigest(content.sort().join("|")),
          __FILES__: names.map((name) => `/${name}`),
        };
        for (const [token, value] of Object.entries(fills)) {
          if (!worker.code.includes(token)) throw new Error(`${WORKER_FILE} never reads ${token}.`);
          worker.code = worker.code.replaceAll(token, JSON.stringify(value));
        }
      },
    },
  };
}

export default defineConfig(({ mode }) => {
  // TWOCHI_DEV_API_URL: where the local API listens, from the shell or .env.local.
  const env = loadEnv(mode, ".", "TWOCHI_");
  return {
    plugins: [react(), serviceWorker()],
    build: {
      rolldownOptions: {
        input: { index: "index.html", sw: "src/shared/offline/sw.ts" },
        output: { entryFileNames: (chunk) => (chunk.name === "sw" ? WORKER_FILE : "assets/[name]-[hash].js") },
      },
    },
    server: {
      // In production CloudFront serves /api from the page's origin; here Vite does.
      proxy: { "/api": env.TWOCHI_DEV_API_URL ?? "http://127.0.0.1:8000" },
    },
    test: {
      include: ["src/**/*.test.{ts,tsx}"],
      // Stylesheets stay empty in tests, except the ?raw reads of the style tokens test.
      css: { include: [/[?&]raw(?:&|$)/] },
    },
  };
});
