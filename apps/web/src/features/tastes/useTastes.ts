import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { errorKind, isAuthFailure, texts, useApi } from "../../shared";
import { rateTasteMutation, tasteSaved, tastesQuery } from "./tastes";

// How long a saved notice stays on the screen, for whoever does not hear it.
const NOTICE_MS = 6000;

export function useTastes() {
  return useQuery(tastesQuery(useApi()));
}

/**
 * Rate one item. `failure` says why the last rating did not save (after an auth failure the
 * gate takes over, so nothing), and `saved` what it saved, announced as a status; each is
 * null otherwise.
 */
export function useRateTaste() {
  const queryClient = useQueryClient();
  const mutation = useMutation(rateTasteMutation(useApi(), queryClient));
  const { isSuccess, reset } = mutation;
  useEffect(() => {
    if (!isSuccess) return;
    const timer = setTimeout(reset, NOTICE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [isSuccess, mutation.data, reset]);
  return {
    rate: mutation.mutate,
    failure: mutation.isError && !isAuthFailure(mutation.error) ? texts.errors[errorKind(mutation.error)] : null,
    saved: mutation.isSuccess ? tasteSaved(mutation.data) : null,
  };
}
