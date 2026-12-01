import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Home } from "../../shared";
import { StreakBadge } from "./StreakBadge";

type Streak = Home["streak"];

const badge = (streak: Partial<Streak> = {}) =>
  renderToStaticMarkup(<StreakBadge streak={{ current: 0, best: 0, today: "both_missing", ...streak }} />);

describe("StreakBadge", () => {
  it("shows the days in a row the couple has cared", () => {
    expect(badge({ current: 12, best: 12 })).toContain("12 días seguidos");
  });

  it("says the day, not the days, for a streak of one", () => {
    expect(badge({ current: 1, best: 1 })).toContain("1 día seguido");
  });

  it("invites the couple to start when there is no streak", () => {
    const html = badge();

    expect(html).toContain("Empezad vuestra racha");
    expect(html).not.toContain("0 días");
  });

  it("shows the best streak beside the current one", () => {
    expect(badge({ current: 4, best: 9 })).toContain("récord 9");
  });

  it("shows the best streak when the current one is the best", () => {
    expect(badge({ current: 4, best: 4 })).toContain("récord 4");
  });

  it("keeps the best streak when the current one is over", () => {
    expect(badge({ current: 0, best: 7 })).toContain("récord 7");
  });

  it("invites the couple to start again, not to start, when a streak with a record is over", () => {
    const html = badge({ current: 0, best: 7, today: "you_missing" });

    expect(html).toContain("A por otra racha · récord 7");
    expect(html).not.toContain("Empezad vuestra racha");
  });

  it("shows no record before the couple has ever had a streak", () => {
    expect(badge()).not.toContain("récord");
  });

  it("says that today already counts", () => {
    expect(badge({ current: 4, best: 4, today: "counted" })).toContain("Hoy ya cuenta");
  });

  it("tells the person that they still have to care today", () => {
    expect(badge({ current: 3, best: 3, today: "you_missing" })).toContain("Te falta cuidar hoy");
  });

  it("tells the person that their partner still has to care today", () => {
    expect(badge({ current: 3, best: 3, today: "partner_missing" })).toContain("A tu pareja le falta cuidar hoy");
  });

  it("tells the person that both still have to care today", () => {
    expect(badge({ current: 3, best: 3, today: "both_missing" })).toContain("Os falta cuidar hoy a los dos");
  });
});
