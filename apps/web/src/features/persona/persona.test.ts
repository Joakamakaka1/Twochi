import { MutationObserver, QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { ApiError, AUTH_HEADER, createApi, NetworkError, texts } from "../../shared";
import type { Persona, PersonaTrait, StyleSample } from "../../shared";
import {
  addSampleMutation,
  addTraitMutation,
  changeTraitMutation,
  cleanSampleText,
  cleanTraitText,
  deleteSampleMutation,
  deleteTraitMutation,
  draftProblem,
  editorFocus,
  missingForVoice,
  panelBlocks,
  PERSONA_KEY,
  personaNotice,
  personaTabs,
  readPersona,
  removalFocus,
  sampleDraftProblem,
  savedNotice,
  styleSamplesSection,
  tabAfterKey,
  wasStored,
  writeFailure,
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

function sample(id: string, content = "jajaja vale, tú pagas"): StyleSample {
  return { id, content, created_at: "2026-11-28T12:00:00Z" };
}

// What the API says the Ficha holds and asks for.
const LIMITS = {
  trait_max_length: 200,
  style_sample_max_length: 300,
  style_sample_max_count: 20,
  own_traits_recommended: 5,
  style_samples_recommended: 10,
} as const;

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
  // Her own, which only she sees.
  style_samples: [sample("s1"), sample("s2", "me muero de sueño")],
  ...LIMITS,
};

const UNBORN: Persona = {
  about_me: { pet_id: null, traits: [], add_categories: null },
  about_partner: { pet_id: null, traits: [], add_categories: null },
  style_samples: [],
  ...LIMITS,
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
      style_samples: [],
      ...LIMITS,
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

  it("fails with the problem's code, once, when the person has written as many as fit", async () => {
    const { api, sent } = apiAnswering(problem(422, "traits_full"));
    const { observer } = adding(api);

    const failure = await observer.mutate({ petId: ALI, body }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 422, code: "traits_full" });
    expect(sent).toHaveLength(1);
  });

  it("empties the box only when the API stored it: a refusal leaves what was written", async () => {
    const refusing = adding(apiAnswering(problem(422, "traits_full")).api);
    const storing = adding(apiAnswering(() => Response.json(added, { status: 201 })).api);

    expect(await wasStored(refusing.observer.mutate({ petId: ALI, body }))).toBe(false);
    expect(await wasStored(storing.observer.mutate({ petId: ALI, body }))).toBe(true);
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

// Style samples and what is missing for a good voice (TWO-63).

const own = (n: number): PersonaTrait[] =>
  Array.from({ length: n }, (_, i) => trait({ id: `own-${String(i)}`, content: `Rasgo ${String(i)}` }));
const samples = (n: number): StyleSample[] => Array.from({ length: n }, (_, i) => sample(`s-${String(i)}`));

function withMine(traits: PersonaTrait[], pasted: StyleSample[]): Persona {
  return { ...ALICES, about_me: { ...ALICES.about_me, traits }, style_samples: pasted };
}

describe("missingForVoice", () => {
  it("counts your own traits and samples against what the API recommends", () => {
    // Alice has two traits of her own that are not sensitive, and two samples.
    expect(missingForVoice(ALICES)).toEqual({
      done: false,
      lines: ["Faltan 3 rasgos tuyos", "Faltan 8 muestras de estilo"],
    });
  });

  it("leaves out sensitive topics and what your partner says of you", () => {
    const more = withMine(
      [
        ...ALICES.about_me.traits,
        trait({ id: "t8", category: "sensitive", content: "Su despido" }),
        trait({ id: "t9", perspective: "partner", content: "Ronca", action: "switch" }),
      ],
      ALICES.style_samples,
    );

    expect(missingForVoice(more)).toEqual(missingForVoice(ALICES));
  });

  it("changes as you add traits and samples, one at a time in words", () => {
    expect(missingForVoice(withMine(own(4), samples(9)))).toEqual({
      done: false,
      lines: ["Falta 1 rasgo tuyo", "Falta 1 muestra de estilo"],
    });
    expect(missingForVoice(withMine(own(5), samples(9)))?.lines).toEqual(["Falta 1 muestra de estilo"]);
    expect(missingForVoice(withMine(own(5), samples(10)))).toEqual({
      done: true,
      lines: ["Tu ficha ya tiene lo que tu mascota necesita para sonar a ti."],
    });
  });

  it("follows what the API recommends, not numbers of its own", () => {
    const stricter = { ...withMine(own(5), samples(10)), own_traits_recommended: 6 };

    expect(missingForVoice(stricter)?.lines).toEqual(["Falta 1 rasgo tuyo"]);
  });

  it("says nothing until the pet is born", () => {
    expect(missingForVoice(UNBORN)).toBeNull();
  });
});

describe("styleSamplesSection", () => {
  it("lists your samples in order and where to add another", () => {
    expect(styleSamplesSection(ALICES)).toEqual({
      add: { petId: ALI },
      samples: ALICES.style_samples,
      hint: "Pega mensajes reales y cortos tuyos, tal como los escribes. Solo los ves tú; tu mascota los usa para imitar cómo escribes, no para citarlos.",
      count: "2 de 20 muestras",
      full: null,
      maxLength: 300,
    });
  });

  it("has no room once it holds as many as fit, and says why", () => {
    const section = styleSamplesSection(withMine([], samples(20)));

    expect(section.add).toBeNull();
    expect(section.full).toBe("Ya tienes 20, el máximo. Borra una para añadir otra.");
  });

  it("has nowhere to add until the pet is born", () => {
    // Nothing invites to paste before there is a pet: no hint and no count.
    expect(styleSamplesSection(UNBORN)).toMatchObject({ add: null, samples: [], full: null, hint: null, count: null });
  });
});

describe("cleanSampleText", () => {
  it("turns a pasted message into one line, trimmed", () => {
    expect(cleanSampleText("  vale\r\nmañana hablamos  ")).toBe("vale mañana hablamos");
  });

  it("keeps the joiners inside emoji, as the API does", () => {
    const shrug = "🤷\u200d\u2640\ufe0f pues vale";

    expect(cleanSampleText(shrug)).toBe(shrug);
  });

  it("drops the other zero-width marks, direction controls and controls", () => {
    expect(cleanSampleText("a\u200bb\u200cc\u200fd\u202ee\u0000f")).toBe("abcdef");
  });
});

describe("sampleDraftProblem", () => {
  it("asks for something to save, and joiners alone are nothing", () => {
    expect(sampleDraftProblem("   ", 300)).toBe("Pega el mensaje antes de guardarlo.");
    expect(sampleDraftProblem(" \u200d\u200d ", 300)).toBe("Pega el mensaje antes de guardarlo.");
  });

  it("keeps a sample to the length the API gives, counted as the API counts", () => {
    expect(sampleDraftProblem("x".repeat(301), 300)).toBe(
      "Una muestra es un mensaje corto: como mucho 300 caracteres.",
    );
    expect(sampleDraftProblem("😴".repeat(300), 300)).toBeNull();
  });
});

function sampling(api: ReturnType<typeof createApi>) {
  const queryClient = seeded();
  const observer = new MutationObserver(queryClient, { ...addSampleMutation(api, queryClient), retryDelay: 0 });
  return { queryClient, observer };
}

function unsampling(api: ReturnType<typeof createApi>) {
  const queryClient = seeded();
  const observer = new MutationObserver(queryClient, { ...deleteSampleMutation(api, queryClient), retryDelay: 0 });
  return { queryClient, observer };
}

describe("adding a style sample", () => {
  const added = sample("s9", "buah, qué fuerte");
  const body = { content: "buah, qué fuerte", idempotency_key: "k-1" };

  it("posts it on the pet, on one line and trimmed, and reads the Ficha again", async () => {
    const { api, sent } = apiAnswering(() => Response.json(added, { status: 201 }));
    const { queryClient, observer } = sampling(api);

    const result = await observer.mutate({ petId: ALI, body: { ...body, content: " buah,\nqué fuerte " } });

    expect(result).toEqual(added);
    expect(sent).toEqual([{ request: `POST https://twochi.test/api/pets/${ALI}/style-samples`, body }]);
    expect(queryClient.getQueryState(PERSONA_KEY)?.isInvalidated).toBe(true);
  });

  it("sends it again with the same key when the API may not have stored it", async () => {
    const { api, sent } = apiAnswering(problem(503, "database_unavailable"), () =>
      Response.json(added, { status: 201 }),
    );
    const { observer } = sampling(api);

    await observer.mutate({ petId: ALI, body });

    expect(sent.map((each) => each.body)).toEqual([body, body]);
  });

  it("fails with the problem's code when there is no room", async () => {
    const { api } = apiAnswering(problem(422, "style_samples_full"));
    const { observer } = sampling(api);

    const failure = await observer.mutate({ petId: ALI, body }).catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 422, code: "style_samples_full" });
  });
});

describe("deleting a style sample", () => {
  it("deletes it and reads the Ficha again", async () => {
    const { api, sent } = apiAnswering(() => new Response(null, { status: 204 }));
    const { queryClient, observer } = unsampling(api);

    await observer.mutate({ sampleId: "s1" });

    expect(sent).toEqual([{ request: "DELETE https://twochi.test/api/style-samples/s1", body: null }]);
    expect(queryClient.getQueryState(PERSONA_KEY)?.isInvalidated).toBe(true);
  });
});

describe("the one rule for written text", () => {
  it("drops every format character from a trait, not only the first list", () => {
    expect(cleanTraitText("a\u2060b\ufeffc\u{e0041}d\u00ade\u180ef")).toBe("abcdef");
  });

  it("drops them from a sample too, but the joiner of its emoji", () => {
    expect(cleanSampleText("🤷\u200d\u2640\ufe0f\u2060\ufeff")).toBe("🤷\u200d\u2640\ufe0f");
  });

  it("counts a draft with nothing to read as empty", () => {
    expect(draftProblem("\ufe0f", 200)).toBe("Escribe el rasgo antes de guardarlo.");
    expect(sampleDraftProblem("\u0301", 300)).toBe("Pega el mensaje antes de guardarlo.");
  });
});

describe("writeFailure", () => {
  it("says the samples are full when the API refuses one for that", () => {
    expect(writeFailure(new ApiError(422, "style_samples_full"))).toBe(
      "Ya tienes el máximo de muestras. Borra una para añadir otra.",
    );
  });

  it("says the person has written as many traits as fit, and that their text is still there", () => {
    const said = writeFailure(new ApiError(422, "traits_full"));

    expect(said).toBe(texts.persona.traitsFullFailure);
    expect(said).toContain("máximo de rasgos");
    expect(said).toContain("sigue en el campo");
  });

  it("says the usual failure otherwise, and nothing after an auth failure", () => {
    expect(writeFailure(new ApiError(503, "database_unavailable"))).toBe(texts.failure);
    expect(writeFailure(new Error("network"))).toBe(texts.failure);
    expect(writeFailure(new ApiError(401))).toBeNull();
    expect(writeFailure(undefined)).toBeNull();
  });

  it("tells a write the network never carried from one the API refused", () => {
    expect(writeFailure(new NetworkError("offline"))).toBe(texts.errors.offline);
    expect(writeFailure(new NetworkError("server"))).toBe(texts.errors.server);
    expect(writeFailure(new ApiError(502))).toBe(texts.errors.server);
  });
});

describe("panelBlocks", () => {
  it("shows what is missing, then the traits and the samples, and the tastes after them in «Cómo soy yo»", () => {
    expect(panelBlocks("me")).toEqual(["missing", "mirror", "mine", "samples", "aboutMeByPartner", "tastes"]);
  });

  it("shows what you say of your partner, then what they say of themselves, in «Cómo te veo»", () => {
    expect(panelBlocks("partner")).toEqual(["aboutPartnerByMe", "aboutPartnerByThem"]);
  });

  it("never puts the tastes before the traits or the samples", () => {
    const blocks = panelBlocks("me");

    expect(blocks.indexOf("tastes")).toBeGreaterThan(blocks.indexOf("mine"));
    expect(blocks.indexOf("tastes")).toBeGreaterThan(blocks.indexOf("samples"));
  });
});

describe("removalFocus", () => {
  const ids = ["a", "b", "c"];

  it("sends the focus to the item that follows the one removed", () => {
    expect(removalFocus(ids, "a")).toBe("b");
    expect(removalFocus(ids, "b")).toBe("c");
  });

  it("sends it to the one before when the last was removed", () => {
    expect(removalFocus(ids, "c")).toBe("b");
  });

  it("sends it to the list's heading (null) when the only item was removed", () => {
    expect(removalFocus(["a"], "a")).toBeNull();
  });

  it("sends it to the heading when the item is not in the list", () => {
    expect(removalFocus(ids, "z")).toBeNull();
    expect(removalFocus([], "a")).toBeNull();
  });
});

describe("tabAfterKey", () => {
  const tabs = ["me", "partner", "third"] as const;

  it("moves to the next tab with the right arrow, and wraps from the last to the first", () => {
    expect(tabAfterKey(tabs, "me", "ArrowRight")).toBe("partner");
    expect(tabAfterKey(tabs, "third", "ArrowRight")).toBe("me");
  });

  it("moves to the previous tab with the left arrow, and wraps from the first to the last", () => {
    expect(tabAfterKey(tabs, "partner", "ArrowLeft")).toBe("me");
    expect(tabAfterKey(tabs, "me", "ArrowLeft")).toBe("third");
  });

  it("goes to the first tab with Home and to the last with End", () => {
    expect(tabAfterKey(tabs, "partner", "Home")).toBe("me");
    expect(tabAfterKey(tabs, "partner", "End")).toBe("third");
  });

  it("leaves every other key alone", () => {
    expect(tabAfterKey(tabs, "me", "Enter")).toBeNull();
    expect(tabAfterKey(tabs, "me", "ArrowDown")).toBeNull();
    expect(tabAfterKey(tabs, "me", "a")).toBeNull();
  });

  it("does nothing for a tab that is not in the list", () => {
    expect(tabAfterKey(tabs, "other" as never, "ArrowRight")).toBeNull();
  });
});

describe("savedNotice", () => {
  it("says what was saved, with the text, for every write of the Ficha", () => {
    expect(savedNotice("traitAdded", "Odia el cilantro")).toBe("Rasgo añadido: Odia el cilantro");
    expect(savedNotice("traitEdited", "Odia el cilantro")).toBe("Rasgo guardado: Odia el cilantro");
    expect(savedNotice("traitDeleted", "Odia el cilantro")).toBe("Rasgo borrado: Odia el cilantro");
    expect(savedNotice("traitOn", "Canta en la ducha")).toBe("Tu mascota usará: Canta en la ducha");
    expect(savedNotice("traitOff", "Canta en la ducha")).toBe("Tu mascota ya no usará: Canta en la ducha");
    expect(savedNotice("sampleAdded", "jajaja vale")).toBe("Muestra añadida: jajaja vale");
    expect(savedNotice("sampleDeleted", "jajaja vale")).toBe("Muestra borrada: jajaja vale");
  });

  // The text is the person's own and may carry guillemets: wrapping it in another pair nested them.
  it("never nests quotation marks around a text that has its own", () => {
    const said = savedNotice("traitAdded", "Dice «vamos a ver» antes de opinar de algo");

    expect(said).toBe("Rasgo añadido: Dice «vamos a ver» antes de opinar de algo");
    expect(said.match(/«/g)).toHaveLength(1);
    expect(said).not.toMatch(/«[^»]*«/);
  });

  it("keeps a long text short enough for the notice, ending in an ellipsis", () => {
    const said = savedNotice("sampleAdded", "a".repeat(300));

    expect(Array.from(said).length).toBeLessThan(100);
    expect(said.endsWith("…")).toBe(true);
  });
});

describe("editorFocus", () => {
  it("takes the focus to the field when «Editar» opens the editor", () => {
    expect(editorFocus(false, true)).toBe("field");
  });

  it("gives the focus back to «Editar» when «Guardar» or «Cancelar» close the editor", () => {
    expect(editorFocus(true, false)).toBe("edit");
  });

  it("moves nothing while the editor stays as it is, so a trait never steals the focus on its first paint", () => {
    expect(editorFocus(false, false)).toBeNull();
    expect(editorFocus(true, true)).toBeNull();
  });
});
