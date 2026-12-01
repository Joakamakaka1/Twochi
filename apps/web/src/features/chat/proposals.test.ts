import { describe, expect, it } from "vitest";

import { ApiError, phrases } from "../../shared";
import type { CareActionResult } from "../../shared";
import { outcomePhrase, proposalId, proposalLabel, proposalTaps } from "./proposals";
import type { Proposal, ProposalTap } from "./proposals";

const tortilla: Proposal = { action: "feed", item_key: "tortilla" };
const ball: Proposal = { action: "play", item_key: "ball" };
const sleep: Proposal = { action: "sleep", item_key: null };

const result = (over: Partial<CareActionResult>): CareActionResult =>
  ({
    applied: true,
    rejection: null,
    deltas: { hunger: 30 },
    reaction: null,
    sickness: null,
    pet: {},
    ...over,
  }) as CareActionResult;

// A care route that answers each tap from a script and keeps what it was sent.
function route(...answers: (CareActionResult | Error)[]) {
  const sent: ProposalTap[] = [];
  const send = (tap: ProposalTap) => {
    sent.push(tap);
    const answer = answers.shift() ?? result({});
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
  };
  return { sent, send };
}

describe("a proposed action as a button", () => {
  it("is named as the pet asks for it, with the item in lower case", () => {
    expect(proposalLabel(tortilla)).toBe("Darle tortilla");
    expect(proposalLabel(ball)).toBe("Jugar: pelota");
    expect(proposalLabel(sleep)).toBe("A dormir");
    expect(proposalLabel({ action: "bathe", item_key: null })).toBe("Bañarle");
    expect(proposalLabel({ action: "pet", item_key: null })).toBe("Acariciarle");
    expect(proposalLabel({ action: "wake", item_key: null })).toBe("Despertarle");
  });

  it("is told apart by its action and its item", () => {
    expect(proposalId(tortilla)).not.toBe(proposalId({ action: "feed", item_key: "pizza" }));
    expect(proposalId(sleep)).toBe(proposalId({ action: "sleep", item_key: null }));
  });
});

describe("tapping a proposed action", () => {
  it("sends the care route's body with a key that fits the API", async () => {
    const { sent, send } = route();

    await proposalTaps(send).tap(tortilla);

    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ action: "feed", item_key: "tortilla" });
    expect(sent[0]?.idempotency_key).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
  });

  it("sends no item for an action that takes none", async () => {
    const { sent, send } = route();

    await proposalTaps(send).tap(sleep);

    expect(sent[0]).not.toHaveProperty("item_key");
  });

  it("gives the engine's answer back, applied or refused", async () => {
    const refused = result({ applied: false, rejection: "asleep", deltas: {} });
    const { send } = route(refused);

    await expect(proposalTaps(send).tap(tortilla)).resolves.toBe(refused);
  });

  it("reuses its key when the tap failed and is tapped again", async () => {
    const { sent, send } = route(new ApiError(503), result({}));
    const taps = proposalTaps(send);

    await expect(taps.tap(tortilla)).rejects.toBeInstanceOf(ApiError);
    await taps.tap(tortilla);

    expect(sent).toHaveLength(2);
    expect(sent[1]?.idempotency_key).toBe(sent[0]?.idempotency_key);
  });

  it("takes a fresh key once the engine has answered", async () => {
    const { sent, send } = route();
    const taps = proposalTaps(send);

    await taps.tap(tortilla);
    await taps.tap(tortilla);

    expect(sent[1]?.idempotency_key).not.toBe(sent[0]?.idempotency_key);
  });

  it("sends nothing for a second tap while the first is in flight", async () => {
    const { sent, send } = route();
    const taps = proposalTaps(send);

    const first = taps.tap(tortilla);

    expect(taps.tap(tortilla)).toBeUndefined();
    expect(taps.tap(sleep)).toBeUndefined();
    await first;
    expect(sent).toHaveLength(1);
  });
});

describe("what the pet says after a tap", () => {
  const first = () => 0;

  it("says why it did not, in the words the room uses", () => {
    const refused = result({ applied: false, rejection: "too_tired", deltas: {} });

    expect(outcomePhrase(refused, ball, first)).toBe(phrases.rejections.too_tired[0]);
  });

  it("says how it took what it was given, by its affinity", () => {
    const loved = result({ reaction: { item_key: "tortilla", affinity: 2 } });

    expect(outcomePhrase(loved, tortilla, first)).toBe(phrases.reactions.food[2][0]("Tortilla"));
  });

  it("takes an activity's reaction from the activities", () => {
    const hated = result({ reaction: { item_key: "ball", affinity: -2 }, deltas: { fun: 5 } });

    expect(outcomePhrase(hated, ball, first)).toBe(phrases.reactions.activity[-2][0]("Pelota"));
  });

  it("says a plain thanks for an action without an item", () => {
    expect(outcomePhrase(result({ deltas: {} }), { action: "pet", item_key: null }, first)).toBe(phrases.applied.pet[0]);
  });

  it("says going to bed and waking up by the time of day", () => {
    const done = result({ deltas: {} });

    expect(outcomePhrase(done, sleep, first, new Date(2026, 11, 1, 23))).toBe(phrases.slept.night[0]);
    expect(outcomePhrase(done, { action: "wake", item_key: null }, first, new Date(2026, 11, 1, 8))).toBe(
      phrases.woke.morning[0],
    );
  });
});
