"use client";

import React, { useState } from "react";
import Link from "next/link";
import Logo from "@/components/Logo";
import ModelPanel from "@/components/demo/ModelPanel";
import PackagePanel from "@/components/demo/PackagePanel";

// The model playground.
//
// Four tabs, one per model, each running the real weights the product runs.
// No order, no account, no database row, nothing written to disk. It replaces
// the standalone Streamlit console that lived at frontend/app.py, so there is
// one application rather than two.

const DETECTORS = [
  {
    slug: "ingredients",
    tab: "Ingredients",
    title: "Ingredient detector",
    family: "YOLOv11s, 104 classes",
    blurb:
      "Reads what is in the photograph. In the product it then counts what it found against what the order said should be there.",
    classes:
      "104 ingredients and dishes, from the restaurant's own menu mappings.",
    serves: "A missing item, the wrong item, or a short count.",
    note:
      "Here it runs as a raw pass with no order behind it, so there is nothing for it to reconcile against. It reports what it sees and stops.",
  },
  {
    slug: "spillage",
    tab: "Spillage",
    title: "Spillage detector",
    family: "YOLOv11s, two classes",
    blurb: "Separates a neat package from a spilled one.",
    classes: "neat, spill",
    serves: "Food that arrived spilled.",
    note:
      "In the product a confirmed spill refunds the whole order, because a photograph of a spill inside a bag cannot say which containers leaked.",
  },
  {
    slug: "foreign-object",
    tab: "Foreign object",
    title: "Foreign object detector",
    family: "YOLOv11s, three classes",
    blurb:
      "Separates safe food from an insect or a foreign object. One contaminant overrides every safe-food detection in the same image.",
    classes: "safe_food, insect, foreign_object",
    serves: "Something in the food that should not be there.",
    note:
      "In the product this is the one outcome never weighed against the claimant's standing. A poor record cannot become a licence to serve someone contaminated food.",
  },
];

const TABS = [...DETECTORS.map((d) => d.tab), "Package chain"];

export default function DemoPage() {
  const [active, setActive] = useState(0);

  return (
    <main className="min-h-dvh bg-paper">
      <header className="bg-forest text-paper">
        <nav className="mx-auto max-w-shell px-s sm:px-l py-s flex items-center justify-between gap-s">
          <Link href="/" className="inline-flex items-center gap-2xs rounded-s">
            <Logo className="w-8 h-8" />
            <span className="font-display text-xl">ClaimWard</span>
          </Link>
          <Link
            href="/login"
            className="whitespace-nowrap px-s py-2xs rounded-m border border-paper/40 text-paper
                       transition-colors duration-150 ease-out
                       hover:border-paper active:bg-forest-deep"
          >
            Sign in
          </Link>
        </nav>

        <div className="mx-auto max-w-shell px-s sm:px-l pb-xl pt-m">
          <h1 className="font-display text-4xl sm:text-5xl text-paper max-w-prose">
            Run the models yourself.
          </h1>
          <p className="mt-m text-lg text-paper/85 max-w-prose">
            The weights the product runs, with no order and no account behind
            them. Your photograph is discarded when the request ends.
          </p>
        </div>
      </header>

      {/* Tabs. A real tablist, so the arrow keys work and a screen reader is
          told which panel it is in. */}
      <div className="border-b border-rule bg-paper-raised">
        <div
          role="tablist"
          aria-label="The four models"
          className="mx-auto max-w-shell px-s sm:px-l flex gap-3xs overflow-x-auto"
        >
          {TABS.map((tab, i) => (
            <button
              key={tab}
              role="tab"
              id={`tab-${i}`}
              aria-selected={active === i}
              aria-controls={`panel-${i}`}
              tabIndex={active === i ? 0 : -1}
              onClick={() => setActive(i)}
              onKeyDown={(e) => {
                if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                  e.preventDefault();
                  const next =
                    (active + (e.key === "ArrowRight" ? 1 : -1) + TABS.length) %
                    TABS.length;
                  setActive(next);
                  document.getElementById(`tab-${next}`)?.focus();
                }
              }}
              className={`whitespace-nowrap px-s py-s border-b-2 transition-colors duration-150 ease-out ${
                active === i
                  ? "border-decision text-ink font-medium"
                  : "border-transparent text-ink-muted hover:text-ink"
              }`}
            >
              {tab}
            </button>
          ))}
        </div>
      </div>

      <div className="mx-auto max-w-shell px-s sm:px-l py-xl">
        {DETECTORS.map((model, i) => (
          <div
            key={model.slug}
            role="tabpanel"
            id={`panel-${i}`}
            aria-labelledby={`tab-${i}`}
            hidden={active !== i}
          >
            {active === i && <ModelPanel {...model} />}
          </div>
        ))}

        <div
          role="tabpanel"
          id={`panel-${DETECTORS.length}`}
          aria-labelledby={`tab-${DETECTORS.length}`}
          hidden={active !== DETECTORS.length}
        >
          {active === DETECTORS.length && <PackagePanel />}
        </div>
      </div>

      <footer className="border-t border-rule">
        <div className="mx-auto max-w-shell px-s sm:px-l py-l">
          <p className="text-ink-muted max-w-prose">
            No accuracy figure is quoted anywhere on this site. Two of the four
            numbers recorded for these models are marked by the project itself
            as not yet trustworthy, and one model has no recorded metrics at
            all. Quoting a figure nobody can stand behind would be worse than
            quoting none.
          </p>
          <p className="mt-s">
            <Link href="/" className="text-forest underline rounded-s">
              Back to the overview
            </Link>
          </p>
        </div>
      </footer>
    </main>
  );
}
