import { describe, expect, it } from "vitest";

// The need rings are graphics that carry information (WCAG 1.4.11: 3:1 against what is
// behind them), read from the stylesheets so a token swapped in either place is caught.
const tokens = import.meta.glob<string>("/src/shared/ui/tokens.css", { query: "?raw", import: "default", eager: true });
const sheet = import.meta.glob<string>("./NeedRings.module.css", { query: "?raw", import: "default", eager: true });

function only(files: Record<string, string>): string {
  const text = Object.values(files)[0];
  if (text === undefined) throw new Error("stylesheet missing");
  return text;
}

function escaped(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, String.raw`\$&`);
}

function token(name: string): string {
  const match = new RegExp(String.raw`--${name}:\s*(#[0-9a-f]{6})`, "i").exec(only(tokens));
  if (match?.[1] === undefined) throw new Error(`--${name} is missing`);
  return match[1];
}

/** The token a rule gives to a property: `var(--color-x)` in the rule with that selector (alone or last of a group). */
function tokenOf(selector: string, property: string): string {
  const rules = only(sheet).matchAll(new RegExp(String.raw`(?:^|[\n,]\s*)${escaped(selector)}\s*{([^}]*)}`, "g"));
  for (const [, body] of rules) {
    const value = new RegExp(String.raw`(?<![\w-])${property}:\s*var\(--([\w-]+)\)`).exec(body ?? "");
    if (value?.[1] !== undefined) return value[1];
  }
  throw new Error(`${selector} gives no ${property}`);
}

function luminance(hex: string): number {
  const [red = 0, green = 0, blue = 0] = [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(first: string, second: string): number {
  const [light = 0, dark = 0] = [luminance(first), luminance(second)].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}

const GRAPHIC = 3;

describe("the need rings", () => {
  // The card the rings sit on, and the disc behind a ring whose need the pet asks for.
  const grounds = [
    ["the card", token("color-surface")],
    ["the disc of a need the pet asks for", token("color-alert-soft")],
  ] as const;

  it.each(grounds)("draw their track at 3:1 or more on %s", (_name, ground) => {
    expect(contrast(token(tokenOf(".track", "stroke")), ground)).toBeGreaterThanOrEqual(GRAPHIC);
  });

  it("draw the filled part at 3:1 or more on the card", () => {
    expect(contrast(token(tokenOf(".fill", "stroke")), token("color-surface"))).toBeGreaterThanOrEqual(GRAPHIC);
  });

  it("draw the filled part of a need the pet asks for at 3:1 or more on its disc", () => {
    const fill = token(tokenOf(".need[data-asks] .fill", "stroke"));
    expect(contrast(fill, token("color-alert-soft"))).toBeGreaterThanOrEqual(GRAPHIC);
  });
});
