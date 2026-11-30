import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi } from "../../shared";
import {
  addSampleMutation,
  addTraitMutation,
  changeTraitMutation,
  deleteSampleMutation,
  deleteTraitMutation,
  personaQuery,
  writeFailure,
} from "./persona";
import type { SampleDeletion, TraitDeletion } from "./persona";

export function usePersona() {
  return useQuery(personaQuery(useApi()));
}

/** The Ficha's writes; `failure` says why the last one did not save, or null. */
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
    // Deleting a trait makes room: a refused «añadir» for lack of it stops showing.
    remove: (deletion: TraitDeletion) => {
      remove.mutate(deletion, {
        onSuccess: () => {
          add.reset();
        },
      });
    },
    addSample: addSample.mutateAsync,
    // Deleting a sample makes room: a refused «añadir» for lack of it stops showing.
    removeSample: (deletion: SampleDeletion) => {
      removeSample.mutate(deletion, {
        onSuccess: () => {
          addSample.reset();
        },
      });
    },
    failure: writeFailure(failure),
  };
}
