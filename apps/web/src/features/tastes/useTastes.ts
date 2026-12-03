import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorKind, isAuthFailure, texts, useApi, useNotice } from "../../shared";
import type { TasteRating } from "../../shared";
import { rateTasteMutation, tasteSaved, tastesQuery } from "./tastes";

export function useTastes() {
  return useQuery(tastesQuery(useApi()));
}

/**
 * Rate one item. `failure` says why the last rating did not save (after an auth failure the
 * gate takes over, so nothing), or is null; what each rating saved is said to the app's
 * notice, announced as a status.
 */
export function useRateTaste() {
  const queryClient = useQueryClient();
  const say = useNotice();
  const mutation = useMutation({
    ...rateTasteMutation(useApi(), queryClient),
    onSuccess: (stored) => {
      say(tasteSaved(stored));
    },
  });
  return {
    // A new rating clears what the last one said, so the same one is announced again once stored.
    rate: (rating: TasteRating) => {
      say(null);
      mutation.mutate(rating);
    },
    failure: mutation.isError && !isAuthFailure(mutation.error) ? texts.errors[errorKind(mutation.error)] : null,
  };
}
