import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { rememberRoom, roomQuery } from "./roomMemory";

const BRU = "6f1f2a40-0000-4000-8000-000000000001";
const OTHER = "6f1f2a40-0000-4000-8000-000000000002";

// The room is read the way Casa reads it when it mounts: from the cache the app already has.
const opens = (queryClient: QueryClient, petId: string, asleep: boolean) =>
  queryClient.ensureQueryData(roomQuery(petId, asleep));

describe("the room Casa remembers", () => {
  it("opens in the kitchen the first time, and in the bedroom if the pet sleeps", async () => {
    const queryClient = new QueryClient();

    expect(await opens(queryClient, BRU, false)).toBe("kitchen");
    expect(await opens(new QueryClient(), BRU, true)).toBe("bedroom");
  });

  it("opens in the room it was left in when Casa comes back, as from the Ficha", async () => {
    const queryClient = new QueryClient();
    await opens(queryClient, BRU, false);

    rememberRoom(queryClient, BRU, "bathroom");

    expect(await opens(queryClient, BRU, false)).toBe("bathroom");
  });

  it("keeps the room it was left in even if the pet fell asleep meanwhile", async () => {
    const queryClient = new QueryClient();
    rememberRoom(queryClient, BRU, "living_room");

    expect(await opens(queryClient, BRU, true)).toBe("living_room");
  });

  it("does not hand one pet's room to another", async () => {
    const queryClient = new QueryClient();
    rememberRoom(queryClient, BRU, "bathroom");

    expect(await opens(queryClient, OTHER, false)).toBe("kitchen");
  });

  it("is forgotten with the rest of the cache when someone signs out", async () => {
    const queryClient = new QueryClient();
    rememberRoom(queryClient, BRU, "bathroom");

    queryClient.removeQueries();

    expect(await opens(queryClient, BRU, false)).toBe("kitchen");
  });
});
