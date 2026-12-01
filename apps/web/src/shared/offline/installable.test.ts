import { describe, expect, it } from "vitest";

// What makes Twochi installable (TWO-104): a manifest whose colours and icons are the
// ones the app really has, and the page tags iOS reads in place of the manifest.
const TOKENS = "/src/shared/ui/tokens.css";

const manifestText = import.meta.glob<string>("/public/manifest.webmanifest", {
  query: "?raw",
  import: "default",
  eager: true,
});
const iconSource = import.meta.glob<string>("/public/icon.svg", { query: "?raw", import: "default", eager: true });
const publicFiles = Object.keys(import.meta.glob("/public/*"));
const tokensCss = import.meta.glob<string>("/src/shared/ui/tokens.css", {
  query: "?raw",
  import: "default",
  eager: true,
});
const indexHtml = import.meta.glob<string>("/index.html", { query: "?raw", import: "default", eager: true });

interface Manifest {
  name: string;
  short_name: string;
  lang: string;
  start_url: string;
  scope: string;
  display: string;
  orientation: string;
  theme_color: string;
  background_color: string;
  icons: { src: string; sizes: string; type: string; purpose?: string }[];
}

function token(name: string): string {
  const css = tokensCss[TOKENS] ?? "";
  const match = new RegExp(String.raw`${name}:\s*(#[0-9a-f]{6})\s*;`, "i").exec(css);
  if (match?.[1] === undefined) throw new Error(`${name} is not a colour token`);
  return match[1].toLowerCase();
}

function manifest(): Manifest {
  const text = manifestText["/public/manifest.webmanifest"];
  if (text === undefined) throw new Error("public/manifest.webmanifest is missing");
  return JSON.parse(text) as Manifest;
}

describe("the manifest", () => {
  it("opens the app full screen under its own name", () => {
    expect(manifest()).toMatchObject({
      name: "Twochi",
      short_name: "Twochi",
      lang: "es",
      start_url: "/",
      scope: "/",
      display: "standalone",
      orientation: "portrait",
    });
  });

  it("takes its colours from the style tokens", () => {
    expect(manifest().theme_color.toLowerCase()).toBe(token("--color-background"));
    expect(manifest().background_color.toLowerCase()).toBe(token("--color-background"));
  });

  it("offers the icons Android asks for, and every file exists", () => {
    const icons = manifest().icons.map(({ src, sizes, purpose }) => ({ src, sizes, purpose: purpose ?? "any" }));
    expect(icons).toEqual([
      { src: "/icon-192.png", sizes: "192x192", purpose: "any" },
      { src: "/icon-512.png", sizes: "512x512", purpose: "any" },
      { src: "/icon-512-maskable.png", sizes: "512x512", purpose: "maskable" },
    ]);
    for (const { src } of icons) expect(publicFiles).toContain(`/public${src}`);
  });

  it("draws the icon on the brand colour", () => {
    expect(iconSource["/public/icon.svg"]?.toLowerCase()).toContain(token("--color-primary"));
  });
});

describe("the page", () => {
  const page = indexHtml["/index.html"] ?? "";

  it("links the manifest and the icons", () => {
    expect(page).toContain('<link rel="manifest" href="/manifest.webmanifest"');
    expect(page).toContain('<link rel="apple-touch-icon" href="/apple-touch-icon.png"');
    expect(page).toContain('<link rel="icon" href="/favicon.ico"');
    expect(page).toContain('<link rel="icon" href="/icon.svg" type="image/svg+xml"');
    for (const file of ["/apple-touch-icon.png", "/favicon.ico", "/icon.svg"]) {
      expect(publicFiles).toContain(`/public${file}`);
    }
  });

  it("lets the phone keyboard resize the page instead of covering the chat input", () => {
    expect(page).toMatch(/<meta name="viewport"[^>]*interactive-widget=resizes-content/);
    expect(page).toContain("viewport-fit=cover");
  });

  it("gives iOS its title, full-screen mode and the browser bar colour", () => {
    expect(page).toContain('<meta name="apple-mobile-web-app-title" content="Twochi"');
    expect(page).toContain('<meta name="apple-mobile-web-app-capable" content="yes"');
    expect(page).toContain('<meta name="apple-mobile-web-app-status-bar-style" content="default"');
    expect(page).toContain(`<meta name="theme-color" content="${token("--color-background")}"`);
  });
});
