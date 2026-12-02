import { texts } from "../../shared";
import type { CareAction, CareActionResult } from "../../shared";
import styles from "./ProposalButtons.module.css";
import { proposalDone, proposalId, proposalLabel } from "./proposals";
import type { Offer, SendCare } from "./proposals";
import { useProposalTaps } from "./useProposalTaps";

/**
 * The pet's proposed actions as buttons under its answer (ADR 0016): a tap runs the care
 * route Casa's buttons use, under a key of its own, and Casa's pet reacts and says how it
 * went (`onCare`). The turn applied nothing: the engine decides on the tap, and it may
 * refuse what it would have accepted when the buttons came. One already done, as the history
 * says when the chat is opened again, reads «hecho», as after its tap.
 */
export function ProposalButtons({
  proposals,
  send,
  onCare,
}: {
  proposals: readonly Offer[];
  send: SendCare;
  onCare: (action: CareAction, result: CareActionResult) => void;
}) {
  const { tapped, busy, tap } = useProposalTaps(send, onCare);

  if (proposals.length === 0) return null;
  return (
    <ul className={styles.proposals}>
      {proposals.map((proposal) => {
        const id = proposalId(proposal);
        const now = tapped[id];
        if (now?.state === "answered" || proposal.done === true) {
          const refused = now?.state === "answered" && !now.applied;
          return (
            <li key={id} className={styles.said} role="status">
              {refused
                ? texts.chat.proposals.refused(proposalLabel(proposal))
                : proposalDone(proposalLabel(proposal), now?.state === "answered" ? now.raises : [])}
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
                {now.text}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
