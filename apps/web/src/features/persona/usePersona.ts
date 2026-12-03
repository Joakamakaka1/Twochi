import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi, useNotice } from "../../shared";
import {
  addSampleMutation,
  addTraitMutation,
  changeTraitMutation,
  deleteSampleMutation,
  deleteTraitMutation,
  personaQuery,
  savedNotice,
  writeFailure,
} from "./persona";
import type { NewSample, NewTrait, SampleDeletion, TraitDeletion, TraitEdit } from "./persona";

export function usePersona() {
  return useQuery(personaQuery(useApi()));
}

/**
 * The Ficha's writes; `failure` says why the last one did not save, or null. What each one
 * saved is said to the app's notice (announced as a status).
 */
export function usePersonaWrites() {
  const api = useApi();
  const queryClient = useQueryClient();
  const add = useMutation(addTraitMutation(api, queryClient));
  const change = useMutation(changeTraitMutation(api, queryClient));
  const remove = useMutation(deleteTraitMutation(api, queryClient));
  const addSample = useMutation(addSampleMutation(api, queryClient));
  const removeSample = useMutation(deleteSampleMutation(api, queryClient));
  const failure = [add, change, remove, addSample, removeSample].find((mutation) => mutation.isError)?.error;
  const say = useNotice();
  return {
    // A new write clears what the last one said.
    add: async (trait: NewTrait) => {
      say(null);
      const stored = await add.mutateAsync(trait);
      say(savedNotice("traitAdded", stored.content));
      return stored;
    },
    // For a switch: whether the pet may use the trait.
    change: (edit: TraitEdit, content: string) => {
      say(null);
      change.mutate(edit, {
        onSuccess: () => {
          say(savedNotice(edit.body.is_active === true ? "traitOn" : "traitOff", content));
        },
      });
    },
    // For an edit, whose editor closes only once the API has stored it.
    changeAsync: async (edit: TraitEdit) => {
      say(null);
      const stored = await change.mutateAsync(edit);
      say(savedNotice("traitEdited", stored.content));
      return stored;
    },
    // Deleting a trait makes room: a refused «añadir» for lack of it stops showing.
    // It settles once the API answers, so the caller knows where the focus goes.
    remove: async (deletion: TraitDeletion, content: string) => {
      say(null);
      await remove.mutateAsync(deletion);
      add.reset();
      say(savedNotice("traitDeleted", content));
    },
    addSample: async (sample: NewSample) => {
      say(null);
      const stored = await addSample.mutateAsync(sample);
      say(savedNotice("sampleAdded", stored.content));
      return stored;
    },
    // Deleting a sample makes room: a refused «añadir» for lack of it stops showing.
    removeSample: async (deletion: SampleDeletion, content: string) => {
      say(null);
      await removeSample.mutateAsync(deletion);
      addSample.reset();
      say(savedNotice("sampleDeleted", content));
    },
    failure: writeFailure(failure),
  };
}
