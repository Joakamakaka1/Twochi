import { useEffect, useRef, useState } from "react";

const FEEDBACK_MS = 4000;

// Copies text to the clipboard and says how it went for a few seconds.
export function useCopy(text: string) {
  const [outcome, setOutcome] = useState<"copied" | "failed" | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
    },
    [],
  );

  async function copy() {
    let result: "copied" | "failed" = "copied";
    try {
      // Missing outside secure contexts, and refused without permission.
      await navigator.clipboard.writeText(text);
    } catch {
      result = "failed";
    }
    window.clearTimeout(timer.current);
    setOutcome(result);
    timer.current = window.setTimeout(() => {
      setOutcome(null);
    }, FEEDBACK_MS);
  }

  return { outcome, copy };
}
