import { MutationObserver, QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { ApiError, AUTH_HEADER, createApi } from "../../shared";
import type { Persona, PersonaTrait } from "../../shared";
import {
  addTraitMutation,
  changeTraitMutation,
  cleanTraitText,
  deleteTraitMutation,
  draftProblem,
  PERSONA_KEY,
  personaNotice,
  personaTabs,
  readPersona,
} from "./persona";

const ALI = "00000000-0000-4000-8000-0000000fa11c";
const BRU = "00000000-0000-4000-8000-0000000fb20b";

function trait(overrides: Partial<PersonaTrait> & Pick<PersonaTrait, "id">): PersonaTrait {
  return {
    category: "likes",
    perspective: "self",
    content: "Odia el cilantro",
    is_active: true,
    created_at: "2026-11-28T12:00:00Z",
    action: "edit",
    ...overrides,
  };
}

// What the API says Alice may add on each pet: the engine decides it.
const SELF_CATEGORIES = [
  "likes",
  "dislikes",
  "quirks",
  "sayings",
  "routines",
  "inside_jokes",
  "reactions",
  "sensitive",
] as const;
const PARTNER_CATEGORIES = SELF_CATEGORIES.filter((category) => category !== "sensitive");

// Alice's Ficha: what she says of herself and what Bruno says of her, on Ali; what she
// says of Bruno and what he says of himself, on Bru.
const ALICES: Persona = {
  about_me: {
    pet_id: ALI,
    traits: [
      trait({ id: "t1", category: "sayings", content: "Dice «madre mía»" }),
      trait({ id: "t2", category: "likes", content: "Le encanta la tortilla" }),
      trait({ id: "t3", category: "sensitive", content: "El trabajo los domingos" }),
      trait({ id: "t4", perspective: "partner", category: "quirks", content: "Canta en la ducha", action: "switch" }),
      trait({
        id: "t5",
        perspective: "partner",
        category: "reactions",
        content: "Gruñe con hambre",
        is_active: false,
        action: "switch",
      }),
    ],
    add_categories: [...SELF_CATEGORIES],
  },
  about_partner: {
    pet_id: BRU,
    traits: [
      trait({ id: "t6", perspective: "partner", category: "sayings", content: "«Ahora voy»", is_active: false }),
      trait({ id: "t7", perspective: "self", category: "routines", content: "Café antes de hablar", action: "read" }),
    ],
    add_categories: PARTNER_CATEGORIES,
  },
  trait_max_length: 200,
};

const UNBORN: Persona = {
  about_me: { pet_id: null, traits: [], add_categories: null },
  about_partner: { pet_id: null, traits: [], add_categories: null },
  trait_max_length: 200,
};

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
      const text = await request.clone().text();
      sent.push({ request: `${request.method} ${request.url}`, body: text === "" ? null : JSON.parse(text) });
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

describe("readPersona", () => {
  it("reads the caller's Ficha from /api/personas/me, with their JWT", async () => {
    const { api, sent, headers } = apiAnswering(() => Response.json(ALICES));

    expect(await readPersona(api)).toEqual(ALICES);
    expect(sent.map((each) => each.request)).toEqual(["GET https://twochi.test/api/personas/me"]);
    expect(headers[0]?.get(AUTH_HEADER)).toBe("jwt-1");
  });

  it("fails with the status and the problem's code", async () => {
    const { api } = apiAnswering(problem(403, "mfa_required"));

    const failure = await readPersona(api).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({ status: 403, code: "mfa_required" });
  });
});

describe("personaTabs", () => {
  const [me, partner] = personaTabs(ALICES);

  it("has «Cómo soy yo» and then «Cómo te veo»", () => {
    expect([me?.id, partner?.id]).toEqual(["me", "partner"]);
    expect([me?.label, partner?.label]).toEqual(["Cómo soy yo", "Cómo te veo"]);
  });

  it("lets you edit what you say of yourself, grouped by category in their fixed order", () => {
    const mine = me?.sections[0];

    expect(mine?.title).toBe("Tus rasgos");
    expect(mine?.add).toEqual({ petId: ALI, categories: SELF_CATEGORIES });
    expect(mine?.groups.map((group) => [group.title, group.rows.map((row) => row.trait.id)])).toEqual([
      ["Gustos", ["t2"]],
      ["Expresiones típicas", ["t1"]],
      ["Temas sensibles", ["t3"]],
    ]);
    expect(mine?.groups.flatMap((group) => group.rows.map((row) => row.action))).toEqual(["edit", "edit", "edit"]);
  });

  it("tells you a sensitive topic is yours alone", () => {
    const sensitive = me?.sections[0]?.groups.find((group) => group.category === "sensitive");

    expect(sensitive?.rows[0]?.note).toBe("Solo lo ves tú. Tu mascota lo esquivará con humor.");
  });

  it("lets you switch what your partner says of you, and nothing more", () => {
    const fromPartner = me?.sections[1];

    expect(fromPartner?.title).toBe("Lo que tu pareja dice de ti");
    expect(fromPartner?.add).toBeNull();
    const rows = fromPartner?.groups.flatMap((group) => group.rows) ?? [];
    expect(rows.map((row) => [row.trait.id, row.action])).toEqual([
      ["t4", "switch"],
      ["t5", "switch"],
    ]);
  });

  it("lets you edit what you say of your partner, and tells you what they switched off", () => {
    const mine = partner?.sections[0];

    expect(mine?.title).toBe("Lo que dices de tu pareja");
    expect(mine?.add).toEqual({ petId: BRU, categories: PARTNER_CATEGORIES });
    const rows = mine?.groups.flatMap((group) => group.rows) ?? [];
    expect(rows.map((row) => [row.trait.id, row.action, row.note])).toEqual([
      ["t6", "edit", "Tu pareja lo ha desactivado"],
    ]);
  });

  it("shows what your partner says of themselves, read only", () => {
    const theirs = partner?.sections[1];

    expect(theirs?.title).toBe("Lo que tu pareja dice de sí");
    expect(theirs?.add).toBeNull();
    const rows = theirs?.groups.flatMap((group) => group.rows) ?? [];
    expect(rows.map((row) => [row.trait.id, row.action, row.note])).toEqual([["t7", "read", null]]);
  });

  it("says what each empty section is waiting for", () => {
    const [emptyMe, emptyPartner] = personaTabs({
      about_me: { pet_id: ALI, traits: [], add_categories: [...SELF_CATEGORIES] },
      about_partner: { pet_id: BRU, traits: [], add_categories: PARTNER_CATEGORIES },
      trait_max_length: 200,
    });

    expect(emptyMe?.sections.map((section) => [section.groups, section.empty])).toEqual([
      [[], "Aún no has escrito ningún rasgo."],
      [[], "Tu pareja aún no ha escrito nada de ti."],
    ]);
    expect(emptyPartner?.sections.map((section) => section.empty)).toEqual([
      "Aún no has escrito nada de tu pareja.",
      "Tu pareja aún no ha escrito nada de sí.",
    ]);
  });

  it("does what the API says with each trait and offers what it says to add, whatever the perspective", () => {
    const [ownTab] = personaTabs({
      ...ALICES,
      about_me: {
        pet_id: ALI,
        traits: [trait({ id: "t8", perspective: "partner", action: "read" })],
        add_categories: ["quirks"],
      },
    });

    const fromPartner = ownTab?.sections[1]?.groups.flatMap((group) => group.rows) ?? [];
    expect(fromPartner.map((row) => row.action)).toEqual(["read"]);
    expect(ownTab?.sections[0]?.add).toEqual({ petId: ALI, categories: ["quirks"] });
  });

  it("has nowhere to add until the pets are born", () => {
    const sections = personaTabs(UNBORN).flatMap((tab) => tab.sections);

    expect(sections.map((section) => section.add)).toEqual([null, null, null, null]);
  });
});

describe("personaNotice", () => {
  it("says the pet arrives with the partner until it is born", () => {
    expect(personaNotice(UNBORN)).toBe("Tu mascota llegará cuando tu pareja se una.");
  });

  it("says nothing once the pet is born", () => {
    expect(personaNotice(ALICES)).toBeNull();
  });
});

describe("draftProblem", () => {
  it("asks for something to save", () => {
    expect(draftProblem(" \n\t ", 200)).toBe("Escribe el rasgo antes de guardarlo.");
  });

  it("keeps a trait to the length the API gives", () => {
    expect(draftProblem("x".repeat(31), 30)).toBe("Un rasgo es una frase: como mucho 30 caracteres.");
  });

  it("accepts a sentence, counted without the spaces around it", () => {
    expect(draftProblem(`  ${"x".repeat(30)}  `, 30)).toBeNull();
  });

  it("counts characters as the API does, not UTF-16 units", () => {
    expect(draftProblem("😍".repeat(30), 30)).toBeNull();
    expect(draftProblem("😍".repeat(31), 30)).not.toBeNull();
  });
});

describe("cleanTraitText", () => {
  it("turns a pasted text into one line, trimmed", () => {
    expect(cleanTraitText("  Ronca\tbajito\r\ncuando\nduerme ")).toBe("Ronca bajito cuando duerme");
  });

  it("turns the Unicode line and paragraph separators, and NEL, into spaces", () => {
    expect(cleanTraitText("Ronca\u2028bajito\u2029cuando\u0085duerme")).toBe("Ronca bajito cuando duerme");
  });

  it("drops what the API refuses and nobody would see: controls, zero-width marks and direction controls", () => {
    const hidden = "\u0000\u0007\u007f\u0080\u009f\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069";

    expect(cleanTraitText(`Ronca${hidden} bajito`)).toBe("Ronca bajito");
  });

  it("keeps accents, emoji and the rest of the text as they are", () => {
    expect(cleanTraitText("Dice «¡ostras!» y se ríe 😂")).toBe("Dice «¡ostras!» y se ríe 😂");
  });
});

describe("draftProblem with hidden characters", () => {
  it("counts a text of only invisible characters as empty", () => {
    expect(draftProblem("\u200b\u202e", 200)).toBe("Escribe el rasgo antes de guardarlo.");
  });
});

// The Ficha already read, and a write as the screen sends it: retries as the mutation
// says, without the wait.
function seeded(): QueryClient {
  const queryClient = new QueryClient();
  queryClient.setQueryData<Persona>(PERSONA_KEY, ALICES);
  return queryClient;
}

function adding(api: ReturnType<typeof createApi>) {
  const queryClient = seeded();
  const observer = new MutationObserver(queryClient, { ...addTraitMutation(api, queryClient), retryDelay: 0 });
  return { queryClient, observer };
}

function changing(api: ReturnType<typeof createApi>) {
  const queryClient = seeded();
  const observer = new MutationObserver(queryClient, { ...changeTraitMutation(api, queryClient), retryDelay: 0 });
  return { queryClient, observer };
}

function deleting(api: ReturnType<typeof createApi>) {
  const queryClient = seeded();
  const observer = new MutationObserver(queryClient, { ...deleteTraitMutation(api, queryClient), retryDelay: 0 });
  return { queryClient, observer };
}

describe("adding a trait", () => {
  const added = trait({ id: "t9", content: "Ronca bajito" });
  const body = { category: "quirks", content: "Ronca bajito", idempotency_key: "k-1" } as const;

  it("posts it on the pet, on one line and trimmed, and reads the Ficha again", async () => {
    const { api, sent } = apiAnswering(() => Response.json(added, { status: 201 }));
    const { queryClient, observer } = adding(api);

    const result = await observer.mutate({ petId: ALI, body: { ...body, content: "  Ronca\nbajito " } });

    expect(result).toEqual(added);
    expect(sent).toEqual([{ request: `POST https://twochi.test/api/pets/${ALI}/persona-traits`, body }]);
    expect(queryClient.getQueryState(PERSONA_KEY)?.isInvalidated).toBe(true);
  });

  it("sends it again with the same key when the API may not have stored it", async () => {
    const { api, sent } = apiAnswering(problem(503, "database_unavailable"), () =>
      Response.json(added, { status: 201 }),
    );
    const { observer } = adding(api);

    await observer.mutate({ petId: ALI, body });

    expect(sent.map((each) => each.body)).toEqual([body, body]);
  });

  it("never sends it again once the person has left", async () => {
    const { api, sent } = apiAnswering(problem(503, "database_unavailable"));
    const { queryClient, observer } = adding(api);

    const pending = observer.mutate({ petId: ALI, body }).catch((error: unknown) => error);
    // What the gate does when another person signs in: their token would go with it.
    queryClient.getMutationCache().clear();

    expect(await pending).toBeInstanceOf(Error);
    expect(sent.length).toBeLessThanOrEqual(1);
  });
});

describe("changing a trait", () => {
  it("patches the content, trimmed, and reads the Ficha again", async () => {
    const edited = trait({ id: "t2", content: "Le encanta la paella" });
    const { api, sent } = apiAnswering(() => Response.json(edited));
    const { queryClient, observer } = changing(api);

    expect(await observer.mutate({ traitId: "t2", body: { content: " Le encanta la paella " } })).toEqual(edited);
    expect(sent).toEqual([
      { request: "PATCH https://twochi.test/api/persona-traits/t2", body: { content: "Le encanta la paella" } },
    ]);
    expect(queryClient.getQueryState(PERSONA_KEY)?.isInvalidated).toBe(true);
  });

  it("sends a pasted text as one line", async () => {
    const { api, sent } = apiAnswering(() => Response.json(trait({ id: "t2" })));
    const { observer } = changing(api);

    await observer.mutate({ traitId: "t2", body: { content: "Le encanta\nla paella" } });

    expect(sent.map((each) => each.body)).toEqual([{ content: "Le encanta la paella" }]);
  });

  it("patches whether it is active", async () => {
    const { api, sent } = apiAnswering(() => Response.json(trait({ id: "t4", is_active: false })));
    const { observer } = changing(api);

    await observer.mutate({ traitId: "t4", body: { is_active: false } });

    expect(sent.map((each) => each.body)).toEqual([{ is_active: false }]);
  });

  it("fails with the problem's code when the change is not the caller's", async () => {
    const { api } = apiAnswering(problem(403, "trait_change_refused"));
    const { observer } = changing(api);

    const failure = await observer.mutate({ traitId: "t4", body: { content: "x" } }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 403, code: "trait_change_refused" });
  });
});

describe("deleting a trait", () => {
  it("deletes it and reads the Ficha again", async () => {
    const { api, sent } = apiAnswering(() => new Response(null, { status: 204 }));
    const { queryClient, observer } = deleting(api);

    await observer.mutate({ traitId: "t2" });

    expect(sent).toEqual([{ request: "DELETE https://twochi.test/api/persona-traits/t2", body: null }]);
    expect(queryClient.getQueryState(PERSONA_KEY)?.isInvalidated).toBe(true);
  });

  it("fails with the status when the API refuses", async () => {
    const { api } = apiAnswering(problem(404, "not_found"));
    const { observer } = deleting(api);

    const failure = await observer.mutate({ traitId: "t2" }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 404, code: "not_found" });
  });
});
