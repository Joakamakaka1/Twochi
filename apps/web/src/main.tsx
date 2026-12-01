import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App, wire } from "./app";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("Missing #root element");
}

const wiring = wire();

createRoot(root).render(
  <StrictMode>
    <App wiring={wiring} />
  </StrictMode>,
);

// The worker only runs in the built app: in dev it would keep serving the last build.
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    // `none` makes the browser check /sw.js on the network, not in its HTTP cache, for a new version.
    navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" }).catch(() => {
      // The app works without the worker: it just does not open offline.
    });
  });
}
