"use client";

import React, { useCallback, useRef, useState } from "react";
import { ChefHat, Bike, Frown } from "lucide-react";
import type { LucideIcon } from "lucide-react";

// The chain of custody, drawn as one real case.
//
// Three photographs of the SAME package at three moments. In this one the seal
// is intact when it leaves the kitchen and broken by the time it reaches the
// door, so comparison A is the one that changed and the claim is paid with the
// courier accountable.
//
// Showing a single worked case rather than a control panel is deliberate. The
// attribution table further down the page already teaches all three possible
// outcomes; the hero's job is to make one of them obvious in two seconds. An
// earlier version drew three identical cards, which was accurate and told a
// first-time visitor nothing.
//
// It keeps the rules the Hairline study sets out for figures that answer the
// pointer:
//
//   Hit areas do not move. The pointer is tested against each card's REST
//   position, never its drawn position. Testing the moving geometry makes a
//   card lift out from under the pointer, drop the hover, fall back and regain
//   it, which is a flicker loop.
//
//   The stroke is the only highlight. No glow, no gradient, no shadow.
//
//   Rest is designed. At rest the figure states the verdict; the pointer is
//   what breaks it down stage by stage.
//
//   Two clocks. Choosing a card is a discrete change, so it eases over 700ms.

type Stage = {
  id: string;
  who: string;
  role: string;
  what: string;
  icon: LucideIcon;
  sealed: boolean;
  // Rest positions as percentages. These are the hit-test coordinates and the
  // SVG's line endpoints, and they never change.
  left: number;
  top: number;
};

const CARD_W = 27;
const CARD_H = 46;

const STAGES: Stage[] = [
  {
    id: "dispatch",
    who: "Restaurant",
    role: "Dispatch",
    what: "photographs the sealed package before the order is allowed to leave.",
    icon: ChefHat,
    sealed: true,
    left: 1,
    top: 20,
  },
  {
    id: "delivery",
    who: "Courier",
    role: "Handover",
    what: "photographs it at the door. The seal is already broken.",
    icon: Bike,
    sealed: false,
    left: 36.5,
    top: 8,
  },
  {
    id: "complaint",
    who: "Customer",
    role: "Complaint",
    what: "photographs it on a timed live camera, in the state it arrived in.",
    icon: Frown,
    sealed: false,
    left: 72,
    top: 30,
  },
];

// Comparison A is dispatch against handover, B is handover against complaint.
const LINKS = [
  { label: "A", changed: true },
  { label: "B", changed: false },
];

const centre = (s: Stage) => ({ x: s.left + CARD_W / 2, y: s.top + CARD_H / 2 });

/** The package itself: a box, a lid seam and a seal across it. */
function Package({ sealed }: { sealed: boolean }) {
  return (
    <svg
      viewBox="0 0 40 36"
      aria-hidden="true"
      focusable="false"
      className="w-12 h-11"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
    >
      <rect x="6" y="9" width="28" height="22" rx="2.5" />
      <line x1="6" y1="17" x2="34" y2="17" strokeOpacity="0.6" />
      {sealed ? (
        // One unbroken strip across the seam.
        <rect x="17.5" y="11" width="5" height="12" rx="1" />
      ) : (
        <>
          {/* The same strip, torn in two, and the lid lifted at one corner. */}
          <path d="M17.5 23 L17.5 19.5 L22.5 18 L22.5 23" />
          <path d="M17.5 14.5 L17.5 11 L22.5 11 L22.5 13" />
          <path d="M6 9 L12 5.5" strokeOpacity="0.85" />
        </>
      )}
    </svg>
  );
}

export default function CustodyFigure() {
  const hostRef = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState<number | null>(null);

  const pick = useCallback((clientX: number) => {
    const host = hostRef.current;
    if (!host) return;
    const box = host.getBoundingClientRect();
    if (box.width === 0) return;
    const px = ((clientX - box.left) / box.width) * 100;
    let nearest = 0;
    let best = Infinity;
    STAGES.forEach((stage, i) => {
      const d = Math.abs(centre(stage).x - px);
      if (d < best) {
        best = d;
        nearest = i;
      }
    });
    setActive(nearest);
  }, []);

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const step = event.key === "ArrowRight" ? 1 : -1;
      setActive((prev) =>
        Math.min(STAGES.length - 1, Math.max(0, (prev ?? 0) + step))
      );
    }
  };

  return (
    <figure className="m-0 w-full max-w-xl">
      <div
        ref={hostRef}
        role="group"
        tabIndex={0}
        aria-label="One worked case. The same package photographed by the restaurant, the courier and the customer. The seal is intact in the first photograph and broken in the second, so the package was opened in transit. Use the arrow keys to move between stages."
        onPointerMove={(e) => pick(e.clientX)}
        onPointerLeave={() => setActive(null)}
        onKeyDown={onKeyDown}
        className="relative w-full aspect-[5/3] rounded-l"
      >
        <svg
          aria-hidden="true"
          focusable="false"
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          className="absolute inset-0 w-full h-full"
        >
          {LINKS.map((link, i) => {
            const from = centre(STAGES[i]);
            const to = centre(STAGES[i + 1]);
            return (
              <line
                key={link.label}
                className="custody__link"
                data-distance={active === null ? 0 : Math.abs(active - i)}
                x1={from.x}
                y1={from.y}
                x2={to.x}
                y2={to.y}
                stroke="var(--paper)"
                strokeOpacity={link.changed ? 0.95 : 0.3}
                strokeWidth={link.changed ? 3 : 1.5}
                strokeDasharray={link.changed ? "none" : "4 4"}
                vectorEffect="non-scaling-stroke"
              />
            );
          })}
        </svg>

        {/* What each comparison concluded, on the line it belongs to. */}
        {LINKS.map((link, i) => {
          const from = centre(STAGES[i]);
          const to = centre(STAGES[i + 1]);
          return (
            <span
              key={`label-${link.label}`}
              aria-hidden="true"
              className="custody__glyph absolute -translate-x-1/2 -translate-y-1/2 text-center"
              style={{
                left: `${(from.x + to.x) / 2}%`,
                top: `${(from.y + to.y) / 2 - 9}%`,
              }}
            >
              <span className="figure-mono text-sm text-paper">
                {link.label}
              </span>
              <span
                className={`block text-xs ${
                  link.changed ? "text-paper" : "text-paper/55"
                }`}
              >
                {link.changed ? "changed" : "same"}
              </span>
            </span>
          );
        })}

        {STAGES.map((stage, i) => {
          const isLit = active === i;
          const Icon = stage.icon;
          return (
            <div
              key={stage.id}
              className="custody__node absolute"
              data-distance={active === null ? 0 : Math.abs(active - i)}
              style={{
                left: `${stage.left}%`,
                top: `${stage.top}%`,
                width: `${CARD_W}%`,
                height: `${CARD_H}%`,
                transform: isLit ? "translateY(-6%)" : "none",
              }}
            >
              <div
                className="custody__plate w-full h-full rounded-m bg-forest-deep
                           flex flex-col items-center justify-center gap-1 px-1 text-paper"
                style={{
                  borderWidth: isLit ? 2 : 1,
                  borderStyle: "solid",
                  borderColor: "var(--paper)",
                  opacity: isLit || active === null ? 1 : 0.55,
                }}
              >
                <Package sealed={stage.sealed} />
                <span className="inline-flex items-center gap-1 text-xs sm:text-sm leading-tight">
                  <Icon aria-hidden="true" className="w-3.5 h-3.5" />
                  {stage.who}
                </span>
                <span className="text-xs text-paper/70 leading-tight">
                  {stage.sealed ? "seal intact" : "seal broken"}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* At rest the figure states its verdict. The pointer breaks it down. */}
      <figcaption
        aria-live="polite"
        className="mt-s text-paper/85 min-h-[4rem]"
      >
        {active === null ? (
          <>
            {/* Stated in words rather than in a coloured chip. The accent is
                reserved for one meaning across the site, and a filled block
                here pulled the eye off the figure it was describing. */}
            <span className="text-paper">Comparison A found the change.</span>{" "}
            The package was opened before it reached the door, so the claim is
            paid and the courier is accountable, not the customer.
          </>
        ) : (
          <>
            <span className="figure-mono text-paper">
              {STAGES[active].role}
            </span>{" "}
            The {STAGES[active].who.toLowerCase()} {STAGES[active].what}
          </>
        )}
      </figcaption>
    </figure>
  );
}
