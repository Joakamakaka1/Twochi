import type { Pet } from "../../shared";

/** A chip of Casa's header: kept as data so what shows is decided here, not in the markup. */
export type HeaderChip = { kind: "asleep" } | { kind: "mood"; mood: Pet["mood"] };

// Which chips the header shows. The mood is always there; the state only when it is the unusual
// one: a pet awake is the normal thing and needs no chip, so the row holds one chip or two and the
// name above it is never squeezed by what the row says.
export function headerChips(pet: Pick<Pet, "asleep" | "mood">): HeaderChip[] {
  const mood: HeaderChip = { kind: "mood", mood: pet.mood };
  return pet.asleep ? [{ kind: "asleep" }, mood] : [mood];
}
