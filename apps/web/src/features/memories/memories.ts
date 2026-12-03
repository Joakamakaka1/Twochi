import { mutationOptions, queryOptions } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import {
  ApiError,
  apiError,
  errorKind,
  isAuthFailure,
  isStillWanted,
  LeftBehindError,
  retryApiRead,
  retryApiWrite,
  texts,
} from "../../shared";
import type { ApiClient, Memories, Memory, MemoryVisibility } from "../../shared";

// The caller's own memories and what their partner shared with their pet: the API never
// sends the partner's private ones. Another person's are dropped with the rest of the cache
// at sign-out.
export const MEMORIES_KEY = ["memories"] as const;

export async function readMemories(api: ApiClient): Promise<Memories> {
  const { data, error, response } = await api.GET("/api/memories");
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export function memoriesQuery(api: ApiClient) {
  return queryOptions({ queryKey: MEMORIES_KEY, queryFn: () => readMemories(api), retry: retryApiRead });
}

/** Who reads the memory from now on: `couple` shares it, `speaker` takes it back. */
export interface VisibilityChange {
  id: string;
  visibility: MemoryVisibility;
}

/** The memory to forget: only the id travels, and the API says what went with it. */
export interface Forgetting {
  id: string;
}

export async function sendForgetting(api: ApiClient, { id }: Forgetting): Promise<void> {
  // A 204 has no body to read: its status is the answer.
  const { error, response } = await api.DELETE("/api/memories/{memory_id}", {
    params: { path: { memory_id: id } },
  });
  if (!response.ok) throw apiError(response.status, error);
}

export async function sendVisibility(api: ApiClient, change: VisibilityChange): Promise<Memory> {
  const { data, error, response } = await api.PATCH("/api/memories/{memory_id}", {
    params: { path: { memory_id: change.id } },
    body: { visibility: change.visibility },
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

/**
 * The memories with this one as the API stored it, where the person's own list had it. What
 * the partner shared is read only and never changes here, and a memory the list did not have
 * is not added: the next reading says what is there.
 */
export function withMemory(data: Memories, stored: Memory): Memories {
  return { ...data, mine: data.mine.map((each) => (each.id === stored.id ? stored : each)) };
}

/** The person's own list without this memory. What the partner shared never changes here. */
export function withoutMemory(data: Memories, id: string): Memories {
  return { ...data, mine: data.mine.filter((each) => each.id !== id) };
}

const CHANGE_KEY = ["memories", "visibility"] as const;
const FORGET_KEY = ["memories", "forget"] as const;

// Each change waits for the API's answer before the list shows it: the status region says
// what the API stored, never what was only asked. One at a time, in the order tapped. A
// change sets a value, so sending it again is safe. A memory that was not the caller's to
// change (retired meanwhile) is read again, so the list shows what is there.
export function visibilityMutation(api: ApiClient, queryClient: QueryClient) {
  return mutationOptions({
    mutationKey: CHANGE_KEY,
    scope: { id: "memories" },
    mutationFn: (change: VisibilityChange) => {
      if (!isStillWanted(queryClient, CHANGE_KEY, change)) return Promise.reject(new LeftBehindError());
      return sendVisibility(api, change);
    },
    retry: retryApiWrite,
    onSuccess: (stored) => {
      // Nothing to write once the person has left: the next one's cache is theirs.
      queryClient.setQueryData<Memories>(MEMORIES_KEY, (data) => (data === undefined ? data : withMemory(data, stored)));
    },
    onError: async (error) => {
      if (error instanceof ApiError && error.status === 404) await queryClient.invalidateQueries({ queryKey: MEMORIES_KEY });
    },
  });
}

// Forgetting waits for the API as well, one change at a time with sharing (the same scope):
// the list shows it gone only once the API said so. The API also retires the memories that
// came from the same messages, which this list cannot know, so it is read again. Forgetting
// sets a state, so sending it again is safe (a repeated deletion answers 204 as the first). A
// memory that is not the caller's to forget gets a 404, and the list is read again then.
export function forgetMutation(api: ApiClient, queryClient: QueryClient) {
  return mutationOptions({
    mutationKey: FORGET_KEY,
    scope: { id: "memories" },
    mutationFn: (forgetting: Forgetting) => {
      if (!isStillWanted(queryClient, FORGET_KEY, forgetting)) return Promise.reject(new LeftBehindError());
      return sendForgetting(api, forgetting);
    },
    retry: retryApiWrite,
    onSuccess: (_nothing, { id }) => {
      // Nothing to write once the person has left: the next one's cache is theirs.
      queryClient.setQueryData<Memories>(MEMORIES_KEY, (data) => (data === undefined ? data : withoutMemory(data, id)));
    },
    onSettled: async (_nothing, error) => {
      if (error === null || (error instanceof ApiError && error.status === 404)) {
        await queryClient.invalidateQueries({ queryKey: MEMORIES_KEY });
      }
    },
  });
}

/** What the screen has to show: the memories, or why it has none yet. */
export type MemoriesState =
  | { kind: "loading" }
  | { kind: "failed"; message: string; retrying: boolean }
  | { kind: "ready"; memories: Memories };

/** One of the person's own memories: what it says, who reads it and what its button does. */
export interface MemoryRow {
  id: string;
  content: string;
  state: string;
  toggle: { to: MemoryVisibility; label: string; name: string };
  // Forgetting asks first: the button, what it is called for a screen reader and the question.
  forget: { label: string; name: string; question: string; hint: string };
}

/** A memory the partner shared: the sentence, nothing to change. */
export interface SharedRow {
  id: string;
  content: string;
}

/**
 * The person's own memories, in the order the API gave (newest first), each with its button.
 * `petName` is the pet they care for, the one that forgets, or null while it is not known.
 */
export function rowsOfMine(memories: readonly Memory[], petName: string | null = null): MemoryRow[] {
  return memories.map((each) => ({
    id: each.id,
    content: each.content,
    ...(each.visibility === "couple"
      ? {
          state: texts.memories.states.shared,
          toggle: { to: "speaker", label: texts.memories.unshare, name: texts.memories.unshareNamed(each.content) },
        }
      : {
          state: texts.memories.states.private,
          toggle: { to: "couple", label: texts.memories.share, name: texts.memories.shareNamed(each.content) },
        }),
    forget: {
      label: texts.memories.forget,
      name: texts.memories.forgetNamed(each.content),
      question: texts.memories.forgetQuestion(each.content),
      hint: texts.memories.forgetHint(petName),
    },
  }));
}

export function rowsSharedWithMyPet(memories: readonly Memory[]): SharedRow[] {
  return memories.map((each) => ({ id: each.id, content: each.content }));
}

/** What the status region says once the change is stored. */
export function visibilityNotice(visibility: MemoryVisibility): string {
  return visibility === "couple" ? texts.memories.notices.shared : texts.memories.notices.unshared;
}

/** What the status region says once a memory is forgotten: who no longer remembers it. */
export function forgottenNotice(petName: string | null): string {
  return texts.memories.notices.forgotten(petName);
}

/**
 * Why the last change did not save, or null: the memory is no longer the caller's to change,
 * or the failure by kind. After an auth failure the gate takes over.
 */
export function writeFailure(error: unknown): string | null {
  if (error === null || error === undefined || isAuthFailure(error)) return null;
  if (error instanceof ApiError && error.status === 404) return texts.memories.gone;
  return texts.errors[errorKind(error)];
}
