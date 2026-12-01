import type { CareActionResult, Need } from "../../shared";
import { NEEDS } from "./needBars";

/** A need the care raised, with the whole number Casa shows after its «+». */
export interface NeedRaise {
  need: Need;
  amount: number;
}

/**
 * The needs a care action raised, from the deltas the engine answered with, in the order
 * Casa draws the needs. What dropped, did not move or rounds to nothing is left out.
 */
export function needRaises(deltas: CareActionResult["deltas"]): NeedRaise[] {
  return NEEDS.flatMap((need) => {
    const amount = Math.round(deltas[need] ?? 0);
    return amount > 0 ? [{ need, amount }] : [];
  });
}
