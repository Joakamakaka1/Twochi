import { queryOptions } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import type { Pet } from "../../shared";
import { openingRoom } from "./rooms";
import type { Room } from "./rooms";

// Where Casa was left, kept in the query cache: Casa unmounts when the Ficha is open, and
// the cache outlives it. Signing out clears the cache (gateQuery), so the next person
// opens in the room a pet starts in, and each pet has its own.
const roomKey = (petId: Pet["id"]) => ["casa-room", petId] as const;

/**
 * The room Casa opens in: the one it was left in, else where a pet that sleeps is or the
 * kitchen. Nothing to fetch: it is never stale or collected, and it is there in the first render.
 */
export function roomQuery(petId: Pet["id"], asleep: boolean) {
  return queryOptions({
    queryKey: roomKey(petId),
    queryFn: (): Room => openingRoom(asleep),
    // Casa draws the room in its first render: there is nothing to wait for.
    initialData: (): Room => openingRoom(asleep),
    staleTime: Infinity,
    gcTime: Infinity,
  });
}

export function rememberRoom(queryClient: QueryClient, petId: Pet["id"], room: Room): void {
  queryClient.setQueryData(roomKey(petId), room);
}
