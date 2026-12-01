import { useMemo, useState } from "react";

import { isAuthFailure } from "../../shared";
import type { CareAction, CareActionResult } from "../../shared";
import { proposalId, proposalTaps } from "./proposals";
import type { Proposal, SendCare } from "./proposals";

/**
 * What a button shows after a tap: waiting for the engine, failed (tap again, same key), or
 * answered, applied or refused. No entry, or idle: not tapped.
 */
export type Tapped = { state: "idle" } | { state: "pending" } | { state: "failed" } | { state: "answered"; applied: boolean };

const IDLE: Tapped = { state: "idle" };

/**
 * The taps on one turn's buttons: how each stands, whether a care is in flight (the others
 * wait for its answer, as in Casa) and how to tap one. `onCare` hears each answer the engine
 * gives, for Casa to react to it.
 */
export function useProposalTaps(send: SendCare, onCare: (action: CareAction, result: CareActionResult) => void) {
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
        onCare(proposal.action, result);
        mark(id, { state: "answered", applied: result.applied });
      },
      (error: unknown) => {
        // After an auth failure the gate takes over: nothing to say here.
        mark(id, isAuthFailure(error) ? IDLE : { state: "failed" });
      },
    );
  };

  return { tapped, busy, tap };
}
