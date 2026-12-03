import { mutationOptions, queryOptions } from "@tanstack/react-query";
import type { MutationKey, QueryClient } from "@tanstack/react-query";

import {
  ApiError,
  apiError,
  dropInvisible,
  hasSomethingToRead,
  errorKind,
  isAuthFailure,
  isStillWanted,
  JOINER,
  LeftBehindError,
  retryApiRead,
  retryApiWrite,
  texts,
} from "../../shared";
import type {
  ApiClient,
  NewStyleSampleBody,
  NewTraitBody,
  Persona,
  PersonaSide,
  PersonaTrait,
  Perspective,
  StyleSample,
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

/**
 * A text as it is sent: on one line and without invisible characters, so a pasted one
 * never ends in a 422, and trimmed.
 */
export function cleanTraitText(text: string): string {
  return dropInvisible(text.replace(LINE_BREAKS, " ")).trim();
}

/** Why a draft cannot be saved yet, or null: counted in characters, as the API counts. */
export function draftProblem(text: string, maxLength: number): string | null {
  // Code points, as Python's len and Postgres's char_length count: not UTF-16 units.
  const clean = cleanTraitText(text);
  if (!hasSomethingToRead(clean)) return texts.persona.draftProblems.empty;
  const characters = Array.from(clean).length;
  if (characters > maxLength) return texts.persona.draftProblems.too_long(maxLength);
  return null;
}

/** A trait to add on a pet. Its key is made once per «añadir» and goes with every retry. */
export interface NewTrait {
  petId: string;
  body: NewTraitBody;
}

/**
 * Whether the API stored a trait the person sent from a draft box: the box empties only
 * then. Refused (the trait cap, say), it is left as it is, so nothing they wrote is lost.
 */
export async function wasStored(write: Promise<unknown>): Promise<boolean> {
  try {
    await write;
    return true;
  } catch {
    return false;
  }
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

// Style samples (GLOSSARY.md, «Muestra de estilo»): real messages of one's own, which
// only their author sees, and what the Ficha still needs for a good voice (TWO-63).

export interface VoiceMissing {
  done: boolean;
  // One line for each thing still missing, or what the Ficha says once nothing is.
  lines: string[];
}

/**
 * What is missing for the pet to sound like its person: traits of one's own that are
 * not sensitive topics, and style samples, against what the API recommends. Nothing
 * until the pet is born.
 */
export function missingForVoice(persona: Persona): VoiceMissing | null {
  if (persona.about_me.pet_id === null) return null;
  const ownTraits = persona.about_me.traits.filter(
    (trait) => trait.perspective === "self" && trait.action === "edit" && trait.category !== "sensitive",
  ).length;
  const traitsLeft = persona.own_traits_recommended - ownTraits;
  const samplesLeft = persona.style_samples_recommended - persona.style_samples.length;
  const lines = [
    ...(traitsLeft > 0 ? [texts.persona.missing.traits(traitsLeft)] : []),
    ...(samplesLeft > 0 ? [texts.persona.missing.samples(samplesLeft)] : []),
  ];
  return lines.length === 0 ? { done: true, lines: [texts.persona.missing.done] } : { done: false, lines };
}

export interface SampleSection {
  // Where «añadir» writes; null before the pet is born or once there is no room.
  add: { petId: string } | null;
  samples: StyleSample[];
  // What to paste and how many there are; null before the pet is born, when
  // nothing should invite to paste.
  hint: string | null;
  count: string | null;
  // Why there is nowhere to add, once it holds as many as fit; else null.
  full: string | null;
  maxLength: number;
}

/** The caller's own style samples, in the order pasted, and whether another fits. */
export function styleSamplesSection(persona: Persona): SampleSection {
  const petId = persona.about_me.pet_id;
  const max = persona.style_sample_max_count;
  const full = persona.style_samples.length >= max;
  return {
    add: petId === null || full ? null : { petId },
    samples: persona.style_samples,
    hint: petId === null ? null : texts.persona.samples.hint,
    count: petId === null ? null : texts.persona.samples.count(persona.style_samples.length, max),
    full: petId !== null && full ? texts.persona.samples.full(max) : null,
    maxLength: persona.style_sample_max_length,
  };
}

/**
 * A pasted message as it is sent: on one line, without invisible characters but the
 * joiner inside emoji, which the API takes in a sample, and trimmed.
 */
export function cleanSampleText(text: string): string {
  return dropInvisible(text.replace(LINE_BREAKS, " "), JOINER).trim();
}

/** Why a sample cannot be saved yet, or null: counted in characters, as the API counts. */
export function sampleDraftProblem(text: string, maxLength: number): string | null {
  const clean = cleanSampleText(text);
  if (!hasSomethingToRead(clean)) return texts.persona.samples.draftProblems.empty;
  if (Array.from(clean).length > maxLength) return texts.persona.samples.draftProblems.too_long(maxLength);
  return null;
}

/** A sample to add on the pet that represents the caller; its key goes with every retry. */
export interface NewSample {
  petId: string;
  body: NewStyleSampleBody;
}

export interface SampleDeletion {
  sampleId: string;
}

export async function sendNewStyleSample(api: ApiClient, { petId, body }: NewSample): Promise<StyleSample> {
  const { data, error, response } = await api.POST("/api/pets/{pet_id}/style-samples", {
    params: { path: { pet_id: petId } },
    body: { ...body, content: cleanSampleText(body.content) },
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export async function sendStyleSampleDeletion(api: ApiClient, { sampleId }: SampleDeletion): Promise<void> {
  const { error, response } = await api.DELETE("/api/style-samples/{sample_id}", {
    params: { path: { sample_id: sampleId } },
  });
  if (!response.ok) throw apiError(response.status, error);
}

/**
 * What the Ficha says when a write did not save: that the traits or the samples are
 * full, when that is why, or the usual failure; nothing after an auth failure, when the gate takes over.
 */
export function writeFailure(error: unknown): string | null {
  if (error === undefined || error === null || isAuthFailure(error)) return null;
  if (error instanceof ApiError && error.code === "traits_full") return texts.persona.traitsFullFailure;
  if (error instanceof ApiError && error.code === "style_samples_full") return texts.persona.samples.fullFailure;
  return texts.errors[errorKind(error)];
}

export function addSampleMutation(api: ApiClient, queryClient: QueryClient) {
  return personaWrite(queryClient, ["persona", "addSample"], (sample: NewSample) => sendNewStyleSample(api, sample));
}

export function deleteSampleMutation(api: ApiClient, queryClient: QueryClient) {
  return personaWrite(queryClient, ["persona", "deleteSample"], (deletion: SampleDeletion) =>
    sendStyleSampleDeletion(api, deletion),
  );
}

// What the Ficha's tabs show, top to bottom (TWO-109). The traits and the samples come
// first, since they matter most for the pet's voice; the tastes, folded, come after them.
export type PanelBlock = TraitSection["id"] | "missing" | "mirror" | "samples" | "tastes";

const PANELS: Record<PersonaTab["id"], readonly PanelBlock[]> = {
  me: ["missing", "mirror", "mine", "samples", "aboutMeByPartner", "tastes"],
  partner: ["aboutPartnerByMe", "aboutPartnerByThem"],
};

/** The blocks of a tab in the order the Ficha shows them. */
export function panelBlocks(tabId: PersonaTab["id"]): PanelBlock[] {
  return [...PANELS[tabId]];
}

/**
 * Where the focus goes once an item of a list is removed, so it never falls to `<body>`:
 * the item after it, else the one before it, else null (the list's heading).
 */
export function removalFocus(ids: readonly string[], removedId: string): string | null {
  const at = ids.indexOf(removedId);
  if (at === -1) return null;
  return ids[at + 1] ?? ids[at - 1] ?? null;
}

/**
 * The tab the keyboard moves to, in the pattern of ARIA's tabs: the arrows move to the next
 * or previous (wrapping around), Home and End to the first and the last. Null for any
 * other key, or a tab that is not in the list.
 */
export function tabAfterKey<Id extends string>(ids: readonly Id[], current: Id, key: string): Id | null {
  const at = ids.indexOf(current);
  if (at === -1) return null;
  const last = ids.length - 1;
  switch (key) {
    case "ArrowRight":
      return ids[at === last ? 0 : at + 1] ?? null;
    case "ArrowLeft":
      return ids[at === 0 ? last : at - 1] ?? null;
    case "Home":
      return ids[0] ?? null;
    case "End":
      return ids[last] ?? null;
    default:
      return null;
  }
}

export type SavedKind =
  | "traitAdded"
  | "traitEdited"
  | "traitDeleted"
  | "traitOn"
  | "traitOff"
  | "sampleAdded"
  | "sampleDeleted";

// A text longer than this is cut in the notice: it floats over the screen, and the whole of
// what was saved is in the list.
const NOTICE_TEXT_MAX = 60;

/**
 * What the Ficha announces once a write is saved, with the text it was about. The text goes
 * without quotation marks of its own (it may have its guillemets, and they would nest), and
 * a long one is cut with an ellipsis.
 */
export function savedNotice(kind: SavedKind, content: string): string {
  const characters = Array.from(content);
  const shown =
    characters.length > NOTICE_TEXT_MAX ? `${characters.slice(0, NOTICE_TEXT_MAX).join("").trimEnd()}…` : content;
  return texts.persona.saved[kind](shown);
}

/**
 * Where the focus goes when a trait's editor opens or closes: to its field once «Editar» opens
 * it, back to «Editar» when «Guardar» or «Cancelar» close it, and nowhere while it stays as it
 * is (a trait drawn for the first time takes nothing from where the person is).
 */
export function editorFocus(wasEditing: boolean, isEditing: boolean): "field" | "edit" | null {
  if (!wasEditing && isEditing) return "field";
  if (wasEditing && !isEditing) return "edit";
  return null;
}
