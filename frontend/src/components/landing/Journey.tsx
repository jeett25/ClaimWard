import React from "react";
import {
  ShoppingBag,
  ChefHat,
  Bike,
  MessageSquare,
  Camera,
  Scale,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

// An order, travelled, on one screen.
//
// The whole workflow is held in a pinned pane: the path and its six markers
// stay put while scrolling walks the stages, and exactly one card of text is
// on screen at a time. An earlier version let every stage sit on the page at
// once and the text collided with the curve.
//
// The marker coordinates and the path are in the same 1000 by 240 coordinate
// space, so they agree by arithmetic rather than by eye.

type Stage = {
  n: string;
  title: string;
  body: string;
  icon: LucideIcon;
  who: string;
  // Three of the six stages produce a photograph. The map says which, because
  // the three-photograph idea should be legible from the shape alone.
  photo: boolean;
  x: number;
  y: number;
};

const STAGES: Stage[] = [
  {
    n: "01",
    title: "The order is placed",
    body: "Anything the customer does not want is switched off at checkout and stored on the order line, where a detector can be held to it later.",
    icon: ShoppingBag,
    who: "Customer",
    photo: false,
    x: 60,
    y: 55,
  },
  {
    n: "02",
    title: "The sealed package is photographed",
    body: "The restaurant cannot mark the order ready to leave until this photograph exists. It is the baseline everything afterwards is measured against.",
    icon: ChefHat,
    who: "Restaurant",
    photo: true,
    x: 236,
    y: 140,
  },
  {
    n: "03",
    title: "It is photographed again at the door",
    body: "The courier cannot mark the order delivered until this one exists. Between these two photographs lies everything that happened in transit.",
    icon: Bike,
    who: "Courier",
    photo: true,
    x: 412,
    y: 75,
  },
  {
    n: "04",
    title: "The customer raises it with the assistant",
    body: "They pick the order and start a chat. One reply carries the whole claim: the category, the item and what happened. At most one clarifying question follows it.",
    icon: MessageSquare,
    who: "Customer",
    photo: false,
    x: 588,
    y: 160,
  },
  {
    n: "05",
    title: "A timed live camera",
    body: "The third photograph is taken now, not chosen from a gallery. The capture window is held by the server, because a countdown in a browser is not a security control.",
    icon: Camera,
    who: "Customer",
    photo: true,
    x: 764,
    y: 95,
  },
  {
    n: "06",
    title: "The verdict, with its reasoning",
    body: "The package chain runs first and says where. The detector for that category says what. Neither the reasoning nor the evidence is withheld.",
    icon: Scale,
    who: "ClaimWard",
    photo: false,
    x: 940,
    y: 180,
  },
];

// The curve, as six separate segments rather than one line.
//
// One continuous path cannot stay in step with the stages, because a path
// advances by arc length and the stages advance by index, and the markers are
// not evenly spaced along the curve. Marker 1 sits at 5.09% of the arc while
// stage 1 occupies the first 16.67% of the track; by marker 5 the two clocks
// are 7 points apart and the drawn line visibly trails the lit marker.
//
// So each segment runs between two markers and is drawn over its own stage's
// slice. Segment i is complete exactly when stage i is, whatever the geometry
// does in between.
function segmentsBetweenMarkers(stages: Stage[]): string[] {
  // The lead-in, which belongs to the first stage.
  const segments = [`M 8 36 C 24 46 40 55 ${stages[0].x} ${stages[0].y}`];
  for (let i = 0; i < stages.length - 1; i += 1) {
    const from = stages[i];
    const to = stages[i + 1];
    const pull = (to.x - from.x) / 2;
    segments.push(
      `M ${from.x} ${from.y} C ${from.x + pull} ${from.y} ${to.x - pull} ${to.y} ${to.x} ${to.y}`
    );
  }
  return segments;
}

// The run-off past the last marker. It belongs to no stage, so it is never
// drawn bright.
const TAIL = (() => {
  const last = STAGES[STAGES.length - 1];
  return `M ${last.x} ${last.y} C ${last.x + 26} ${last.y} ${last.x + 42} ${last.y + 10} ${last.x + 52} ${last.y + 22}`;
})();

const SEGMENTS = segmentsBetweenMarkers(STAGES);
const FULL_PATH = SEGMENTS.join(" ") + " " + TAIL;

const TOTAL = String(STAGES.length).padStart(2, "0");

// Each stage owns one slice of the pinned track. This is set inline rather
// than with :nth-child in the stylesheet because the markers share a parent
// with an <svg>, so sibling counting handed every marker the range belonging
// to the next one along and left the last marker with no rule at all.
//
// Setting animation-range on an element with no animation does nothing, so
// these are harmless wherever the choreography is not running.
function slice(index: number): React.CSSProperties {
  const span = 100 / STAGES.length;
  const from = (index * span).toFixed(3);
  const to = ((index + 1) * span).toFixed(3);
  return {
    animationRange: `contain ${from}% contain ${to}%`,
  } as React.CSSProperties;
}

export default function Journey() {
  return (
    <section className="journey bg-forest-deep text-paper">
      <div className="journey__pin mx-auto max-w-shell px-s sm:px-l py-3xl">
        <h2 className="font-display text-4xl sm:text-5xl text-paper max-w-prose">
          One order, from placed to answered.
        </h2>
        <p className="mt-2xs text-paper/70 max-w-prose">
          A filled marker is a stage that produces a photograph. There are
          three of them, and each is a precondition rather than a courtesy.
        </p>

        {/* The map. Hidden on a phone, where a wave this wide cannot be read
            and the cards below carry the whole story on their own. */}
        <div
          className="hidden md:block relative mt-l w-full"
          style={{ aspectRatio: "1000 / 240" }}
        >
          <svg
            aria-hidden="true"
            focusable="false"
            viewBox="0 0 1000 240"
            preserveAspectRatio="none"
            className="absolute inset-0 w-full h-full"
          >
            {/* The road not yet travelled, drawn once underneath. */}
            <path
              d={FULL_PATH}
              fill="none"
              stroke="var(--paper)"
              strokeOpacity="0.22"
              strokeWidth="2"
              vectorEffect="non-scaling-stroke"
            />
            {/* The road behind you. Six segments, each drawn across its own
                stage, so the bright line reaches a marker exactly as that
                marker lights. pathLength normalises each segment to 1 so the
                dash maths does not depend on how long the curve really is,
                and the gap of 10 keeps the pattern's next dash far out of
                reach of the segment. */}
            {SEGMENTS.map((d, i) => (
              <path
                key={d}
                className="journey__trail"
                style={slice(i)}
                d={d}
                pathLength={1}
                fill="none"
                stroke="var(--paper)"
                strokeOpacity="0.85"
                strokeWidth="2.5"
                strokeDasharray="1 10"
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>

          {STAGES.map((stage, i) => {
            const Icon = stage.icon;
            return (
              <span
                key={stage.n}
                aria-hidden="true"
                className={`journey__marker absolute grid place-items-center
                            w-12 h-12 rounded-full border-2 border-paper ${
                              stage.photo ? "bg-paper" : "bg-forest"
                            }`}
                style={{
                  ...slice(i),
                  left: `${(stage.x / 1000) * 100}%`,
                  top: `${(stage.y / 240) * 100}%`,
                  transform: "translate(-50%, -50%)",
                }}
              >
                <Icon
                  className={`w-6 h-6 ${
                    stage.photo ? "text-forest-deep" : "text-paper"
                  }`}
                />
              </span>
            );
          })}
        </div>

        {/* The cards. One slot, six cards taking it in turn once the
            choreography is running; a plain readable list otherwise. */}
        <div className="journey__cards mt-l space-y-s md:space-y-0">
          {STAGES.map((stage, i) => {
            const Icon = stage.icon;
            return (
              <article
                key={stage.n}
                style={slice(i)}
                className="journey__card rounded-l border border-paper/25 bg-forest
                           p-m sm:p-l max-w-3xl"
              >
                <div className="flex items-center gap-s">
                  <Icon
                    aria-hidden="true"
                    className="w-5 h-5 text-paper/70 md:hidden"
                  />
                  <p className="figure-mono text-sm text-paper/65">
                    {stage.n} of {TOTAL}
                  </p>
                  <p className="text-sm text-paper/65">{stage.who}</p>
                  {stage.photo && (
                    <p className="text-sm text-paper/65 inline-flex items-center gap-3xs">
                      <Camera aria-hidden="true" className="w-4 h-4" />
                      Photograph taken
                    </p>
                  )}
                </div>
                <h3 className="mt-2xs font-display text-2xl sm:text-3xl text-paper">
                  {stage.title}
                </h3>
                <p className="mt-2xs text-paper/80 max-w-prose">{stage.body}</p>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
