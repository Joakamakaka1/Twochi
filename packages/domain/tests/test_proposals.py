"""The pet's proposals as buttons (ADR 0016, criterion 5): each kind becomes a care
action, and the engine says in dry which ones the caretaker would be offered."""

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

from hypothesis import given
from hypothesis import strategies as st

from twochi_domain.care import Applied, CareAction, apply_care
from twochi_domain.catalog import CATALOG, ActivityKey, Affinity, FoodKey, ItemKey
from twochi_domain.ids import CoupleId, PetId, UserId
from twochi_domain.needs import Need, NeedState
from twochi_domain.pet import Pet
from twochi_domain.proposals import (
    MAX_BUTTONS,
    MIN_RISE,
    DropReason,
    care_action_of,
    vet_proposals,
)
from twochi_domain.turn import ActionKind, ProposedAction

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ALICE = UserId(UUID("00000000-0000-4000-8000-00000000000a"))
BRUNO = UserId(UUID("00000000-0000-4000-8000-00000000000b"))
EMPTY: Mapping[Need, float] = {}


def pet(values: Mapping[Need, float] = EMPTY, *, asleep: bool = False) -> Pet:
    """A pet Alice's and Bruno cares for; every need at 50 unless given."""
    return Pet(
        id=PetId(UUID("00000000-0000-4000-8000-0000000000f1")),
        couple_id=CoupleId(UUID("00000000-0000-4000-8000-0000000000c1")),
        represents_user_id=ALICE,
        caretaker_user_id=BRUNO,
        name="Ali",
        model_key="ali",
        needs={
            need: NeedState(value=values.get(need, 50), updated_at=T0) for need in Need
        },
        asleep=asleep,
        sick_since=None,
    )


def vet(
    subject: Pet,
    *proposals: ProposedAction,
    actor: UserId = BRUNO,
    recent_effective_pets: int = 0,
):
    return vet_proposals(
        subject,
        proposals,
        actor=actor,
        now=T0,
        recent_effective_pets=recent_effective_pets,
    )


def ask(kind: ActionKind, item: ItemKey | None = None) -> ProposedAction:
    return ProposedAction(kind, item)


TORTILLA = ask(ActionKind.ASK_FOOD, FoodKey.TORTILLA)
BALL = ask(ActionKind.ASK_PLAY, ActivityKey.BALL)
SLEEP = ask(ActionKind.ASK_SLEEP)
WAKE = ask(ActionKind.ASK_WAKE)
BATH = ask(ActionKind.ASK_BATH)
PET = ask(ActionKind.ASK_PET)


def test_each_kind_of_proposal_is_a_care_action() -> None:
    assert {kind: care_action_of(kind) for kind in ActionKind} == {
        ActionKind.ASK_FOOD: CareAction.FEED,
        ActionKind.ASK_PLAY: CareAction.PLAY,
        ActionKind.ASK_SLEEP: CareAction.SLEEP,
        ActionKind.ASK_WAKE: CareAction.WAKE,
        ActionKind.ASK_BATH: CareAction.BATHE,
        ActionKind.ASK_PET: CareAction.PET,
    }


def test_a_proposal_the_engine_would_accept_is_a_button() -> None:
    vetted = vet(pet({Need.HUNGER: 40}), TORTILLA)

    assert vetted.kept == (TORTILLA,)
    assert vetted.dropped == ()


def test_a_sleeping_pet_is_only_offered_to_wake() -> None:
    vetted = vet(pet(asleep=True), TORTILLA, BALL, SLEEP, WAKE)

    assert vetted.kept == (WAKE,)
    assert [(d.proposal, d.reason) for d in vetted.dropped] == [
        (TORTILLA, DropReason.REFUSED),
        (BALL, DropReason.REFUSED),
        (SLEEP, DropReason.REFUSED),
    ]


def test_an_awake_pet_is_not_offered_to_wake() -> None:
    assert vet(pet(), WAKE).kept == ()


def test_a_pet_too_tired_to_play_is_not_offered_a_game() -> None:
    vetted = vet(pet({Need.ENERGY: 5}), BALL)

    assert vetted.kept == ()
    assert [d.reason for d in vetted.dropped] == [DropReason.REFUSED]


def test_another_person_than_the_caretaker_is_offered_nothing() -> None:
    assert vet(pet(), TORTILLA, SLEEP, actor=ALICE).kept == ()


def test_a_need_already_full_makes_the_proposal_no_button() -> None:
    # The engine accepts caring for a full need, but nothing would rise: a button that
    # changes nothing is not offered.
    vetted = vet(pet({Need.HUNGER: 100, Need.HYGIENE: 100, Need.FUN: 100}), TORTILLA)
    assert (vetted.kept, [d.reason for d in vetted.dropped]) == (
        (),
        [DropReason.NO_EFFECT],
    )
    assert vet(pet({Need.HYGIENE: 100}), BATH).kept == ()
    assert vet(pet({Need.FUN: 100}), BALL).kept == ()
    assert vet(pet({Need.AFFECTION: 100}), PET).kept == ()


def test_a_need_that_would_rise_by_less_than_a_point_is_taken_as_full() -> None:
    # Needs fall all the time, so one just filled reads a hair under 100: the room says
    # «lleno» and the chat offers no button.
    assert vet(pet({Need.HUNGER: 99.7}), TORTILLA).kept == ()
    assert vet(pet({Need.HUNGER: 99.4}), TORTILLA).kept == (TORTILLA,)


def test_a_petting_past_the_hourly_limit_is_no_button() -> None:
    assert vet(pet(), PET, recent_effective_pets=3).kept == ()
    assert vet(pet(), PET, recent_effective_pets=2).kept == (PET,)


def test_an_item_of_the_other_kind_or_none_is_dropped_whatever_the_state() -> None:
    wrong = (
        ask(ActionKind.ASK_FOOD, ActivityKey.BALL),
        ask(ActionKind.ASK_PLAY, FoodKey.PIZZA),
        ask(ActionKind.ASK_FOOD),
        ask(ActionKind.ASK_PLAY),
        ask(ActionKind.ASK_SLEEP, FoodKey.PIZZA),
        ask(ActionKind.ASK_BATH, ActivityKey.DANCE),
    )

    vetted = vet(pet(), *wrong)

    assert vetted.kept == ()
    assert [(d.proposal, d.reason) for d in vetted.dropped] == [
        (proposal, DropReason.BAD_ITEM) for proposal in wrong
    ]


def test_at_most_two_buttons_in_the_order_the_pet_asked() -> None:
    vetted = vet(pet({Need.HUNGER: 20}), BATH, TORTILLA, BALL)

    assert vetted.kept == (BATH, TORTILLA)
    assert [(d.proposal, d.reason) for d in vetted.dropped] == [
        (BALL, DropReason.OVER_LIMIT)
    ]


def test_a_refused_proposal_does_not_take_a_buttons_place() -> None:
    vetted = vet(pet({Need.ENERGY: 5}), BALL, TORTILLA, BATH, PET)

    assert vetted.kept == (TORTILLA, BATH)
    assert [d.reason for d in vetted.dropped] == [
        DropReason.REFUSED,
        DropReason.OVER_LIMIT,
    ]


def test_the_same_button_is_not_offered_twice() -> None:
    vetted = vet(pet({Need.HUNGER: 20}), TORTILLA, TORTILLA, SLEEP)

    assert vetted.kept == (TORTILLA, SLEEP)
    assert [(d.proposal, d.reason) for d in vetted.dropped] == [
        (TORTILLA, DropReason.DUPLICATE)
    ]


def test_a_refusal_says_which_rule_refused_it() -> None:
    vetted = vet(pet(asleep=True), TORTILLA)

    assert [d.rejection for d in vetted.dropped] == ["asleep"]


kinds = st.sampled_from(ActionKind)
items = st.sampled_from([None, *CATALOG])
proposals = st.builds(ProposedAction, kinds, items)
levels = st.floats(min_value=0, max_value=100)


def a_pet(values: list[float], asleep: bool) -> Pet:
    return pet(dict(zip(Need, values, strict=True)), asleep=asleep)


pets = st.builds(
    a_pet, st.lists(levels, min_size=len(Need), max_size=len(Need)), st.booleans()
)


def would_help(subject: Pet, proposal: ProposedAction, recent: int) -> bool:
    """The oracle: apply the care for real and see whether the pet ends up different.
    A proposal with an item of the wrong kind is not a care action at all."""
    action = care_action_of(proposal.kind)
    expected = {CareAction.FEED: FoodKey, CareAction.PLAY: ActivityKey}.get(action)
    if (expected is None) != (proposal.item is None) or (
        expected is not None and not isinstance(proposal.item, expected)
    ):
        return False
    outcome = apply_care(
        subject,
        action,
        item=proposal.item,
        affinity=Affinity.NEUTRAL,
        actor=BRUNO,
        now=T0,
        recent_effective_pets=recent,
    )
    if not isinstance(outcome, Applied):
        return False
    before = {need: state.value for need, state in subject.needs.items()}
    after = {need: state.value for need, state in outcome.pet.needs.items()}
    return outcome.pet.asleep != subject.asleep or any(
        after[need] - before[need] >= MIN_RISE for need in Need
    )


@given(
    subject=pets,
    asked=st.lists(proposals, max_size=8),
    recent=st.integers(min_value=0, max_value=5),
)
def test_the_buttons_are_the_first_two_distinct_proposals_that_would_help(
    subject: Pet, asked: list[ProposedAction], recent: int
) -> None:
    vetted = vet_proposals(
        subject, asked, actor=BRUNO, now=T0, recent_effective_pets=recent
    )

    helpful = [p for p in dict.fromkeys(asked) if would_help(subject, p, recent)]
    assert len(vetted.kept) <= MAX_BUTTONS
    assert list(vetted.kept) == helpful[:MAX_BUTTONS]
    # Everything asked is either a button or on the record of what was dropped.
    assert sorted(map(repr, asked)) == sorted(
        map(repr, [*vetted.kept, *(d.proposal for d in vetted.dropped)])
    )
