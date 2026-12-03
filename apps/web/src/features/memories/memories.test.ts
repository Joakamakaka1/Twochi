import { MutationObserver, QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { ApiError, AUTH_HEADER, createApi, NetworkError, SCREENS, pathFor, screenAt, titleFor } from "../../shared";
import type { Memories, Memory } from "../../shared";
import {
  forgetMutation,
  forgottenNotice,
  MEMORIES_KEY,
  readMemories,
  rowsOfMine,
  rowsSharedWithMyPet,
  sendForgetting,
  sendVisibility,
  visibilityMutation,
  visibilityNotice,
  withMemory,
  withoutMemory,
  writeFailure,
} from "./memories";

const FIRST = "00000000-0000-4000-8000-000000000a01";
const SECOND = "00000000-0000-4000-8000-000000000a02";
const THIRD = "00000000-0000-4000-8000-000000000a03";

function memory(id: string, content: string, visibility: Memory["visibility"] = "speaker"): Memory {
  return { id, content, visibility, created_at: "2026-12-02T10:00:00Z" };
}

interface Sent {
  request: string;
  body: unknown;
}

// The API as a function: records what it was sent and answers in turn.
function apiAnswering(...answers: (() => Response)[]) {
  const sent: Sent[] = [];
  const headers: Headers[] = [];
  const api = createApi(() => Promise.resolve("jwt-1"), {
    baseUrl: "https://twochi.test",
    baseFetch: async (request) => {
      const body: unknown = request.method === "GET" || request.method === "DELETE" ? null : await request.clone().json();
      sent.push({ request: `${request.method} ${request.url}`, body });
      headers.push(request.headers);
      const answer = answers[Math.min(sent.length, answers.length) - 1];
      if (answer === undefined) throw new Error("no answer for this request");
      return Promise.resolve(answer());
    },
  });
  return { api, sent, headers };
}

const problem = (status: number, code: string) => () =>
  Response.json({ type: "about:blank", title: "Request failed", status, code }, { status });

interface HeldCall {
  respond: (response: Response) => void;
}

// The API as a function that answers only when the test says, to order what crosses.
function apiOnHold() {
  const calls: HeldCall[] = [];
  const api = createApi(() => Promise.resolve("jwt-1"), {
    baseUrl: "https://twochi.test",
    baseFetch: () => new Promise<Response>((respond) => calls.push({ respond })),
  });
  return { api, calls };
}

// Lets whatever is ready to go out (a request, a retry, a read) go out.
async function settle() {
  for (let turn = 0; turn < 5; turn += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

describe("the Recuerdos tab", () => {
  it("is a screen of its own, listed after Casa and the Ficha, with its address and title", () => {
    expect(SCREENS).toEqual(["home", "persona", "memories"]);
    expect(pathFor("memories")).toBe("/recuerdos");
    expect(screenAt("/recuerdos")).toBe("memories");
    expect(screenAt("/recuerdos/")).toBe("memories");
    expect(titleFor("memories")).toBe("Recuerdos · Twochi");
  });
});

describe("readMemories", () => {
  it("reads the caller's memories from /api/memories, with their JWT", async () => {
    const memories: Memories = { mine: [memory(FIRST, "Tiene un perro.")], shared_with_my_pet: [] };
    const { api, sent, headers } = apiAnswering(() => Response.json(memories));

    expect(await readMemories(api)).toEqual(memories);
    expect(sent.map((each) => each.request)).toEqual(["GET https://twochi.test/api/memories"]);
    expect(headers[0]?.get(AUTH_HEADER)).toBe("jwt-1");
  });

  it("fails with the status and the problem's code", async () => {
    const { api } = apiAnswering(problem(403, "mfa_required"));

    const failure = await readMemories(api).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({ status: 403, code: "mfa_required" });
  });
});

describe("sendVisibility", () => {
  it("patches the memory in the path with the visibility in the body and returns it as stored", async () => {
    const stored = memory(FIRST, "Tiene un perro.", "couple");
    const { api, sent } = apiAnswering(() => Response.json(stored));

    expect(await sendVisibility(api, { id: FIRST, visibility: "couple" })).toEqual(stored);
    expect(sent).toEqual([{ request: `PATCH https://twochi.test/api/memories/${FIRST}`, body: { visibility: "couple" } }]);
  });

  it("fails with the problem's code when the memory is not the caller's to change", async () => {
    const { api } = apiAnswering(problem(404, "not_found"));

    const failure = await sendVisibility(api, { id: FIRST, visibility: "couple" }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 404, code: "not_found" });
  });
});

describe("rowsOfMine", () => {
  it("offers to share what only the person reads, and to stop sharing what is shared", () => {
    const rows = rowsOfMine([memory(FIRST, "Tiene un perro."), memory(SECOND, "Es alérgico al polen.", "couple")]);

    expect(rows).toMatchObject([
      {
        id: FIRST,
        content: "Tiene un perro.",
        state: "Solo tú",
        toggle: { to: "couple", label: "Compartir", name: "Compartir «Tiene un perro.» con tu pareja" },
      },
      {
        id: SECOND,
        content: "Es alérgico al polen.",
        state: "Compartido con tu pareja",
        toggle: { to: "speaker", label: "Dejar de compartir", name: "Dejar de compartir «Es alérgico al polen.»" },
      },
    ]);
  });

  it("keeps the order the API gave, newest first", () => {
    const rows = rowsOfMine([memory(THIRD, "C"), memory(FIRST, "A"), memory(SECOND, "B")]);

    expect(rows.map((row) => row.id)).toEqual([THIRD, FIRST, SECOND]);
  });

  it("has no rows for no memories", () => {
    expect(rowsOfMine([])).toEqual([]);
  });
});

describe("rowsSharedWithMyPet", () => {
  it("lists what the partner shared as text only: nothing to change", () => {
    const rows = rowsSharedWithMyPet([memory(FIRST, "Odia el cilantro.", "couple")]);

    expect(rows).toEqual([{ id: FIRST, content: "Odia el cilantro." }]);
  });
});

describe("withMemory", () => {
  const data: Memories = {
    mine: [memory(FIRST, "A"), memory(SECOND, "B")],
    shared_with_my_pet: [memory(THIRD, "C", "couple")],
  };

  it("puts the memory as stored where it was, in the person's own list", () => {
    const changed = withMemory(data, memory(SECOND, "B", "couple"));

    expect(changed.mine).toEqual([memory(FIRST, "A"), memory(SECOND, "B", "couple")]);
    expect(changed.shared_with_my_pet).toEqual(data.shared_with_my_pet);
  });

  it("never touches what the partner shared, nor adds a memory the list did not have", () => {
    expect(withMemory(data, memory(THIRD, "C", "speaker"))).toEqual(data);
    expect(withMemory(data, memory("00000000-0000-4000-8000-000000000aff", "Z"))).toEqual(data);
  });

  it("does not change the list it was given", () => {
    withMemory(data, memory(FIRST, "A", "couple"));

    expect(data.mine[0]?.visibility).toBe("speaker");
  });
});

describe("visibilityNotice", () => {
  it("says what the change did, for the status region", () => {
    expect(visibilityNotice("couple")).toBe("Compartido con tu pareja.");
    expect(visibilityNotice("speaker")).toBe("Ahora solo lo ves tú.");
  });
});

describe("writeFailure", () => {
  it("says the memory is gone when the API does not know it for the caller", () => {
    expect(writeFailure(new ApiError(404, "not_found"))).toBe(
      "Ese recuerdo ya no está disponible para cambiarlo. La lista se ha actualizado.",
    );
  });

  it("tells a network failure from the API's own", () => {
    expect(writeFailure(new NetworkError("offline"))).toBe("Sin conexión. En cuanto vuelva la red, se recupera sola.");
    expect(writeFailure(new NetworkError("server"))).toBe(
      "No hemos podido hablar con el servidor: puede estar caído o ir lento. Prueba en un rato.",
    );
    expect(writeFailure(new ApiError(500, "internal_error"))).toBe("Algo ha fallado. Inténtalo de nuevo.");
  });

  it("says nothing without a failure, nor after an auth failure, which the gate takes over", () => {
    expect(writeFailure(null)).toBeNull();
    expect(writeFailure(undefined)).toBeNull();
    expect(writeFailure(new ApiError(401, "unauthenticated"))).toBeNull();
  });
});

// The memories already read, and a change as the screen sends it: retries as the mutation
// says, without the wait.
function changingWith(api: ReturnType<typeof createApi>) {
  const queryClient = new QueryClient();
  const memories: Memories = { mine: [memory(FIRST, "A"), memory(SECOND, "B")], shared_with_my_pet: [] };
  queryClient.setQueryData<Memories>(MEMORIES_KEY, memories);
  const observer = new MutationObserver(queryClient, { ...visibilityMutation(api, queryClient), retryDelay: 0 });
  return { queryClient, observer };
}

describe("sharing a memory", () => {
  it("shows the memory as stored once the API answers, and sends it once", async () => {
    const { api, sent } = apiAnswering(() => Response.json(memory(FIRST, "A", "couple")));
    const { queryClient, observer } = changingWith(api);

    await observer.mutate({ id: FIRST, visibility: "couple" });

    expect(queryClient.getQueryData<Memories>(MEMORIES_KEY)?.mine.map((each) => each.visibility)).toEqual([
      "couple",
      "speaker",
    ]);
    expect(sent).toEqual([{ request: `PATCH https://twochi.test/api/memories/${FIRST}`, body: { visibility: "couple" } }]);
  });

  it("leaves the list as it was, not shown as changed, when the API refused", async () => {
    const { api } = apiAnswering(problem(500, "internal_error"));
    const { queryClient, observer } = changingWith(api);

    const failure = await observer.mutate({ id: FIRST, visibility: "couple" }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 500 });
    expect(queryClient.getQueryData<Memories>(MEMORIES_KEY)?.mine.map((each) => each.visibility)).toEqual([
      "speaker",
      "speaker",
    ]);
  });

  it("reads the memories again when the memory was not the caller's to change", async () => {
    const { api } = apiAnswering(problem(404, "not_found"));
    const { queryClient, observer } = changingWith(api);

    await observer.mutate({ id: FIRST, visibility: "couple" }).catch((error: unknown) => error);

    expect(queryClient.getQueryState(MEMORIES_KEY)?.isInvalidated).toBe(true);
  });

  it("sends the same change again when the API may not have stored it", async () => {
    const { api, sent } = apiAnswering(problem(503, "database_unavailable"), () =>
      Response.json(memory(FIRST, "A", "couple")),
    );
    const { queryClient, observer } = changingWith(api);

    await observer.mutate({ id: FIRST, visibility: "couple" });

    expect(sent.map((each) => each.request)).toEqual([
      `PATCH https://twochi.test/api/memories/${FIRST}`,
      `PATCH https://twochi.test/api/memories/${FIRST}`,
    ]);
    expect(queryClient.getQueryData<Memories>(MEMORIES_KEY)?.mine[0]?.visibility).toBe("couple");
  });

  it("never sends a retry once the person has left", async () => {
    const { api, calls } = apiOnHold();
    const { queryClient, observer } = changingWith(api);

    const change = observer.mutate({ id: FIRST, visibility: "couple" }).catch((error: unknown) => error);
    await vi.waitFor(() => {
      expect(calls).toHaveLength(1);
    });
    // What the gate does when another person signs in: their token would go with it.
    queryClient.getMutationCache().clear();
    calls[0]?.respond(problem(503, "database_unavailable")());
    await settle();

    expect(calls).toHaveLength(1);
    expect(await change).toBeInstanceOf(Error);
  });

  it("writes nothing into a cache the person already left", async () => {
    const { api } = apiAnswering(() => Response.json(memory(FIRST, "A", "couple")));
    const { queryClient, observer } = changingWith(api);
    queryClient.removeQueries({ queryKey: MEMORIES_KEY });

    await observer.mutate({ id: FIRST, visibility: "couple" });

    expect(queryClient.getQueryData(MEMORIES_KEY)).toBeUndefined();
  });
});

describe("sendForgetting", () => {
  it("deletes the memory in the path and takes the 204 as the answer", async () => {
    const { api, sent } = apiAnswering(() => new Response(null, { status: 204 }));

    await sendForgetting(api, { id: FIRST });

    expect(sent).toEqual([{ request: `DELETE https://twochi.test/api/memories/${FIRST}`, body: null }]);
  });

  it("fails with the problem's code when the memory is not the caller's to forget", async () => {
    const { api } = apiAnswering(problem(404, "not_found"));

    const failure = await sendForgetting(api, { id: FIRST }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 404, code: "not_found" });
  });
});

describe("rowsOfMine, forgetting", () => {
  it("offers every memory of the person to be forgotten, asking first and naming it", () => {
    const rows = rowsOfMine([memory(FIRST, "Tiene un perro."), memory(SECOND, "Es alérgico al polen.", "couple")]);

    expect(rows.map((row) => row.forget)).toEqual([
      {
        label: "Olvida esto",
        name: "Olvidar «Tiene un perro.»",
        question: "¿Olvidar «Tiene un perro.»?",
        hint: expect.stringContaining("Seguirá en tu historial del chat") as unknown,
      },
      {
        label: "Olvida esto",
        name: "Olvidar «Es alérgico al polen.»",
        question: "¿Olvidar «Es alérgico al polen.»?",
        hint: expect.stringContaining("tu pareja tampoco lo verá") as unknown,
      },
    ]);
  });
});

// TWO-132: the pet that forgets is the one the person cares for, said by its name.
describe("rowsOfMine, naming the pet", () => {
  it("says the pet's name in what forgetting does, or the one they care for when the name is not known", () => {
    const named = rowsOfMine([memory(FIRST, "Tiene un perro.")], "Bru");
    const unnamed = rowsOfMine([memory(FIRST, "Tiene un perro.")], null);

    expect(named[0]?.forget.hint).toMatch(/^Bru dejará de recordarlo y también olvidará lo demás que salió de esa conversación\./);
    expect(unnamed[0]?.forget.hint).toMatch(/^La mascota que cuidas dejará de recordarlo y también olvidará/);
  });
});

describe("forgottenNotice", () => {
  it("says who no longer remembers it", () => {
    expect(forgottenNotice("Bru")).toBe("Bru ya no lo recuerda.");
    expect(forgottenNotice(null)).toBe("La mascota que cuidas ya no lo recuerda.");
  });
});

describe("withoutMemory", () => {
  const data: Memories = {
    mine: [memory(FIRST, "A"), memory(SECOND, "B")],
    shared_with_my_pet: [memory(THIRD, "C", "couple")],
  };

  it("drops the memory from the person's own list and touches nothing else", () => {
    const left = withoutMemory(data, FIRST);

    expect(left.mine).toEqual([memory(SECOND, "B")]);
    expect(left.shared_with_my_pet).toEqual(data.shared_with_my_pet);
    expect(data.mine).toHaveLength(2);
  });

  it("never drops what the partner shared", () => {
    expect(withoutMemory(data, THIRD)).toEqual(data);
  });
});

describe("forgetting a memory", () => {
  function forgettingWith(api: ReturnType<typeof createApi>) {
    const queryClient = new QueryClient();
    queryClient.setQueryData<Memories>(MEMORIES_KEY, {
      mine: [memory(FIRST, "A"), memory(SECOND, "B")],
      shared_with_my_pet: [],
    });
    const observer = new MutationObserver(queryClient, { ...forgetMutation(api, queryClient), retryDelay: 0 });
    return { queryClient, observer };
  }

  it("takes the memory off the list once the API says so, and reads the list again for its siblings", async () => {
    const { api, sent } = apiAnswering(() => new Response(null, { status: 204 }));
    const { queryClient, observer } = forgettingWith(api);

    await observer.mutate({ id: FIRST });

    expect(queryClient.getQueryData<Memories>(MEMORIES_KEY)?.mine.map((each) => each.id)).toEqual([SECOND]);
    expect(queryClient.getQueryState(MEMORIES_KEY)?.isInvalidated).toBe(true);
    expect(sent.map((each) => each.request)).toEqual([`DELETE https://twochi.test/api/memories/${FIRST}`]);
  });

  it("keeps the memory on the list, not shown as forgotten, when the API refused", async () => {
    const { api } = apiAnswering(problem(500, "internal_error"));
    const { queryClient, observer } = forgettingWith(api);

    const failure = await observer.mutate({ id: FIRST }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 500 });
    expect(queryClient.getQueryData<Memories>(MEMORIES_KEY)?.mine.map((each) => each.id)).toEqual([FIRST, SECOND]);
    expect(queryClient.getQueryState(MEMORIES_KEY)?.isInvalidated).toBe(false);
  });

  it("reads the memories again when the memory was not the caller's to forget", async () => {
    const { api } = apiAnswering(problem(404, "not_found"));
    const { queryClient, observer } = forgettingWith(api);

    await observer.mutate({ id: FIRST }).catch((error: unknown) => error);

    expect(queryClient.getQueryState(MEMORIES_KEY)?.isInvalidated).toBe(true);
  });

  it("sends the same deletion again when the API may not have applied it", async () => {
    const { api, sent } = apiAnswering(problem(503, "database_unavailable"), () => new Response(null, { status: 204 }));
    const { queryClient, observer } = forgettingWith(api);

    await observer.mutate({ id: FIRST });

    expect(sent).toHaveLength(2);
    expect(queryClient.getQueryData<Memories>(MEMORIES_KEY)?.mine.map((each) => each.id)).toEqual([SECOND]);
  });

  it("never sends a retry once the person has left", async () => {
    const { api, calls } = apiOnHold();
    const { queryClient, observer } = forgettingWith(api);

    const forgetting = observer.mutate({ id: FIRST }).catch((error: unknown) => error);
    await vi.waitFor(() => {
      expect(calls).toHaveLength(1);
    });
    queryClient.getMutationCache().clear();
    calls[0]?.respond(problem(503, "database_unavailable")());
    await settle();

    expect(calls).toHaveLength(1);
    expect(await forgetting).toBeInstanceOf(Error);
  });

  it("writes nothing into a cache the person already left", async () => {
    const { api } = apiAnswering(() => new Response(null, { status: 204 }));
    const { queryClient, observer } = forgettingWith(api);
    queryClient.removeQueries({ queryKey: MEMORIES_KEY });

    await observer.mutate({ id: FIRST });

    expect(queryClient.getQueryData(MEMORIES_KEY)).toBeUndefined();
  });
});
