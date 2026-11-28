import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { isAuthFailure, useApi } from "../../shared";
import {
  addSampleMutation,
  addTraitMutation,
  changeTraitMutation,
  deleteSampleMutation,
  deleteTraitMutation,
  personaQuery,
} from "./persona";

export function usePersona() {
  return useQuery(personaQuery(useApi()));
}

/** The Ficha's writes; `failed` says the last one did not save (after an auth failure the gate takes over). */
export function usePersonaWrites() {
  const api = useApi();
  const queryClient = useQueryClient();
  const add = useMutation(addTraitMutation(api, queryClient));
  const change = useMutation(changeTraitMutation(api, queryClient));
  const remove = useMutation(deleteTraitMutation(api, queryClient));
  const addSample = useMutation(addSampleMutation(api, queryClient));
  const removeSample = useMutation(deleteSampleMutation(api, queryClient));
  const failure = [add, change, remove, addSample, removeSample].find((mutation) => mutation.isError)?.error;
  return {
    add: add.mutateAsync,
    change: change.mutate,
    // For an edit, whose editor closes only once the API has stored it.
    changeAsync: change.mutateAsync,
    remove: remove.mutate,
    addSample: addSample.mutateAsync,
    removeSample: removeSample.mutate,
    failed: failure !== undefined && !isAuthFailure(failure),
  };
}
