"""The pet's proposals as buttons (GLOSSARY.md, «Acción propuesta»; ADR 0016).

The pet asks, the caretaker taps, and the care route decides as always. This module
only says, in dry and with the pet as it is, which proposals deserve a button: the
engine asks itself whether it would accept each one and writes nothing.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from twochi_domain.care import Applied, CareAction, Rejection, apply_care, check_item
from twochi_domain.catalog import Affinity, InvalidItemError, ItemKey
from twochi_domain.ids import UserId
from twochi_domain.needs import Need
from twochi_domain.pet import Pet
from twochi_domain.turn import ActionKind, ProposedAction

# Past two buttons the answer is a menu, not a request (criterion 5).
MAX_BUTTONS = 2
# A need that would rise by less than this rounds to no rise on screen: the pet says it
# is full. Needs fall all the time, so a need just filled reads a hair under 100.
MIN_RISE = 0.5

_CARE_OF: Mapping[ActionKind, CareAction] = {
    ActionKind.ASK_FOOD: CareAction.FEED,
    ActionKind.ASK_PLAY: CareAction.PLAY,
    ActionKind.ASK_SLEEP: CareAction.SLEEP,
    ActionKind.ASK_WAKE: CareAction.WAKE,
    ActionKind.ASK_BATH: CareAction.BATHE,
    ActionKind.ASK_PET: CareAction.PET,
}

# The need each of these actions is for. Sleeping and waking change the pet's state,
# which is something whenever the engine accepts them.
_RAISES: Mapping[CareAction, Need] = {
    CareAction.FEED: Need.HUNGER,
    CareAction.PLAY: Need.FUN,
    CareAction.PET: Need.AFFECTION,
    CareAction.BATHE: Need.HYGIENE,
}


class DropReason(StrEnum):
    """Why a proposal is no button; the message keeps it."""

    # The engine would refuse it with the pet as it is now.
    REFUSED = "refused"
    # The engine accepts it but nothing would rise: its need is full, or the hour's
    # pettings are spent. The engine does accept caring for a full need (TWO-113); a
    # button that changes nothing is not offered.
    NO_EFFECT = "no_effect"
    # The item is missing, of the other kind, or given to an action that takes none.
    BAD_ITEM = "bad_item"
    # Already a button, or already dropped as one.
    DUPLICATE = "duplicate"
    # More than MAX_BUTTONS proposals would be accepted.
    OVER_LIMIT = "over_limit"


@dataclass(frozen=True, slots=True)
class DroppedProposal:
    """A proposal that is no button, and why; `rejection` is the engine's reason when it
    would have refused it."""

    proposal: ProposedAction
    reason: DropReason
    rejection: Rejection | None = None


@dataclass(frozen=True, slots=True)
class Vetted:
    """The buttons and what was dropped, each in the order the pet asked."""

    kept: tuple[ProposedAction, ...]
    dropped: tuple[DroppedProposal, ...]


def care_action_of(kind: ActionKind) -> CareAction:
    """The care action a proposal of this kind is a button for."""
    return _CARE_OF[kind]


def vet_proposals(
    pet: Pet,
    proposals: Sequence[ProposedAction],
    *,
    actor: UserId,
    now: datetime,
    recent_effective_pets: int,
) -> Vetted:
    """Keep the first `MAX_BUTTONS` distinct proposals the engine would accept at `now`
    and that would change something; drop the rest, each with its reason (criterion 5).

    Each one is decided on its own against the pet as it is: none is applied, so the
    first never changes the state the second is judged on. `actor` is the caretaker the
    buttons are for, and `recent_effective_pets` the pettings with effect of the last
    hour, as the care route counts them.
    """
    kept: list[ProposedAction] = []
    dropped: list[DroppedProposal] = []
    seen: set[ProposedAction] = set()
    for proposal in proposals:
        if proposal in seen:
            dropped.append(DroppedProposal(proposal, DropReason.DUPLICATE))
            continue
        seen.add(proposal)
        verdict = _verdict(
            pet, proposal, actor=actor, now=now, recent=recent_effective_pets
        )
        if verdict is None and len(kept) == MAX_BUTTONS:
            dropped.append(DroppedProposal(proposal, DropReason.OVER_LIMIT))
        elif verdict is None:
            kept.append(proposal)
        else:
            dropped.append(verdict)
    return Vetted(kept=tuple(kept), dropped=tuple(dropped))


def _verdict(
    pet: Pet, proposal: ProposedAction, *, actor: UserId, now: datetime, recent: int
) -> DroppedProposal | None:
    # None when the proposal would be a button; else why not.
    action = care_action_of(proposal.kind)
    try:
        check_item(action, proposal.item)
    except InvalidItemError:
        return DroppedProposal(proposal, DropReason.BAD_ITEM)
    # Neutral: what a food or an activity adds is positive for every affinity, so the
    # taste never decides whether a need would rise.
    outcome = apply_care(
        pet,
        action,
        item=proposal.item,
        affinity=Affinity.NEUTRAL,
        actor=actor,
        now=now,
        recent_effective_pets=recent,
    )
    if not isinstance(outcome, Applied):
        return DroppedProposal(proposal, DropReason.REFUSED, outcome.reason)
    raised = _RAISES.get(action)
    if raised is not None and outcome.deltas.get(raised, 0.0) < MIN_RISE:
        return DroppedProposal(proposal, DropReason.NO_EFFECT)
    return None


@dataclass(frozen=True, slots=True)
class OfferedAction:
    """A button the pet's last answer offered, as the chat shows it when it is read
    again: `done` when the caretaker already gave that care, so it reads «hecho»."""

    proposal: ProposedAction
    done: bool = False


def reopened_buttons(
    pet: Pet,
    offered: Sequence[ProposedAction],
    cared: Collection[tuple[CareAction, ItemKey | None]],
    *,
    actor: UserId,
    now: datetime,
    recent_effective_pets: int,
) -> tuple[OfferedAction, ...]:
    """The buttons of the pet's last answer that the chat still shows, in the order
    the pet asked (TWO-125).

    `offered` are the buttons stored with the answer and `cared` the care the caretaker
    has given since, each as its action and its item. A button whose care was given
    stays, as done, however the pet is now: the need it filled may be full. Any other
    stays only while it makes sense now: the same dry run as when it was first offered
    (criterion 5), against the pet as it is at `now`.
    """
    unused = [p for p in offered if (care_action_of(p.kind), p.item) not in cared]
    still = set(
        vet_proposals(
            pet,
            unused,
            actor=actor,
            now=now,
            recent_effective_pets=recent_effective_pets,
        ).kept
    )
    shown: list[OfferedAction] = []
    for proposal in offered:
        if (care_action_of(proposal.kind), proposal.item) in cared:
            shown.append(OfferedAction(proposal, done=True))
        elif proposal in still:
            shown.append(OfferedAction(proposal))
    return tuple(shown)
