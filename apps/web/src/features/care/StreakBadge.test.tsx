import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Home } from "../../shared";
import { StreakBadge } from "./StreakBadge";

type Streak = Home["streak"];

const badge = (streak: Partial<Streak> = {}) =>
  renderToStaticMarkup(<StreakBadge streak={{ current: 0, best: 0, today: "both_missing", ended: 0, to_beat: 0, ...streak }} />);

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

  it("shows no record while the current streak is the best one: the days already say it", () => {
    expect(badge({ current: 1, best: 1 })).not.toContain("récord");
    expect(badge({ current: 4, best: 4 })).not.toContain("récord");
  });

  it("keeps the best streak when the current one is over", () => {
    expect(badge({ current: 0, best: 7 })).toContain("récord 7");
  });

  it("invites the couple to start again, not to start, when a streak with a record is over", () => {
    const html = badge({ current: 0, best: 7, today: "you_missing" });

    expect(html).toContain("A por otra racha · récord 7");
    expect(html).not.toContain("Empezad vuestra racha");
  });

  it("says that the streak that broke yesterday is over, and invites the couple to start another", () => {
    const html = badge({ current: 0, best: 9, ended: 7, today: "both_missing" });

    expect(html).toContain("Se acabó la racha de 7 días · ¡a por otra! · récord 9");
    expect(html).not.toContain("A por otra racha");
  });

  it("shows no record for the streak that just ended when it was the best the couple ever had", () => {
    const html = badge({ current: 0, best: 7, ended: 7, to_beat: 7 });

    expect(html).toContain("Se acabó la racha de 7 días · ¡a por otra!");
    expect(html).not.toContain("récord");
  });

  it("shows the record of an ended streak only when it is more than the one that ended", () => {
    expect(badge({ current: 0, best: 8, ended: 7 })).toContain("¡a por otra! · récord 8");
    expect(badge({ current: 0, best: 6, ended: 6 })).not.toContain("récord");
  });

  it("keeps comparing the record with the current streak, not the one that ended, while one is going", () => {
    expect(badge({ current: 2, best: 7, ended: 7, today: "counted" })).toContain("récord 7");
    expect(badge({ current: 7, best: 7, ended: 7, today: "counted" })).not.toContain("récord");
  });

  it("says the day, not the days, for an ended streak of one", () => {
    expect(badge({ current: 0, best: 1, ended: 1 })).toContain("Se acabó la racha de 1 día ·");
  });

  it("does not say the ended streak once the current one is going", () => {
    const html = badge({ current: 1, best: 7, ended: 7, today: "counted" });

    expect(html).toContain("1 día seguido");
    expect(html).not.toContain("Se acabó");
  });

  it("shows the plain invitation, as before, once the break is older than yesterday", () => {
    const html = badge({ current: 0, best: 7, ended: 0 });

    expect(html).toContain("A por otra racha · récord 7");
    expect(html).not.toContain("Se acabó");
  });

  it("has a live region for the moments, empty until one happens", () => {
    expect(badge({ current: 4, best: 4, today: "counted" })).toMatch(/<span[^>]*role="status"[^>]*><\/span>/);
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
    expect(badge({ current: 3, best: 3, today: "both_missing" })).toContain("Hoy os falta cuidar");
  });
});
