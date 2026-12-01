"""The pet's proposals as buttons (ADR 0016, criterion 5)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from twochi_domain.care import CareAction, Rejection
from twochi_domain.ids import UserId
from twochi_domain.pet import Pet
from twochi_domain.turn import ActionKind, ProposedAction

MAX_BUTTONS = 2


class DropReason(StrEnum):
    REFUSED = "refused"
    NO_EFFECT = "no_effect"
    BAD_ITEM = "bad_item"
    DUPLICATE = "duplicate"
    OVER_LIMIT = "over_limit"


@dataclass(frozen=True, slots=True)
class DroppedProposal:
    proposal: ProposedAction
    reason: DropReason
    rejection: Rejection | None = None


@dataclass(frozen=True, slots=True)
class Vetted:
    kept: tuple[ProposedAction, ...]
    dropped: tuple[DroppedProposal, ...]


def care_action_of(kind: ActionKind) -> CareAction:
    raise NotImplementedError


def vet_proposals(
    pet: Pet,
    proposals: Sequence[ProposedAction],
    *,
    actor: UserId,
    now: datetime,
    recent_effective_pets: int,
) -> Vetted:
    raise NotImplementedError
