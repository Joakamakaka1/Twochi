/** What the service worker does with a request. */
export type Handling =
  /** A document: the network first, the saved copy of the shell only when there is no network. */
  | "page"
  /** A hashed build file: the saved copy first, since its name changes with its content. */
  | "asset"
  /** Not the worker's business: the browser sends it to the network as if the worker were not there. */
  | "network";

/** Where Vite writes the hashed build files. */
export const ASSET_PREFIX = "/assets/";

interface RequestLike {
  method: string;
  mode: string;
  url: string;
}

// An allow-list: only a GET to this origin that is a page or a build file is ever stored,
// so the API (any case, as CloudFront does not fold it either) and the sign-in service
// can never end up in the cache.
export function handlingOf(request: RequestLike, origin: string): Handling {
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== origin) return "network";
  const path = url.pathname.toLowerCase();
  if (path === "/api" || path.startsWith("/api/")) return "network";
  if (request.mode === "navigate") return "page";
  if (url.pathname.startsWith(ASSET_PREFIX)) return "asset";
  return "network";
}
