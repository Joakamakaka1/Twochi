import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { useApi } from "../../shared";
import {
  addSampleMutation,
  addTraitMutation,
  changeTraitMutation,
  cleanSampleText,
  cleanTraitText,
  deleteSampleMutation,
  deleteTraitMutation,
  personaQuery,
  savedNotice,
  writeFailure,
} from "./persona";
import type { NewSample, NewTrait, SampleDeletion, TraitDeletion, TraitEdit } from "./persona";

// How long a saved notice stays on the screen, for whoever does not hear it.
const NOTICE_MS = 6000;

export function usePersona() {
  return useQuery(personaQuery(useApi()));
}

/**
 * The Ficha's writes; `failure` says why the last one did not save, or null, and `notice`
 * what the last one saved (announced as a status), or null.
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
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => {
    if (notice === null) return;
    const timer = setTimeout(() => {
      setNotice(null);
    }, NOTICE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [notice]);
  return {
    // A new write clears what the last one said.
    add: async (trait: NewTrait) => {
      setNotice(null);
      const stored = await add.mutateAsync(trait);
      setNotice(savedNotice("traitAdded", cleanTraitText(trait.body.content)));
      return stored;
    },
    // For a switch: whether the pet may use the trait.
    change: (edit: TraitEdit, content: string) => {
      setNotice(null);
      change.mutate(edit, {
        onSuccess: () => {
          setNotice(savedNotice(edit.body.is_active === true ? "traitOn" : "traitOff", content));
        },
      });
    },
    // For an edit, whose editor closes only once the API has stored it.
    changeAsync: async (edit: TraitEdit) => {
      setNotice(null);
      const stored = await change.mutateAsync(edit);
      setNotice(savedNotice("traitEdited", stored.content));
      return stored;
    },
    // Deleting a trait makes room: a refused «añadir» for lack of it stops showing.
    // It settles once the API answers, so the caller knows where the focus goes.
    remove: async (deletion: TraitDeletion, content: string) => {
      setNotice(null);
      await remove.mutateAsync(deletion);
      add.reset();
      setNotice(savedNotice("traitDeleted", content));
    },
    addSample: async (sample: NewSample) => {
      setNotice(null);
      const stored = await addSample.mutateAsync(sample);
      setNotice(savedNotice("sampleAdded", cleanSampleText(sample.body.content)));
      return stored;
    },
    // Deleting a sample makes room: a refused «añadir» for lack of it stops showing.
    removeSample: async (deletion: SampleDeletion, content: string) => {
      setNotice(null);
      await removeSample.mutateAsync(deletion);
      addSample.reset();
      setNotice(savedNotice("sampleDeleted", content));
    },
    failure: writeFailure(failure),
    notice,
  };
}
