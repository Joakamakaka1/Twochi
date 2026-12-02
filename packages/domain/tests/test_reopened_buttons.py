"""Which of the buttons the pet's last answer offered are still shown when the chat is
read again (TWO-125, ADR 0016 and 0029): those the engine would still accept, and those
the caretaker already tapped, marked as done."""

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

from twochi_domain.care import CareAction
from twochi_domain.catalog import ActivityKey, FoodKey
from twochi_domain.ids import CoupleId, PetId, UserId
from twochi_domain.needs import Need, NeedState
from twochi_domain.pet import Pet
from twochi_domain.proposals import OfferedAction, reopened_buttons
from twochi_domain.turn import ActionKind, ProposedAction

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
ALICE = UserId(UUID("00000000-0000-4000-8000-00000000000a"))
BRUNO = UserId(UUID("00000000-0000-4000-8000-00000000000b"))
EMPTY: Mapping[Need, float] = {}

TORTILLA = ProposedAction(ActionKind.ASK_FOOD, FoodKey.TORTILLA)
PIZZA = ProposedAction(ActionKind.ASK_FOOD, FoodKey.PIZZA)
BALL = ProposedAction(ActionKind.ASK_PLAY, ActivityKey.BALL)
WAKE = ProposedAction(ActionKind.ASK_WAKE)


def pet(values: Mapping[Need, float] = EMPTY, *, asleep: bool = False) -> Pet:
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


def reopen(
    subject: Pet,
    *offered: ProposedAction,
    cared: frozenset[tuple[CareAction, FoodKey | ActivityKey | None]] = frozenset(),
    recent_effective_pets: int = 0,
) -> tuple[OfferedAction, ...]:
    return reopened_buttons(
        subject,
        offered,
        cared,
        actor=BRUNO,
        now=T0,
        recent_effective_pets=recent_effective_pets,
    )


def test_buttons_nobody_tapped_stay_while_the_engine_would_accept_them() -> None:
    assert reopen(pet({Need.HUNGER: 30}), TORTILLA, BALL) == (
        OfferedAction(TORTILLA),
        OfferedAction(BALL),
    )


def test_a_button_the_engine_would_now_refuse_is_gone() -> None:
    # The pet fell asleep after it asked: only waking it still makes sense.
    assert reopen(pet(asleep=True), TORTILLA, WAKE) == (OfferedAction(WAKE),)


def test_a_button_whose_need_is_now_full_is_gone() -> None:
    assert reopen(pet({Need.HUNGER: 100}), TORTILLA, BALL) == (OfferedAction(BALL),)


def test_a_button_already_tapped_stays_as_done_though_its_need_is_full() -> None:
    # Feeding raised the hunger: the engine would now say «nothing would rise», but the
    # caretaker did tap it, and the chat says so.
    assert reopen(
        pet({Need.HUNGER: 100}),
        TORTILLA,
        BALL,
        cared=frozenset({(CareAction.FEED, FoodKey.TORTILLA)}),
    ) == (OfferedAction(TORTILLA, done=True), OfferedAction(BALL))


def test_the_buttons_keep_the_order_the_pet_asked_in() -> None:
    cared = frozenset({(CareAction.PLAY, ActivityKey.BALL)})

    assert reopen(pet(), TORTILLA, BALL, cared=cared) == (
        OfferedAction(TORTILLA),
        OfferedAction(BALL, done=True),
    )


def test_caring_with_another_item_does_not_do_the_button() -> None:
    cared = frozenset({(CareAction.FEED, FoodKey.PIZZA)})

    assert reopen(pet(), TORTILLA, cared=cared) == (OfferedAction(TORTILLA),)
    assert reopen(pet(), PIZZA, cared=cared) == (OfferedAction(PIZZA, done=True),)


def test_a_button_tapped_but_asleep_now_is_still_done() -> None:
    assert reopen(
        pet(asleep=True),
        TORTILLA,
        cared=frozenset({(CareAction.FEED, FoodKey.TORTILLA)}),
    ) == (OfferedAction(TORTILLA, done=True),)


def test_a_pet_with_no_buttons_offers_none() -> None:
    assert reopen(pet()) == ()
