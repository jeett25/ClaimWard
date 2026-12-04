"use client";

import React, { useEffect, useRef, useState } from "react";
import { ScanSearch, Droplet, Bug, PackageSearch, X } from "lucide-react";
import type { LucideIcon } from "lucide-react";

// The four models.
//
// Every line below is checked against the adapters in backend/ai_adapters/.
// Three of these are Ultralytics YOLOv11s detectors that return boxes. The
// fourth trains no network at all: it is a frozen DINOv2 feature extractor
// with a logistic regression on top, and it returns no boxes.
//
// No accuracy figure appears here, deliberately. Two of the four numbers in
// the repository are marked by the project itself as not trustworthy yet, and
// one model has no recorded metrics at all. Publishing a figure we cannot
// stand behind would be worse than publishing none.

type Model = {
  id: string;
  name: string;
  family: string;
  icon: LucideIcon;
  summary: string;
  serves: string;
  sees: string;
  returns: string;
  note: string;
  span: string;
};

const MODELS: Model[] = [
  {
    id: "ingredients",
    name: "Ingredient detector",
    family: "YOLOv11s, 104 classes",
    icon: ScanSearch,
    summary:
      "Reads what is in the photograph and counts it against what the order said should be there.",
    serves: "A missing item, the wrong item, or a short count.",
    sees:
      "One photograph, the dish's ingredient mapping from the restaurant's menu, and anything the customer switched off at checkout.",
    returns:
      "A class, a confidence and a box for each thing it finds, reconciled against the expected count with a tolerance that scales with the size of the order.",
    note:
      "This is the model the absence rule exists for. It can show that something is present. It can never show that something is absent, so a claim is never rejected because this model failed to see something.",
    span: "lg:col-span-4",
  },
  {
    id: "spillage",
    name: "Spillage detector",
    family: "YOLOv11s, two classes",
    icon: Droplet,
    summary: "Separates a neat package from a spilled one.",
    serves: "Food that arrived spilled.",
    sees: "One photograph. No order context of any kind.",
    returns: "Whether a spill is present, with a confidence and a box.",
    note:
      "A confirmed spill refunds the whole order rather than one line, because a photograph of a spill inside a bag cannot say which containers leaked.",
    span: "lg:col-span-2",
  },
  {
    id: "foreign",
    name: "Foreign object detector",
    family: "YOLOv11s, three classes",
    icon: Bug,
    summary: "Separates safe food from an insect or a foreign object.",
    serves: "Something in the food that should not be there.",
    sees: "One photograph.",
    returns:
      "Contaminated or safe, with a confidence and a box. A single contaminant overrides every safe-food detection in the same image.",
    note:
      "A confirmed contaminant refunds the whole order on food-safety grounds, and is the one outcome never weighed against the claimant's standing. A low score cannot become a licence to serve someone contaminated food.",
    span: "lg:col-span-2",
  },
  {
    id: "package",
    name: "Package chain",
    family: "DINOv2 ViT-B/14, frozen",
    icon: PackageSearch,
    summary:
      "Compares the same package across the three photographs and says at which stage it changed.",
    serves:
      "Every complaint, automatically. It is never offered as an option, because a customer cannot know whether their bag was opened on the way.",
    sees: "All three photographs, as two separate comparisons.",
    returns:
      "Whether the package changed, and where. Three similarity measures and a probability, with no boxes and no overlay.",
    note:
      "No network was trained for this. A frozen feature extractor supplies three similarity measures and a logistic regression weighs them. It is the only part of the system that can locate a fault in time rather than merely describe it.",
    span: "lg:col-span-4",
  },
];

export default function ModelCards() {
  const [openId, setOpenId] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const openerRef = useRef<HTMLButtonElement | null>(null);

  const open = MODELS.find((m) => m.id === openId) ?? null;

  useEffect(() => {
    const node = dialogRef.current;
    if (!node) return;
    if (open && !node.open) {
      node.showModal();
    } else if (!open && node.open) {
      node.close();
    }
  }, [open]);

  // Esc closes a native dialog without telling React, so the state has to
  // follow the element rather than assume it stayed in step.
  const handleClose = () => {
    setOpenId(null);
    openerRef.current?.focus();
  };

  return (
    <>
      <div className="grid gap-s sm:grid-cols-2 lg:grid-cols-6">
        {MODELS.map((model) => {
          const Icon = model.icon;
          return (
            <button
              key={model.id}
              type="button"
              onClick={(e) => {
                openerRef.current = e.currentTarget;
                setOpenId(model.id);
              }}
              aria-haspopup="dialog"
              className={`${model.span} text-left p-m rounded-l border border-rule bg-paper-raised
                          transition-colors duration-150 ease-out
                          hover:border-forest active:bg-paper-sunken`}
            >
              <h3 className="font-display text-2xl text-ink inline-flex items-center gap-2xs">
                <Icon aria-hidden={true} className="w-5 h-5 text-forest" />
                {model.name}
              </h3>
              <p className="mt-3xs figure-mono text-sm text-ink-muted">
                {model.family}
              </p>
              <p className="mt-2xs text-ink-muted">{model.summary}</p>
              <p className="mt-s text-forest font-medium">What it checks</p>
            </button>
          );
        })}
      </div>

      <dialog
        ref={dialogRef}
        onClose={handleClose}
        aria-labelledby="model-dialog-title"
        className="w-[min(40rem,92vw)] p-0 rounded-l border border-rule bg-paper text-ink
                   backdrop:bg-forest-deep/70"
      >
        {open && (
          <div className="p-m sm:p-l">
            <div className="flex items-start justify-between gap-s">
              <div>
                <h3
                  id="model-dialog-title"
                  className="font-display text-3xl text-ink"
                >
                  {open.name}
                </h3>
                <p className="mt-3xs figure-mono text-sm text-ink-muted">
                  {open.family}
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  dialogRef.current?.close();
                }}
                className="shrink-0 p-2xs rounded-m border border-rule
                           transition-colors duration-150 ease-out
                           hover:border-forest active:bg-paper-sunken"
              >
                <X aria-hidden={true} className="w-5 h-5" />
                <span className="sr-only">Close</span>
              </button>
            </div>

            <dl className="mt-m space-y-s">
              <div>
                <dt className="font-medium text-forest">What it is asked</dt>
                <dd className="mt-3xs text-ink-muted">{open.serves}</dd>
              </div>
              <div>
                <dt className="font-medium text-forest">What it sees</dt>
                <dd className="mt-3xs text-ink-muted">{open.sees}</dd>
              </div>
              <div>
                <dt className="font-medium text-forest">What it returns</dt>
                <dd className="mt-3xs text-ink-muted">{open.returns}</dd>
              </div>
            </dl>

            <p className="mt-m p-s rounded-m bg-decision-soft text-ink border-l-4 border-decision">
              {open.note}
            </p>
          </div>
        )}
      </dialog>
    </>
  );
}
