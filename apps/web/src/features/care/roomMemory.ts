import { queryOptions } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import type { Pet } from "../../shared";
import { asRoom, openingRoom } from "./rooms";
import type { Room } from "./rooms";

// Where Casa was left, kept in two places. The query cache keeps it while the app runs: Casa
// unmounts when the Ficha is open, and the cache outlives it. The tab's session storage keeps
// it for the visit, so reloading the page does not send the pet back to the kitchen, and it
// goes when the tab does: it is a place in the house, not a setting. Each pet has its own.
const roomKey = (petId: Pet["id"]) => ["casa-room", petId] as const;
const storageKey = (petId: Pet["id"]) => `twochi:casa-room:${petId}`;

/** What of the browser's storage Casa needs; `null` where there is none. */
export type RoomStorage = Pick<Storage, "getItem" | "setItem">;

// The session storage, where the browser gives it: it can be missing or refuse (a private
// window, blocked site data), and then Casa remembers through the cache alone.
function visitStorage(): RoomStorage | null {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null;
  }
}

function keptRoom(storage: RoomStorage | null, petId: Pet["id"]): Room | null {
  try {
    return asRoom(storage?.getItem(storageKey(petId)));
  } catch {
    return null;
  }
}

/**
 * The room Casa opens in: the one it was left in (before a reload too), else where a pet that
 * sleeps is or the kitchen. Nothing to fetch: it is never stale or collected, and it is there in
 * the first render.
 */
export function roomQuery(petId: Pet["id"], asleep: boolean, storage: RoomStorage | null = visitStorage()) {
  const opening = (): Room => keptRoom(storage, petId) ?? openingRoom(asleep);
  return queryOptions({
    queryKey: roomKey(petId),
    queryFn: opening,
    // Casa draws the room in its first render: there is nothing to wait for.
    initialData: opening,
    staleTime: Infinity,
    gcTime: Infinity,
  });
}

export function rememberRoom(
  queryClient: QueryClient,
  petId: Pet["id"],
  room: Room,
  storage: RoomStorage | null = visitStorage(),
): void {
  queryClient.setQueryData(roomKey(petId), room);
  try {
    storage?.setItem(storageKey(petId), room);
  } catch {
    // Nowhere to keep it for a reload: the cache still has it for as long as the app runs.
  }
}
