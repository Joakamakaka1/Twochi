import { useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useState } from "react";
import type { MouseEvent, ReactNode } from "react";

import { texts } from "../../shared";
import type { CareAction, CareActionResult, Home, Turn } from "../../shared";
import { bubbleId, bubbleSituation, celebrating, chooseBubble, hintedNeed } from "./bubble";
import { CareDeltas } from "./CareDeltas";
import type { CareFeedback } from "./CareDeltas";
import { Celebration } from "./Celebration";
import { headerChips } from "./headerChips";
import { ACTION_ICONS, ASLEEP_ICON, ROOM_ICONS, SICK_ICON, TALK_ICON } from "./icons";
import { needBars } from "./needBars";
import { NeedRings } from "./NeedRings";
import { PetBubble } from "./PetBubble";
import styles from "./PetHome.module.css";
import { roomBackdrop } from "./roomBackdrop";
import { rememberRoom, roomQuery } from "./roomMemory";
import { roomActions, ROOMS } from "./rooms";
import { StreakBadge } from "./StreakBadge";
import { opensTray } from "./tray";
import type { TrayAction } from "./tray";
import { TraySheet } from "./TraySheet";
import { useCareActions, useNow } from "./useHome";
import { usePetBubble } from "./usePetBubble";
import { usePetStage } from "./usePetStage";
import { usePetTouches } from "./usePetTouches";

const TICK_MS = 1000;

// Three.js comes in its own chunk, after Casa's first paint.
const PetScene = lazy(() => import("../../scene").then((scene) => ({ default: scene.PetScene })));

/** What Casa gives the chat it draws over itself. */
export interface ChatSlotProps {
  petId: string;
  petName: string;
  /** The button that opened the chat: focus goes back to it when it closes. */
  opener: HTMLElement | null;
  /** Each turn of the pet: Casa plays its clip. */
  onTurn: (turn: Turn) => void;
  /** Each care the chat's buttons ran, applied or refused: Casa reacts as to a tap in a room. */
  onCare: (action: CareAction, result: CareActionResult) => void;
  onClose: () => void;
}

/** The chat over Casa, composed in app (a feature never imports another). */
export type ChatSlot = (props: ChatSlotProps) => ReactNode;

// What the stage shows while the 3D chunk loads: the pet's shape, as still as it will stand, in
// the same place, so the figure arriving moves nothing.
function SceneLoading() {
  return (
    <div className={styles.loading}>
      <p className={styles.loadingLabel}>{texts.loading}</p>
      <span className={styles.loadingPet} aria-hidden="true" />
    </div>
  );
}

// Casa with a pet, upright for the phone: its name, mood and needs on top; the room's
// backdrop, the pet and its bubble in the middle; the room's care above the room bar.
export function PetHome({
  pet,
  streak,
  chat,
}: {
  pet: NonNullable<Home["pet"]>;
  streak: Home["streak"];
  chat?: ChatSlot | undefined;
}) {
  // The room Casa was left in, kept across the Ficha (Casa unmounts there), else the one the pet is in.
  const queryClient = useQueryClient();
  const { data: room } = useQuery(roomQuery(pet.id, pet.asleep));
  // Feeding and playing first open a tray to choose what to give; the button that opened
  // it gets the focus back when it goes.
  const [tray, setTray] = useState<{ action: TrayAction; opener: HTMLElement } | null>(null);
  // The chat's sheet, with the button that opened it.
  const [talking, setTalking] = useState<HTMLElement | null>(null);
  const [cared, setCared] = useState<CareFeedback | null>(null);
  const now = useNow(TICK_MS);
  const { attach, react, tickle, perform } = usePetStage(pet);
  const { last, luck, round, firstVisit, saying, hear, hearTickle } = usePetBubble(pet, streak, now.getTime());
  // Each outcome the engine gives plays its reaction and takes the bubble for a while,
  // unless it adds nothing to a giggle in course.
  const onOutcome = useCallback(
    (action: CareAction, result: CareActionResult) => {
      react(action, result);
      setCared({ deltas: result.deltas, at: Date.now() });
      hear(action, result);
    },
    [react, hear],
  );
  const care = useCareActions(pet.id, onOutcome);
  const onTurn = useCallback(
    (turn: Turn) => {
      perform(turn.animation);
    },
    [perform],
  );
  const petByTouch = usePetTouches({ asleep: pet.asleep, tap: care.tap, tickle, hearTickle });
  const actions = roomActions(room, pet.asleep);
  const backdrop = roomBackdrop(room, pet);
  const bars = needBars(pet, now);
  const bubbleState = { pet, bars, now: now.getTime(), round, careFailed: care.failure !== null, firstVisit, saying };
  const bubble = chooseBubble(bubbleState, last, () => luck);
  const healing = celebrating(last, now.getTime());
  const sick = pet.mood === "sick";

  // While a tap is in flight the buttons say so but stay focusable (aria-disabled), so
  // focus can go back to the one that opened the tray; the taps' own lock drops the tap.
  const careButton = (action: CareAction) => (event: MouseEvent<HTMLButtonElement>) => {
    if (care.isPending) return;
    if (opensTray(action)) setTray({ action, opener: event.currentTarget });
    else care.tap(action);
  };

  return (
    <div className={styles.home}>
      <header className={styles.status}>
        <h1 className={styles.name}>{texts.care.caringFor(pet.name)}</h1>
        <p className={styles.chips}>
          {headerChips(pet).map((chip) =>
            chip.kind === "asleep" ? (
              <span key="asleep" className={styles.chip} data-asleep>
                <span aria-hidden="true">{ASLEEP_ICON}</span>
                {/* On a narrow phone the icon says it, and the words stay for a screen reader. */}
                <span className={styles.chipWords}>{texts.care.asleep}</span>
              </span>
            ) : (
              <span key="mood" className={styles.chip} data-mood={chip.mood}>
                {texts.care.moodIs(texts.care.moods[chip.mood])}
              </span>
            ),
          )}
        </p>
        <div className={styles.streak}>
          <StreakBadge streak={streak} />
        </div>
      </header>

      <NeedRings bars={bars} hinted={hintedNeed(bubbleState, last)} />

      <div className={styles.stage} data-chat={chat !== undefined || undefined}>
        {/* Keyed by the picture, so a new room or the light going off fades in. */}
        <img key={backdrop} className={styles.backdrop} src={backdrop} alt="" />
        <div className={styles.scene}>
          <Suspense fallback={<SceneLoading />}>
            <PetScene ref={attach} label={texts.care.petFigure(pet.name)} onTap={petByTouch} sick={sick} />
          </Suspense>
        </div>
        {sick && (
          <span className={styles.sickIcon} aria-hidden="true">
            {SICK_ICON}
          </span>
        )}
        {/* Keyed by the outcome, so healing twice celebrates twice. */}
        {healing && last !== null && <Celebration key={last.at} />}
        <div className={styles.deltas}>
          <CareDeltas care={cared} />
        </div>
        {/* While the chat is open, its answers take the bubble's place, except for what a care
            from its buttons just gave. */}
        {(talking === null || bubbleId(bubbleState, last) !== "state") && <PetBubble text={bubble} id={bubbleId(bubbleState, last)} situation={bubbleSituation(bubbleState, last)} />}
        {/* At the foot of the stage, over the room: a failed tap's text and the way into the chat
            take no room from the rest of Casa, so nothing moves when they come or go. */}
        <div className={styles.dock}>
          {care.failure !== null && (
            <div className={styles.failure}>
              <p role="alert">{care.failure}</p>
              <button type="button" className={styles.retry} onClick={care.retry}>
                {texts.retry}
              </button>
            </div>
          )}
          {chat !== undefined && (
            <button
              type="button"
              className={styles.talk}
              onClick={(event) => {
                setTalking(event.currentTarget);
              }}
            >
              <span aria-hidden="true">{TALK_ICON}</span>
              {/* Where there is no room for the words, the icon says it and they stay for a screen reader. */}
              <span className={styles.talkWords}>{texts.chat.open(pet.name)}</span>
            </button>
          )}
        </div>
      </div>

      <section className={styles.care} aria-label={texts.care.rooms[room]}>
        {actions.map((action) => (
          <button
            key={action}
            type="button"
            className={styles.careButton}
            aria-disabled={care.isPending || undefined}
            onClick={careButton(action)}
          >
            <span className={styles.careIcon} aria-hidden="true">
              {ACTION_ICONS[action]}
            </span>
            {texts.care.actions[action]}
          </button>
        ))}
      </section>

      <nav className={styles.rooms} aria-label={texts.care.roomsTitle}>
        {ROOMS.map((each) => (
          <button
            key={each.room}
            type="button"
            className={styles.room}
            aria-pressed={each.room === room}
            onClick={() => {
              rememberRoom(queryClient, pet.id, each.room);
            }}
          >
            <span className={styles.roomIcon} aria-hidden="true">
              {ROOM_ICONS[each.room]}
            </span>
            {texts.care.rooms[each.room]}
          </button>
        ))}
      </nav>

      {tray !== null && (
        <TraySheet
          action={tray.action}
          discovered={pet.discovered}
          opener={tray.opener}
          onChoose={(item) => {
            care.tap(tray.action, item);
          }}
          onClose={() => {
            setTray(null);
          }}
        />
      )}

      {chat !== undefined &&
        talking !== null &&
        chat({
          petId: pet.id,
          petName: pet.name,
          opener: talking,
          onTurn,
          onCare: onOutcome,
          onClose: () => {
            setTalking(null);
          },
        })}
    </div>
  );
}
