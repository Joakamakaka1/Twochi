import { describe, expect, it } from "vitest";

// The author label over each bubble (WCAG 1.4.3: 4.5:1 for text this size), read from the
// stylesheets so a token swapped in either place is caught.
const tokens = import.meta.glob<string>("/src/shared/ui/tokens.css", { query: "?raw", import: "default", eager: true });
const sheet = import.meta.glob<string>("./ChatSheet.module.css", { query: "?raw", import: "default", eager: true });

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

/** The token a rule gives to a property: `var(--color-x)` in the first rule with that selector. */
function tokenOf(selector: string, property: string): string {
  const rule = new RegExp(String.raw`${escaped(selector)}\s*{([^}]*)}`).exec(only(sheet));
  const value = new RegExp(String.raw`(?<![\w-])${property}:\s*var\(--([\w-]+)\)`).exec(rule?.[1] ?? "");
  if (value?.[1] === undefined) throw new Error(`${selector} gives no ${property}`);
  return value[1];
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

describe("the chat's text over its bubbles", () => {
  const bubbles = [
    ["a line of yours", '.line[data-from="me"]'],
    ["a line of the pet's", '.line[data-from="pet"]'],
  ] as const;

  it.each(bubbles)("reads at 4.5:1 or more in the author label of %s", (_name, bubble) => {
    const ground = token(tokenOf(bubble, "background"));
    expect(contrast(token(tokenOf(".who", "color")), ground)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(bubbles)("reads at 4.5:1 or more in the note under %s", (_name, bubble) => {
    const ground = token(tokenOf(bubble, "background"));
    expect(contrast(token(tokenOf(".note", "color")), ground)).toBeGreaterThanOrEqual(4.5);
  });
});
