import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { texts } from "../../shared";
import { StreakBadge } from "./StreakBadge";

const badge = (current: number) => renderToStaticMarkup(<StreakBadge streak={{ current }} />);

describe("StreakBadge", () => {
  it("shows the days in a row the couple has cared", () => {
    expect(badge(12)).toContain("12 días seguidos");
  });

  it("says the day, not the days, for a streak of one", () => {
    expect(badge(1)).toContain("1 día seguido");
  });

  it("invites the couple to start when there is no streak", () => {
    const html = badge(0);

    expect(html).toContain(texts.care.streakStart);
    expect(html).not.toContain("0 días");
  });
});
