"use client";

import React from "react";
import { Check } from "lucide-react";

// Where the customer is, and how much is left.
//
// The old assistant showed none of this. That was tolerable for the first two
// steps and actively unfair at the third: the photograph is taken inside a
// window the server holds open, and running out of it closes the complaint. A
// customer who did not know a timer was coming is the one most likely to lose
// their attempt to it.

export const STEPS = [
  { key: "what", label: "What happened" },
  { key: "which", label: "Which item" },
  { key: "photo", label: "Photograph" },
  { key: "decision", label: "Decision" },
] as const;

/** Maps a conversation step to a position on the rail. */
export function railIndex(step: string | undefined, ended: boolean): number {
  if (ended) return 3;
  switch (step) {
    case "AWAITING_CATEGORY":
      return 0;
    case "AWAITING_ITEM":
    case "AWAITING_FOLLOWUP":
    // Retired in favour of the combined item step, but a conversation left
    // mid-flight by the older flow still reports it.
    case "AWAITING_DESCRIPTION":
      return 1;
    case "AWAITING_PHOTO":
      return 2;
    default:
      return 3;
  }
}

export default function StepRail({ current }: { current: number }) {
  return (
    <ol className="flex items-center gap-2xs sm:gap-2">
      {STEPS.map((step, i) => {
        const done = i < current;
        const active = i === current;
        return (
          <li key={step.key} className="flex items-center gap-2xs sm:gap-2 min-w-0">
            <span
              className={`grid place-items-center w-6 h-6 shrink-0 rounded-full border text-sm
                ${
                  done
                    ? "bg-paper text-forest border-paper"
                    : active
                    ? "border-paper text-paper"
                    : "border-paper/35 text-paper/45"
                }`}
              aria-hidden="true"
            >
              {done ? <Check className="w-3.5 h-3.5" /> : i + 1}
            </span>
            <span
              className={`hidden sm:inline truncate ${
                active ? "text-paper" : done ? "text-paper/75" : "text-paper/45"
              }`}
            >
              {step.label}
              {active && <span className="sr-only"> (current step)</span>}
            </span>
            {i < STEPS.length - 1 && (
              <span
                aria-hidden="true"
                className={`w-4 sm:w-8 h-px shrink-0 ${
                  done ? "bg-paper/70" : "bg-paper/25"
                }`}
              />
            )}
          </li>
        );
      })}
    </ol>
  );
}
