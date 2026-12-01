import { describe, expect, it } from "vitest";

import { handlingOf } from "./cachePolicy";

// The service worker's seam (TWO-104): for each request, what it does with it. Anything
// it does not store or serve goes straight to the network, as if it were not there.
const ORIGIN = "https://twochi.example";

function request(path: string, init: { method?: string; mode?: string; origin?: string } = {}) {
  return { method: init.method ?? "GET", mode: init.mode ?? "cors", url: `${init.origin ?? ORIGIN}${path}` };
}

describe("handlingOf", () => {
  it("never touches the API, whatever kind of request it is", () => {
    for (const path of ["/api/pets/1", "/api/health", "/api/pets?limit=2", "/api", "/API/pets", "/Api/pets"]) {
      expect({ path, get: handlingOf(request(path), ORIGIN) }).toEqual({ path, get: "network" });
      expect({ path, page: handlingOf(request(path, { mode: "navigate" }), ORIGIN) }).toEqual({
        path,
        page: "network",
      });
    }
  });

  it("never touches a write, not even one that navigates", () => {
    for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
      expect(handlingOf(request("/", { method, mode: "navigate" }), ORIGIN)).toBe("network");
      expect(handlingOf(request("/assets/index-abc123.js", { method }), ORIGIN)).toBe("network");
    }
  });

  it("never touches another origin, such as the sign-in service", () => {
    const supabase = "https://project.supabase.co";
    expect(handlingOf(request("/auth/v1/token", { origin: supabase }), ORIGIN)).toBe("network");
    expect(handlingOf(request("/assets/index-abc123.js", { origin: supabase }), ORIGIN)).toBe("network");
    expect(handlingOf(request("/", { origin: supabase, mode: "navigate" }), ORIGIN)).toBe("network");
  });

  it("serves a page, the app's front routes included, from the network first", () => {
    for (const path of ["/", "/index.html", "/casa", "/u/ana"]) {
      expect({ path, handling: handlingOf(request(path, { mode: "navigate" }), ORIGIN) }).toEqual({
        path,
        handling: "page",
      });
    }
  });

  it("serves the hashed build files from the cache first", () => {
    expect(handlingOf(request("/assets/index-abc123.js"), ORIGIN)).toBe("asset");
    expect(handlingOf(request("/assets/nunito-latin-wght-9f8e7d.woff2"), ORIGIN)).toBe("asset");
  });

  it("leaves the manifest, the icons and the worker itself to the network", () => {
    for (const path of ["/manifest.webmanifest", "/sw.js", "/icon.svg", "/favicon.ico", "/apple-touch-icon.png"]) {
      expect({ path, handling: handlingOf(request(path), ORIGIN) }).toEqual({ path, handling: "network" });
    }
  });
});
