"use client";

import React, { useEffect, useRef, useState } from "react";
import { Loader2, Upload, X } from "lucide-react";

// The package comparison.
//
// This panel is deliberately shaped differently from the other three, because
// the model is. It takes two photographs rather than one, and it returns no
// boxes and no overlay: a frozen feature extractor reads both images and a
// logistic regression weighs three similarity measures, so the answer is a
// probability with a threshold, not a location on a picture.
//
// Showing an empty box-list here would imply the model failed. It did not.

type PackageResult = {
  model: { name: string; version: string };
  duration_ms: number;
  summary_verdict: string;
  changed: boolean;
  same_probability: number;
  threshold: number;
  decision_margin: number;
  similarities: {
    global: number;
    patch: number;
    patch_worst: number;
  };
};

type Slot = {
  label: string;
  hint: string;
  file: File | null;
  preview: string | null;
};

const ACCEPT = "image/jpeg,image/png,image/webp";

function Dropzone({
  slot,
  onChoose,
  onClear,
}: {
  slot: Slot;
  onChoose: (f: File | null) => void;
  onClear: () => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <div className="min-w-0">
      <p className="font-medium text-ink">{slot.label}</p>
      <p className="text-sm text-ink-muted">{slot.hint}</p>
      <input
        ref={ref}
        type="file"
        accept={ACCEPT}
        className="sr-only"
        onChange={(e) => onChoose(e.target.files?.[0] ?? null)}
      />
      <button
        type="button"
        onClick={() => ref.current?.click()}
        className="mt-2xs w-full rounded-l border border-dashed border-rule-strong
                   p-s transition-colors duration-150 ease-out
                   hover:border-forest active:bg-paper-sunken"
      >
        {slot.preview ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={slot.preview}
            alt={`The ${slot.label.toLowerCase()} you chose`}
            className="mx-auto max-h-56 w-auto rounded-m"
          />
        ) : (
          <span className="inline-flex items-center gap-2xs text-forest">
            <Upload aria-hidden={true} className="w-4 h-4" />
            Choose a photograph
          </span>
        )}
      </button>
      {slot.file && (
        <p className="mt-3xs flex items-center gap-2xs text-ink-muted">
          <span className="truncate figure-mono text-sm">{slot.file.name}</span>
          <button
            type="button"
            onClick={onClear}
            className="shrink-0 rounded-s p-3xs transition-colors duration-150 ease-out hover:text-ink"
          >
            <X aria-hidden={true} className="w-4 h-4" />
            <span className="sr-only">Remove this photograph</span>
          </button>
        </p>
      )}
    </div>
  );
}

export default function PackagePanel() {
  const [reference, setReference] = useState<Slot>({
    label: "Before",
    hint: "The package as it left the kitchen.",
    file: null,
    preview: null,
  });
  const [candidate, setCandidate] = useState<Slot>({
    label: "After",
    hint: "The same package later on.",
    file: null,
    preview: null,
  });
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PackageResult | null>(null);

  const update =
    (set: React.Dispatch<React.SetStateAction<Slot>>) => (file: File | null) => {
      setError(null);
      setResult(null);
      set((prev) => {
        if (prev.preview) URL.revokeObjectURL(prev.preview);
        return {
          ...prev,
          file,
          preview: file ? URL.createObjectURL(file) : null,
        };
      });
    };

  // Same reason as ModelPanel: this panel unmounts when the tab changes.
  useEffect(() => {
    return () => {
      if (reference.preview) URL.revokeObjectURL(reference.preview);
      if (candidate.preview) URL.revokeObjectURL(candidate.preview);
    };
  }, [reference.preview, candidate.preview]);

  const run = async () => {
    if (!reference.file || !candidate.file) return;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const body = new FormData();
      body.append("reference", reference.file);
      body.append("candidate", candidate.file);
      const response = await fetch("/api/demo/compare/package", {
        method: "POST",
        body,
      });
      const text = await response.text();
      if (!response.ok) {
        let detail = response.statusText;
        try {
          const parsed = JSON.parse(text);
          if (typeof parsed?.detail === "string") detail = parsed.detail;
        } catch {
          if (response.status === 429) {
            detail = "That is a lot of requests. Give it a minute.";
          }
        }
        throw new Error(detail);
      }
      setResult(JSON.parse(text) as PackageResult);
    } catch (err: any) {
      setError(err?.message || "The request did not complete.");
    } finally {
      setRunning(false);
    }
  };

  const ready = Boolean(reference.file && candidate.file);

  return (
    <div className="grid gap-l lg:grid-cols-[22rem_1fr] items-start">
      <div className="rounded-l border border-rule bg-paper-raised p-m">
        <h2 className="font-display text-2xl text-ink">Package chain</h2>
        <p className="mt-3xs figure-mono text-sm text-ink-muted">
          DINOv2 ViT-B/14, frozen
        </p>
        <p className="mt-2xs text-ink-muted">
          Compares two photographs of the same package and decides whether its
          condition changed between them.
        </p>

        <dl className="mt-s space-y-2xs">
          <div>
            <dt className="font-medium text-forest">What it returns</dt>
            <dd className="text-ink-muted">
              A probability against a fitted threshold. No boxes: this model
              has none to give.
            </dd>
          </div>
          <div>
            <dt className="font-medium text-forest">Used for</dt>
            <dd className="text-ink-muted">
              Every complaint, automatically, not just packaging ones.
            </dd>
          </div>
        </dl>

        <button
          type="button"
          onClick={run}
          disabled={!ready || running}
          className="mt-m w-full h-12 inline-flex items-center justify-center gap-2xs
                     rounded-m bg-decision text-decision-ink font-medium whitespace-nowrap
                     transition-opacity duration-150 ease-out
                     hover:opacity-90 active:opacity-80
                     disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {running && (
            <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
          )}
          {running ? "Comparing" : "Compare the two"}
        </button>

        <p className="mt-s text-sm text-ink-muted">
          The first comparison after the server starts also downloads the
          feature extractor, so it can take a minute. Later ones are quick.
        </p>
      </div>

      <div className="min-w-0 space-y-m">
        <div className="grid gap-m sm:grid-cols-2">
          <Dropzone
            slot={reference}
            onChoose={update(setReference)}
            onClear={() => update(setReference)(null)}
          />
          <Dropzone
            slot={candidate}
            onChoose={update(setCandidate)}
            onClear={() => update(setCandidate)(null)}
          />
        </div>

        {error && (
          <p role="alert" className="rounded-m border border-outcome-danger p-s text-outcome-danger">
            {error}
          </p>
        )}

        {result && (
          <div className="space-y-m">
            <div className="flex flex-wrap items-center gap-s">
              <span className="px-s py-2xs rounded-m bg-decision text-decision-ink font-medium">
                {result.summary_verdict}
              </span>
              <span className="figure-mono text-sm text-ink-muted">
                {Math.round(result.duration_ms)} ms
              </span>
            </div>

            <div className="rounded-l border border-rule bg-paper-raised p-m">
              <h3 className="font-display text-xl text-ink">The decision</h3>
              <p className="mt-2xs text-ink-muted">
                The probability that these are the same package in the same
                condition, against the threshold the model was fitted with. The
                threshold is deliberately set to catch tampering rather than to
                be even-handed.
              </p>

              <dl className="mt-s grid gap-s sm:grid-cols-3">
                {[
                  ["Same condition", result.same_probability],
                  ["Threshold", result.threshold],
                  ["Margin", result.decision_margin],
                ].map(([label, value]) => (
                  <div key={String(label)}>
                    <dt className="text-ink-muted">{label}</dt>
                    <dd className="figure-mono text-2xl text-ink">
                      {Number(value).toFixed(4)}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>

            <div className="rounded-l border border-rule p-m">
              <h3 className="font-display text-xl text-ink">
                What it measured
              </h3>
              <p className="mt-2xs text-ink-muted">
                Three similarities, all cosines, so they run from minus one to
                one rather than zero to one.
              </p>
              <dl className="mt-s space-y-2xs">
                {[
                  ["Whole image", result.similarities.global],
                  ["Patch by patch", result.similarities.patch],
                  ["Worst tenth of patches", result.similarities.patch_worst],
                ].map(([label, value]) => (
                  <div key={String(label)} className="flex justify-between gap-s">
                    <dt className="text-ink">{label}</dt>
                    <dd className="figure-mono text-sm text-ink">
                      {Number(value).toFixed(4)}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
