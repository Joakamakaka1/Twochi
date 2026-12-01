import { useMemo, useState } from "react";

import { isAuthFailure } from "../../shared";
import { outcomePhrase, proposalId, proposalTaps } from "./proposals";
import type { Proposal, SendCare } from "./proposals";

/**
 * What a button shows after a tap: waiting for the engine, failed (tap again, same key), or
 * answered with what the pet says. No entry, or idle: not tapped.
 */
export type Tapped = { state: "idle" } | { state: "pending" } | { state: "failed" } | { state: "answered"; said: string };

const IDLE: Tapped = { state: "idle" };

/**
 * The taps on one turn's buttons: how each stands, whether a care is in flight (the others
 * wait for its answer, as in Casa) and how to tap one.
 */
export function useProposalTaps(send: SendCare) {
  const taps = useMemo(() => proposalTaps(send), [send]);
  const [tapped, setTapped] = useState<Readonly<Record<string, Tapped>>>({});
  const mark = (id: string, to: Tapped) => {
    setTapped((now) => ({ ...now, [id]: to }));
  };
  const busy = Object.values(tapped).some((each) => each.state === "pending");

  const tap = (proposal: Proposal) => {
    const flight = taps.tap(proposal);
    // Another tap is in flight, perhaps in this same task, before a render disables the buttons.
    if (flight === undefined) return;
    const id = proposalId(proposal);
    mark(id, { state: "pending" });
    flight.then(
      (result) => {
        mark(id, { state: "answered", said: outcomePhrase(result, proposal, Math.random) });
      },
      (error: unknown) => {
        // After an auth failure the gate takes over: nothing to say here.
        mark(id, isAuthFailure(error) ? IDLE : { state: "failed" });
      },
    );
  };

  return { tapped, busy, tap };
}
