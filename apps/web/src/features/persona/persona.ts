import { mutationOptions, queryOptions } from "@tanstack/react-query";
import type { MutationKey, QueryClient } from "@tanstack/react-query";

import { apiError, isStillWanted, LeftBehindError, retryApiRead, retryApiWrite, texts } from "../../shared";
import type {
  ApiClient,
  NewTraitBody,
  Persona,
  PersonaSide,
  PersonaTrait,
  Perspective,
  TraitAction,
  TraitCategory,
  TraitChange,
} from "../../shared";

// The caller's own Ficha. Another person's is dropped with the rest of the cache at sign-out.
export const PERSONA_KEY = ["persona"] as const;

// The order the Ficha shows the groups in: the order of their names. What may be
// written, and what may be done with each trait, comes from the API.
const SHOWN_ORDER = Object.keys(texts.persona.categories) as TraitCategory[];

export async function readPersona(api: ApiClient): Promise<Persona> {
  const { data, error, response } = await api.GET("/api/personas/me");
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export function personaQuery(api: ApiClient) {
  return queryOptions({ queryKey: PERSONA_KEY, queryFn: () => readPersona(api), retry: retryApiRead });
}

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

function groups(traits: readonly PersonaTrait[]): TraitGroup[] {
  return SHOWN_ORDER.map((category) => ({
    category,
    title: texts.persona.categories[category],
    rows: traits.filter((trait) => trait.category === category).map(row),
  })).filter((group) => group.rows.length > 0);
}

// The action is the API's. The notes only say in words what the trait shows: a sensitive
// topic of one's own, or a trait one wrote that the partner switched off.
function row(trait: PersonaTrait): TraitRow {
  let note: string | null = null;
  if (trait.action === "edit" && trait.category === "sensitive") note = texts.persona.sensitiveNote;
  else if (trait.action === "edit" && !trait.is_active) note = texts.persona.switchedOffByPartner;
  return { trait, action: trait.action, note };
}

function section(id: TraitSection["id"], add: TraitSection["add"], traits: readonly PersonaTrait[]): TraitSection {
  return { id, title: texts.persona.sections[id], add, groups: groups(traits), empty: texts.persona.empty[id] };
}

function adding(side: PersonaSide): TraitSection["add"] {
  return side.pet_id === null || side.add_categories === null
    ? null
    : { petId: side.pet_id, categories: side.add_categories };
}

/**
 * The Ficha's two tabs. «Cómo soy yo»: what the caller says of themselves, which they
 * edit, and what their partner says of them, which they may switch off. «Cómo te veo»:
 * what the caller says of their partner, which they edit (and see if it was switched
 * off), and what the partner says of themselves, read only. The perspective only
 * places each trait; what may be done with it and what may be added come from the API.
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
        section("mine", adding(me), of(me.traits, "self")),
        section("aboutMeByPartner", null, of(me.traits, "partner")),
      ],
    },
    {
      id: "partner",
      label: texts.persona.tabs.partner,
      sections: [
        section("aboutPartnerByMe", adding(partner), of(partner.traits, "partner")),
        section("aboutPartnerByThem", null, of(partner.traits, "self")),
      ],
    },
  ];
}

/** Until the pets are born, the Ficha shows with the usual notice and nowhere to write. */
export function personaNotice(persona: Persona): string | null {
  return persona.about_me.pet_id === null ? texts.care.petArrivesWithPartner : null;
}

// Every kind of line break: tab, CR, LF, NEL and the Unicode line and paragraph
// separators. They become a space.
const LINE_BREAKS = /[\t\r\n\u0085\u2028\u2029]+/g;
// What the API refuses and nobody would see: C0 and C1 controls, DEL, zero-width marks
// and direction controls (apps/api, TraitContent). They are dropped.
// eslint-disable-next-line no-control-regex -- matching control characters is the point
const HIDDEN = /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/g;

/**
 * A text as it is sent: on one line and without invisible characters, so a pasted one
 * never ends in a 422, and trimmed.
 */
export function cleanTraitText(text: string): string {
  return text.replace(LINE_BREAKS, " ").replace(HIDDEN, "").trim();
}

/** Why a draft cannot be saved yet, or null: counted in characters, as the API counts. */
export function draftProblem(text: string, maxLength: number): string | null {
  // Code points, as Python's len and Postgres's char_length count: not UTF-16 units.
  const characters = Array.from(cleanTraitText(text)).length;
  if (characters === 0) return texts.persona.draftProblems.empty;
  if (characters > maxLength) return texts.persona.draftProblems.too_long(maxLength);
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
    body: { ...body, content: cleanTraitText(body.content) },
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export async function sendTraitChange(api: ApiClient, { traitId, body }: TraitEdit): Promise<PersonaTrait> {
  const change = typeof body.content === "string" ? { ...body, content: cleanTraitText(body.content) } : body;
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
