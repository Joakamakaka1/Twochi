import { useMemo, useState } from "react";

import { isAuthFailure, texts } from "../../shared";
import styles from "./ProposalButtons.module.css";
import { outcomePhrase, proposalId, proposalLabel, proposalTaps } from "./proposals";
import type { Proposal, SendCare } from "./proposals";

// What a button shows after a tap: waiting for the engine, failed (tap again, same key), or
// answered with what the pet says. No entry, or idle: not tapped.
type Tapped = { state: "idle" } | { state: "pending" } | { state: "failed" } | { state: "answered"; said: string };

const IDLE: Tapped = { state: "idle" };

/**
 * The pet's proposed actions as buttons under its answer (ADR 0016): a tap runs the care
 * route Casa's buttons use, under a key of its own, and the pet says how it went. The
 * turn applied nothing: the engine decides on the tap, and it may refuse what it would
 * have accepted when the buttons came.
 */
export function ProposalButtons({ proposals, send }: { proposals: readonly Proposal[]; send: SendCare }) {
  const taps = useMemo(() => proposalTaps(send), [send]);
  const [tapped, setTapped] = useState<Readonly<Record<string, Tapped>>>({});
  const mark = (id: string, to: Tapped) => {
    setTapped((now) => ({ ...now, [id]: to }));
  };
  // One care at a time, as in Casa: the others wait for the answer.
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

  if (proposals.length === 0) return null;
  return (
    <ul className={styles.proposals}>
      {proposals.map((proposal) => {
        const id = proposalId(proposal);
        const now = tapped[id];
        if (now?.state === "answered") {
          return (
            <li key={id} className={styles.said} role="status">
              {now.said}
            </li>
          );
        }
        return (
          <li key={id} className={styles.proposal}>
            <button
              type="button"
              className={styles.button}
              aria-disabled={busy || undefined}
              onClick={() => {
                if (!busy) tap(proposal);
              }}
            >
              {proposalLabel(proposal)}
            </button>
            {now?.state === "failed" && (
              <span className={styles.failure} role="alert">
                {texts.failure}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
