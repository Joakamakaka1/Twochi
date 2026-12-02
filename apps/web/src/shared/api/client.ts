import { onlineManager } from "@tanstack/react-query";
import type { MutationKey, QueryClient } from "@tanstack/react-query";
import { createApiClient } from "@twochi/api-client";
import type { ApiClient, components } from "@twochi/api-client";

import { ApiError, isAuthFailure, NetworkError, toNetworkError } from "./errors";
import { withReadTimeout } from "./readTimeout";
import { createSignedFetch } from "./signedFetch";
import type { FetchLike, TokenSource } from "./signedFetch";

export type { ApiClient, Home, Pet } from "@twochi/api-client";

type Schemas = components["schemas"];
export type ActivityKey = Schemas["ActivityKey"];
export type Affinity = Schemas["Affinity"];
export type CareAction = Schemas["CareAction"];
export type CareActionResult = Schemas["CareActionOut"];
export type FoodKey = Schemas["FoodKey"];
// Every item of the catalogue: the contract keeps foods and activities apart.
export type ItemKey = FoodKey | ActivityKey;
export type Mood = Schemas["Mood"];
export type Need = Schemas["Need"];
export type Rejection = Schemas["Rejection"];
// The caller's own tastes (ADR 0015), and one rating of an item.
export type Tastes = Schemas["TastesOut"];
export type TasteRating = Schemas["TasteOut"];
// The Ficha: both tabs as the caller sees them, and one trait.
export type Persona = Schemas["PersonaOut"];
export type PersonaTrait = Schemas["TraitOut"];
export type Perspective = Schemas["Perspective"];
export type PersonaSide = Schemas["PersonaSideOut"];
export type TraitAction = Schemas["TraitAction"];
export type TraitCategory = Schemas["TraitCategory"];
export type TraitChange = Schemas["TraitChangeIn"];
export type NewTraitBody = Schemas["TraitIn"];
// A style sample of the caller's own, and one to add.
export type StyleSample = Schemas["StyleSampleOut"];
export type NewStyleSampleBody = Schemas["StyleSampleIn"];
// The chat: the pet's clips and emotions (one list, from the engine), a turn and the
// open conversation.
export type Animation = Schemas["Animation"];
export type Emotion = Schemas["Emotion"];
export type Turn = Schemas["TurnOut"];
export type TurnBody = Schemas["TurnIn"];
export type ChatMessage = Schemas["MessageOut"];
export type ChatMessages = Schemas["MessagesOut"];
// Recuerdos: the caller's memories and what their partner shared with their pet, a memory
// and who may read it.
export type Memories = Schemas["MemoriesOut"];
export type Memory = Schemas["MemoryOut"];
export type MemoryVisibility = Schemas["Visibility"];

export interface ApiOptions {
  // Origin that serves /api: the page's own, in production and behind Vite's proxy.
  baseUrl: string;
  baseFetch?: FetchLike;
  // How long a read waits for an answer; the tests shorten it.
  readTimeoutMs?: number;
}

// Query assumes a network until the browser announces a change, so a page opened offline would
// take its failures for the server's. A failed request on a browser that says it is offline is the
// proof: Query is told, and reads again by itself when the network is back.
export function deviceIsOnline(): boolean {
  if ("onLine" in navigator && !navigator.onLine) onlineManager.setOnline(false);
  return onlineManager.isOnline();
}

// The network's failures come out as NetworkError, told apart by whether the device is online.
function reportingNetworkFailures(baseFetch: FetchLike = (request) => fetch(request)): FetchLike {
  return async (request) => {
    try {
      return await baseFetch(request);
    } catch (cause) {
      throw toNetworkError(cause, deviceIsOnline());
    }
  };
}

// The only way the front talks to the API: the generated client over the signed fetch. A read
// waits for the answer for a limited time, signing included (the token may need Auth), and a
// failure of the network, or that wait running out, comes out as NetworkError.
export function createApi(token: TokenSource, options: ApiOptions): ApiClient {
  const signed = createSignedFetch(token, options.baseFetch);
  return createApiClient({
    baseUrl: options.baseUrl,
    fetch: reportingNetworkFailures(withReadTimeout(signed, options.readTimeoutMs)),
  });
}

const RETRIES = 3;

// TanStack Query's own three retries, except after an auth failure (the same token would get
// the same answer, and the person would wait for nothing) and after a read that waited out its
// whole time: the person is told, and reads again with «Reintentar» instead of waiting the
// same ten seconds three more times.
export function retryApiRead(failureCount: number, error: unknown): boolean {
  if (error instanceof NetworkError && error.timedOut) return false;
  return failureCount < RETRIES && !isAuthFailure(error);
}

// A write whose person has left: the gate emptied the mutation cache, and sending it
// again would go out with the next person's token.
export class LeftBehindError extends Error {
  constructor() {
    super("The person who made this write has left");
    this.name = "LeftBehindError";
  }
}

/**
 * Whether a write is still in the mutation cache under `mutationKey`, with these very
 * `variables`. Each attempt of a write checks it first, and fails with LeftBehindError
 * when the gate has emptied the cache.
 */
export function isStillWanted(queryClient: QueryClient, mutationKey: MutationKey, variables: unknown): boolean {
  return queryClient
    .getMutationCache()
    .findAll({ mutationKey })
    .some((mutation) => mutation.state.variables === variables);
}

// A write is sent again, with its same idempotency key, only when the API may not have
// applied it: a network failure or a 5xx. A duplicate never gets a 409: it waits on the
// pet's lock and receives the stored result (ADR 0009). Any other refusal would get the
// same answer again, and a write left behind by its person is never sent again.
export function retryApiWrite(failureCount: number, error: unknown): boolean {
  if (failureCount >= RETRIES || error instanceof LeftBehindError) return false;
  return !(error instanceof ApiError) || error.status >= 500;
}
