"use client";

import React, { useEffect, useRef, useState } from "react";
import { Loader2, Upload, X } from "lucide-react";

// One tab of the playground: pick a photograph, set the thresholds, run it,
// read what came back.
//
// Everything here is per-request and in memory. The file never leaves the
// browser except as the body of one POST, and the server writes nothing, so
// there is no history to show and nothing to clear.

export type Detection = {
  idx: number;
  class: string;
  confidence: number;
  bbox: [number, number, number, number];
};

export type DetectResult = {
  model: { name: string; version: string };
  settings: { conf: number; iou: number; imgsz: number };
  duration_ms: number;
  summary_verdict: string | null;
  detections: Detection[];
  counts: Record<string, number>;
  best_confidence: Record<string, number>;
  average_confidence: number;
  image_width: number;
  image_height: number;
  annotated_image: string;
};

type Props = {
  slug: string;
  title: string;
  family: string;
  blurb: string;
  classes: string;
  serves: string;
  note?: string;
};

const ACCEPT = "image/jpeg,image/png,image/webp";

export default function ModelPanel(props: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [conf, setConf] = useState(0.25);
  const [iou, setIou] = useState(0.45);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<DetectResult | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const choose = (next: File | null) => {
    setError(null);
    setResult(null);
    setFile(next);
    setPreview((old) => {
      if (old) URL.revokeObjectURL(old);
      return next ? URL.createObjectURL(next) : null;
    });
  };

  // Switching tabs unmounts this panel, so the last object URL has to be
  // released here or every tab change leaks one.
  useEffect(() => {
    return () => {
      if (preview) URL.revokeObjectURL(preview);
    };
  }, [preview]);

  const run = async () => {
    if (!file) return;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const body = new FormData();
      body.append("image", file);
      const query = new URLSearchParams({
        conf: String(conf),
        iou: String(iou),
      });
      const response = await fetch(
        `/api/demo/detect/${props.slug}?${query.toString()}`,
        { method: "POST", body }
      );
      const text = await response.text();
      if (!response.ok) {
        let detail = response.statusText;
        try {
          const parsed = JSON.parse(text);
          if (typeof parsed?.detail === "string") detail = parsed.detail;
        } catch {
          // A 429 from the limiter has no JSON body worth showing.
          if (response.status === 429) {
            detail = "That is a lot of requests. Give it a minute.";
          }
        }
        throw new Error(detail);
      }
      setResult(JSON.parse(text) as DetectResult);
    } catch (err: any) {
      setError(err?.message || "The request did not complete.");
    } finally {
      setRunning(false);
    }
  };

  const sorted = result
    ? Object.entries(result.counts).sort((a, b) => b[1] - a[1])
    : [];
  const maxCount = sorted.length ? sorted[0][1] : 0;

  return (
    <div className="grid gap-l lg:grid-cols-[22rem_1fr] items-start">
      {/* Controls */}
      <div className="rounded-l border border-rule bg-paper-raised p-m">
        <h2 className="font-display text-2xl text-ink">{props.title}</h2>
        <p className="mt-3xs figure-mono text-sm text-ink-muted">
          {props.family}
        </p>
        <p className="mt-2xs text-ink-muted">{props.blurb}</p>

        <dl className="mt-s space-y-2xs">
          <div>
            <dt className="font-medium text-forest">Classes</dt>
            <dd className="text-ink-muted">{props.classes}</dd>
          </div>
          <div>
            <dt className="font-medium text-forest">Used for</dt>
            <dd className="text-ink-muted">{props.serves}</dd>
          </div>
        </dl>

        <hr className="my-m border-rule" />

        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          className="sr-only"
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
        />

        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          className="w-full h-12 inline-flex items-center justify-center gap-2xs
                     rounded-m border border-forest text-forest font-medium whitespace-nowrap
                     transition-colors duration-150 ease-out
                     hover:bg-paper-sunken active:bg-paper-sunken"
        >
          <Upload aria-hidden={true} className="w-4 h-4" />
          {file ? "Choose another photograph" : "Choose a photograph"}
        </button>

        {file && (
          <p className="mt-2xs flex items-center gap-2xs text-ink-muted">
            <span className="truncate figure-mono text-sm">{file.name}</span>
            <button
              type="button"
              onClick={() => choose(null)}
              className="shrink-0 rounded-s p-3xs transition-colors duration-150 ease-out hover:text-ink"
            >
              <X aria-hidden={true} className="w-4 h-4" />
              <span className="sr-only">Remove photograph</span>
            </button>
          </p>
        )}

        <div className="mt-m space-y-s">
          <label className="block">
            <span className="flex justify-between text-ink">
              <span>Confidence</span>
              <span className="figure-mono text-sm">{conf.toFixed(2)}</span>
            </span>
            <input
              type="range"
              min={0.05}
              max={0.9}
              step={0.05}
              value={conf}
              onChange={(e) => setConf(Number(e.target.value))}
              className="mt-3xs w-full accent-decision"
            />
          </label>
          <label className="block">
            <span className="flex justify-between text-ink">
              <span>Overlap</span>
              <span className="figure-mono text-sm">{iou.toFixed(2)}</span>
            </span>
            <input
              type="range"
              min={0.1}
              max={0.9}
              step={0.05}
              value={iou}
              onChange={(e) => setIou(Number(e.target.value))}
              className="mt-3xs w-full accent-decision"
            />
          </label>
        </div>

        <button
          type="button"
          onClick={run}
          disabled={!file || running}
          className="mt-m w-full h-12 inline-flex items-center justify-center gap-2xs
                     rounded-m bg-decision text-decision-ink font-medium whitespace-nowrap
                     transition-opacity duration-150 ease-out
                     hover:opacity-90 active:opacity-80
                     disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {running && (
            <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
          )}
          {running ? "Running the model" : "Run the model"}
        </button>

        {props.note && (
          <p className="mt-s text-sm text-ink-muted">{props.note}</p>
        )}
      </div>

      {/* Output */}
      <div className="min-w-0">
        {error && (
          <p role="alert" className="rounded-m border border-outcome-danger p-s text-outcome-danger">
            {error}
          </p>
        )}

        {!result && !error && (
          <div className="rounded-l border border-dashed border-rule-strong p-xl text-center">
            {preview ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={preview}
                alt="The photograph you chose, before any model has seen it"
                className="mx-auto max-h-96 w-auto rounded-m"
              />
            ) : (
              <p className="text-ink-muted">
                Choose a photograph and run the model. Nothing you upload is
                stored.
              </p>
            )}
          </div>
        )}

        {result && (
          <div className="space-y-m">
            <div className="flex flex-wrap items-center gap-s">
              {result.summary_verdict && (
                <span className="px-s py-2xs rounded-m bg-decision text-decision-ink font-medium">
                  {result.summary_verdict}
                </span>
              )}
              <span className="figure-mono text-sm text-ink-muted">
                {result.detections.length} detections in{" "}
                {Math.round(result.duration_ms)} ms
              </span>
              <span className="figure-mono text-sm text-ink-muted">
                {result.image_width} by {result.image_height}
              </span>
            </div>

            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={result.annotated_image}
              alt={`The photograph with ${result.detections.length} detections drawn on it`}
              className="w-full rounded-l border border-rule"
            />

            {sorted.length > 0 ? (
              <div className="grid gap-m md:grid-cols-2">
                <div>
                  <h3 className="font-display text-xl text-ink">
                    How many of each
                  </h3>
                  <ul className="mt-2xs space-y-2xs">
                    {sorted.map(([name, count]) => (
                      <li key={name}>
                        <span className="flex justify-between gap-s text-ink">
                          <span className="truncate">{name}</span>
                          <span className="figure-mono text-sm">{count}</span>
                        </span>
                        <span
                          aria-hidden="true"
                          className="mt-3xs block h-2 rounded-s bg-paper-sunken"
                        >
                          <span
                            className="block h-2 rounded-s bg-forest"
                            style={{
                              width: `${Math.round((count / maxCount) * 100)}%`,
                            }}
                          />
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="min-w-0">
                  <h3 className="font-display text-xl text-ink">
                    Every detection
                  </h3>
                  <div className="mt-2xs max-h-72 overflow-y-auto">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-rule-strong">
                          <th scope="col" className="py-2xs font-medium text-forest">
                            Class
                          </th>
                          <th scope="col" className="py-2xs font-medium text-forest">
                            Confidence
                          </th>
                          <th scope="col" className="py-2xs font-medium text-forest">
                            Box
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {result.detections.map((d) => (
                          <tr key={d.idx} className="border-b border-rule">
                            <td className="py-2xs pr-s text-ink">{d.class}</td>
                            <td className="py-2xs pr-s figure-mono text-sm text-ink">
                              {(d.confidence * 100).toFixed(1)}%
                            </td>
                            <td className="py-2xs figure-mono text-sm text-ink-muted">
                              {d.bbox.map((v) => Math.round(v)).join(", ")}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            ) : (
              <p className="rounded-m border border-rule bg-paper-raised p-s text-ink-muted">
                The model found nothing above this confidence. That is not the
                same as nothing being there, which is exactly why a claim is
                never refused on a model failing to see something.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
