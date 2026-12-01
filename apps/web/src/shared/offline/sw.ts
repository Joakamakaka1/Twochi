import { handlingOf } from "./cachePolicy";

// The service worker (TWO-104). Vite builds it as its own entry, /sw.js, and the
// `serviceWorker` plugin of vite.config.ts fills in these two: the files of this build and
// a name that changes with their content, so every deploy ships a different worker.
declare const __BUILD__: string;
declare const __FILES__: readonly string[];

// Only what the worker uses of its scope; the DOM and worker libraries cannot share a program.
interface WorkerEvent {
  waitUntil(work: Promise<unknown>): void;
}
interface FetchWorkerEvent extends WorkerEvent {
  request: Request;
  respondWith(response: Promise<Response>): void;
}
interface WorkerScope {
  location: { origin: string };
  clients: { claim(): Promise<void> };
  skipWaiting(): Promise<void>;
  // The worker relays requests the page made, so it uses its own fetch: it is no API caller.
  fetch: typeof fetch;
  addEventListener(type: "install" | "activate", listener: (event: WorkerEvent) => void): void;
  addEventListener(type: "fetch", listener: (event: FetchWorkerEvent) => void): void;
}

const worker = self as unknown as WorkerScope;

const CACHE_PREFIX = "twochi-shell-";
const CACHE_NAME = `${CACHE_PREFIX}${__BUILD__}`;
// CloudFront answers every front route with this file, so one copy is the shell of all.
const SHELL = "/index.html";

async function precache(): Promise<void> {
  const cache = await caches.open(CACHE_NAME);
  // `reload` skips the browser's own HTTP cache: a stale index.html would pin the old build.
  await cache.addAll(__FILES__.map((file) => new Request(file, { cache: "reload" })));
}

// A new worker takes over at once: pages are network-first and files are named by hash,
// so a reload after a deploy shows the new build and nothing stays stuck on the old one.
worker.addEventListener("install", (event) => {
  event.waitUntil(precache().then(() => worker.skipWaiting()));
});

worker.addEventListener("activate", (event) => {
  const dropOldBuilds = async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME) await caches.delete(name);
    }
    await worker.clients.claim();
  };
  event.waitUntil(dropOldBuilds());
});

async function page(request: Request): Promise<Response> {
  let response: Response;
  try {
    response = await worker.fetch(request);
  } catch (error) {
    const shell = await caches.match(SHELL);
    if (shell === undefined) throw error;
    return shell;
  }
  // Only a document is the shell: a file typed into the address bar must not replace it.
  if (response.ok && response.headers.get("content-type")?.startsWith("text/html") === true) {
    const cache = await caches.open(CACHE_NAME);
    // A copy without the page's URL: a sign-in redirect's query string must not stay in the cache.
    await cache.put(SHELL, new Response(response.clone().body, response));
  }
  return response;
}

async function asset(request: Request): Promise<Response> {
  const cache = await caches.open(CACHE_NAME);
  // A hashed name is one content, so `Vary: Origin` must not tell a script tag's request from the one that saved it.
  const saved = await cache.match(request, { ignoreVary: true });
  if (saved !== undefined) return saved;
  const response = await worker.fetch(request);
  // Only a whole file: the cache refuses a partial (206) response.
  if (response.status === 200) await cache.put(request, response.clone());
  return response;
}

worker.addEventListener("fetch", (event) => {
  const handling = handlingOf(event.request, worker.location.origin);
  if (handling === "page") event.respondWith(page(event.request));
  else if (handling === "asset") event.respondWith(asset(event.request));
});
