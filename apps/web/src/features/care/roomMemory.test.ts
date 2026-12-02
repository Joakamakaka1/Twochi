import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { rememberRoom, roomQuery } from "./roomMemory";

const BRU = "6f1f2a40-0000-4000-8000-000000000001";
const OTHER = "6f1f2a40-0000-4000-8000-000000000002";

// Newer Node versions give tests a real `sessionStorage`, shared by every test of the process: the
// tests of the cache run without one, as in a browser that refuses it, and the ones of the visit
// give their own storage.
beforeEach(() => {
  vi.stubGlobal("sessionStorage", undefined);
});
afterEach(() => {
  vi.unstubAllGlobals();
});

// The room is read as Casa reads it when it mounts: from the cache the app already has.
const opens = (queryClient: QueryClient, petId: string, asleep: boolean) =>
  queryClient.query(roomQuery(petId, asleep));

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

  it("is forgotten with the rest of the cache when someone signs out, where there is no tab storage", async () => {
    const queryClient = new QueryClient();
    rememberRoom(queryClient, BRU, "bathroom");

    queryClient.removeQueries();

    expect(await opens(queryClient, BRU, false)).toBe("kitchen");
  });
});

// TWO-131: the room outlives a reload, kept for the visit in the tab's own storage.
const storageOf = (entries: Record<string, string> = {}) => {
  const kept = new Map(Object.entries(entries));
  return {
    kept,
    getItem: (key: string) => kept.get(key) ?? null,
    setItem: (key: string, value: string) => {
      kept.set(key, value);
    },
  };
};

describe("the room Casa keeps across a reload", () => {
  it("opens in the room it was left in after the page is loaded again, with an empty cache", async () => {
    const storage = storageOf();
    rememberRoom(new QueryClient(), BRU, "living_room", storage);

    const afterReload = new QueryClient();

    expect(await afterReload.query(roomQuery(BRU, false, storage))).toBe("living_room");
  });

  it("keeps the room of each pet apart", async () => {
    const storage = storageOf();
    rememberRoom(new QueryClient(), BRU, "bathroom", storage);

    expect(await new QueryClient().query(roomQuery(OTHER, false, storage))).toBe("kitchen");
  });

  it("opens in the bedroom for a pet that sleeps when nothing was kept", async () => {
    expect(await new QueryClient().query(roomQuery(BRU, true, storageOf()))).toBe("bedroom");
  });

  it("opens in the kept room even if the pet sleeps now: it can be woken from any room", async () => {
    const storage = storageOf();
    rememberRoom(new QueryClient(), BRU, "living_room", storage);

    expect(await new QueryClient().query(roomQuery(BRU, true, storage))).toBe("living_room");
  });

  it("ignores a kept value that is no room", async () => {
    const storage = storageOf();
    rememberRoom(new QueryClient(), BRU, "bathroom", storage);
    for (const key of storage.kept.keys()) storage.kept.set(key, "garage");

    expect(await new QueryClient().query(roomQuery(BRU, false, storage))).toBe("kitchen");
  });

  it("works with no storage at all, or one that refuses: the cache still remembers", async () => {
    const refusing = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("denied");
      },
    };

    for (const storage of [null, refusing]) {
      const queryClient = new QueryClient();
      rememberRoom(queryClient, BRU, "bathroom", storage);

      expect(await queryClient.query(roomQuery(BRU, false, storage))).toBe("bathroom");
    }
  });
});
