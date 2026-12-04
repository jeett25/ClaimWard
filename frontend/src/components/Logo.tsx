import React from "react";

/**
 * The ClaimWard mark. Symbol only — no wordmark.
 *
 * What it encodes, which is worth being able to answer out loud:
 *
 * * **The shield** is *Ward* — guardianship, and deliberately neutral about
 *   whose side it is on. The system exists so that the platform does not pay
 *   false claims and an honest customer is not called a liar by a machine.
 * * **Three nodes** are the three custody stages: dispatch, delivery,
 *   complaint.
 * * **Two links** between them are the two comparisons the verification
 *   pipeline actually runs — dispatch→delivery and delivery→complaint. The
 *   fault is always located on one of those two links, never on a single
 *   photograph.
 *
 * Three nodes and two edges, not "three segments and two gaps": a closed
 * outline cut by two gaps yields two arcs, so that earlier description was
 * geometrically impossible.
 *
 * Drawn in `currentColor` so one component serves the dark header (beige mark)
 * and a light page (forest-green mark) without a second asset. Size it with a
 * className — `h-8 w-8` and so on — never with hardcoded width/height, so it
 * stays crisp at any scale.
 */
export default function Logo({
  className = "h-8 w-8",
  title,
}: {
  className?: string;
  /** Give this only where the mark is the sole label; omit beside the wordmark. */
  title?: string;
}) {
  return (
    <svg
      viewBox="0 0 64 64"
      className={className}
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      {/* The ward. Flat top, straight flanks, soft point. */}
      <path
        d="M12 11 H52 V34 C52 45.5 43.5 53.5 32 57.5 C20.5 53.5 12 45.5 12 34 Z"
        stroke="currentColor"
        strokeWidth="4.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {/* The two links, drawn under the nodes so the joins stay clean. */}
      <path
        d="M23 31 H41"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
      />
      {/* The three custody stages. */}
      <circle cx="23" cy="31" r="4.4" fill="currentColor" />
      <circle cx="32" cy="31" r="4.4" fill="currentColor" />
      <circle cx="41" cy="31" r="4.4" fill="currentColor" />
    </svg>
  );
}
