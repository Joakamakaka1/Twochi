import { mutationOptions, queryOptions } from "@tanstack/react-query";
import type { MutationKey, QueryClient } from "@tanstack/react-query";

import { apiError, isStillWanted, LeftBehindError, retryApiRead, retryApiWrite, texts } from "../../shared";
import type {
  ApiClient,
  NewTraitBody,
  Persona,
  PersonaTrait,
  Perspective,
  TraitCategory,
  TraitChange,
} from "../../shared";

// The caller's own Ficha. Another person's is dropped with the rest of the cache at sign-out.
export const PERSONA_KEY = ["persona"] as const;

// One sentence, as the API counts it (twochi_domain.persona.TRAIT_MAX_LENGTH).
export const TRAIT_MAX_LENGTH = 200;

// The categories in the order the Ficha shows them.
const CATEGORIES: readonly TraitCategory[] = [
  "likes",
  "dislikes",
  "quirks",
  "sayings",
  "routines",
  "inside_jokes",
  "reactions",
  "sensitive",
];

/** What a person may write from a perspective: a sensitive topic is only ever their own. */
export function categoriesFor(perspective: Perspective): TraitCategory[] {
  return CATEGORIES.filter((category) => perspective === "self" || category !== "sensitive");
}

export async function readPersona(api: ApiClient): Promise<Persona> {
  const { data, error, response } = await api.GET("/api/personas/me");
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export function personaQuery(api: ApiClient) {
  return queryOptions({ queryKey: PERSONA_KEY, queryFn: () => readPersona(api), retry: retryApiRead });
}

/** What the caller may do with a trait: edit it (theirs), switch it (about them) or read it. */
export type TraitAction = "edit" | "switch" | "read";

export interface TraitRow {
  trait: PersonaTrait;
  action: TraitAction;
  // A short note next to it, or null.
  note: string | null;
}

export interface TraitGroup {
  category: TraitCategory;
  title: string;
  rows: TraitRow[];
}

export interface TraitSection {
  id: "mine" | "aboutMeByPartner" | "aboutPartnerByMe" | "aboutPartnerByThem";
  title: string;
  // Where «añadir» writes and what it offers; null if the section is read only or the
  // pet is not born yet.
  add: { petId: string; categories: TraitCategory[] } | null;
  // Only the categories that have traits, in their fixed order.
  groups: TraitGroup[];
  empty: string;
}

export interface PersonaTab {
  id: "me" | "partner";
  label: string;
  sections: TraitSection[];
}

function groups(traits: readonly PersonaTrait[], row: (trait: PersonaTrait) => TraitRow): TraitGroup[] {
  return CATEGORIES.map((category) => ({
    category,
    title: texts.persona.categories[category],
    rows: traits.filter((trait) => trait.category === category).map(row),
  })).filter((group) => group.rows.length > 0);
}

function section(
  id: TraitSection["id"],
  add: TraitSection["add"],
  traits: readonly PersonaTrait[],
  row: (trait: PersonaTrait) => TraitRow,
): TraitSection {
  return { id, title: texts.persona.sections[id], add, groups: groups(traits, row), empty: texts.persona.empty[id] };
}

function adding(petId: string | null, perspective: Perspective): TraitSection["add"] {
  return petId === null ? null : { petId, categories: categoriesFor(perspective) };
}

/**
 * The Ficha's two tabs. «Cómo soy yo»: what the caller says of themselves, which they
 * edit, and what their partner says of them, which they may switch off. «Cómo te veo»:
 * what the caller says of their partner, which they edit (and see if it was switched
 * off), and what the partner says of themselves, read only. The perspective and the tab
 * say who wrote each trait; the API decides again on every write.
 */
export function personaTabs(persona: Persona): PersonaTab[] {
  const { about_me: me, about_partner: partner } = persona;
  const of = (traits: readonly PersonaTrait[], perspective: Perspective) =>
    traits.filter((trait) => trait.perspective === perspective);
  return [
    {
      id: "me",
      label: texts.persona.tabs.me,
      sections: [
        section("mine", adding(me.pet_id, "self"), of(me.traits, "self"), (trait) => ({
          trait,
          action: "edit",
          note: trait.category === "sensitive" ? texts.persona.sensitiveNote : null,
        })),
        section("aboutMeByPartner", null, of(me.traits, "partner"), (trait) => ({
          trait,
          action: "switch",
          note: null,
        })),
      ],
    },
    {
      id: "partner",
      label: texts.persona.tabs.partner,
      sections: [
        section("aboutPartnerByMe", adding(partner.pet_id, "partner"), of(partner.traits, "partner"), (trait) => ({
          trait,
          action: "edit",
          note: trait.is_active ? null : texts.persona.switchedOffByPartner,
        })),
        section("aboutPartnerByThem", null, of(partner.traits, "self"), (trait) => ({
          trait,
          action: "read",
          note: null,
        })),
      ],
    },
  ];
}

/** Until the pets are born, the Ficha shows with the usual notice and nowhere to write. */
export function personaNotice(persona: Persona): string | null {
  return persona.about_me.pet_id === null ? texts.care.petArrivesWithPartner : null;
}

/** Why a draft cannot be saved yet, or null; counted as the API does, trimmed. */
export function draftProblem(text: string): string | null {
  const trimmed = text.trim();
  if (trimmed === "") return texts.persona.draftProblems.empty;
  if (trimmed.length > TRAIT_MAX_LENGTH) return texts.persona.draftProblems.too_long(TRAIT_MAX_LENGTH);
  return null;
}

/** A trait to add on a pet. Its key is made once per «añadir» and goes with every retry. */
export interface NewTrait {
  petId: string;
  body: NewTraitBody;
}

export interface TraitEdit {
  traitId: string;
  body: TraitChange;
}

export interface TraitDeletion {
  traitId: string;
}

export async function sendNewTrait(api: ApiClient, { petId, body }: NewTrait): Promise<PersonaTrait> {
  const { data, error, response } = await api.POST("/api/pets/{pet_id}/persona-traits", {
    params: { path: { pet_id: petId } },
    body: { ...body, content: body.content.trim() },
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export async function sendTraitChange(api: ApiClient, { traitId, body }: TraitEdit): Promise<PersonaTrait> {
  const change = typeof body.content === "string" ? { ...body, content: body.content.trim() } : body;
  const { data, error, response } = await api.PATCH("/api/persona-traits/{trait_id}", {
    params: { path: { trait_id: traitId } },
    body: change,
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export async function sendTraitDeletion(api: ApiClient, { traitId }: TraitDeletion): Promise<void> {
  // A 204 has no body to read: its status is the answer.
  const { error, response } = await api.DELETE("/api/persona-traits/{trait_id}", {
    params: { path: { trait_id: traitId } },
  });
  if (!response.ok) throw apiError(response.status, error);
}

// Every write of the Ficha: sent again only when the API may not have applied it (a
// retry of an «añadir» carries its same key; an edit, a switch and a deletion set a
// value), never once its person has left, and the Ficha is read again after it.
function personaWrite<V, R>(
  queryClient: QueryClient,
  mutationKey: MutationKey,
  send: (variables: V) => Promise<R>,
) {
  return mutationOptions({
    mutationKey,
    mutationFn: (variables: V) => {
      if (!isStillWanted(queryClient, mutationKey, variables)) return Promise.reject(new LeftBehindError());
      return send(variables);
    },
    retry: retryApiWrite,
    onSettled: () => queryClient.invalidateQueries({ queryKey: PERSONA_KEY }),
  });
}

export function addTraitMutation(api: ApiClient, queryClient: QueryClient) {
  return personaWrite(queryClient, ["persona", "add"], (trait: NewTrait) => sendNewTrait(api, trait));
}

export function changeTraitMutation(api: ApiClient, queryClient: QueryClient) {
  return personaWrite(queryClient, ["persona", "change"], (edit: TraitEdit) => sendTraitChange(api, edit));
}

export function deleteTraitMutation(api: ApiClient, queryClient: QueryClient) {
  return personaWrite(queryClient, ["persona", "delete"], (deletion: TraitDeletion) =>
    sendTraitDeletion(api, deletion),
  );
}
