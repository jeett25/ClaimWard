"use client";

import React, { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Loader2, ScanSearch } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface Report {
  reasoning: string[];
  visual_included: boolean;
  annotated_url?: string | null;
  detection_count?: number;
  findings?: any[];
  package_stages?: {
    attribution?: string;
    note?: string;
    dispatch_to_delivery?: any;
    delivery_to_complaint?: any;
  } | null;
  chain?: { label: string; url: string }[];
  models?: { model_name: string; summary_verdict: string; confidence: number }[];
}

/** One of the two comparisons, and what it concluded. */
function Stage({ label, stage }: { label: string; stage: any }) {
  if (!stage) return null;
  const changed = stage.changed;
  return (
    <div
      className={`flex-1 min-w-[12rem] p-s rounded-m border ${
        changed ? "border-outcome-danger" : "border-outcome-ok"
      }`}
    >
      <p className="text-ink">{label}</p>
      <p className={changed ? "text-outcome-danger" : "text-outcome-ok"}>
        {changed ? "Looked different" : "Looked the same"}
      </p>
      <p className="figure-mono text-sm text-ink-muted">
        {(stage.same_probability * 100).toFixed(0)}% match, needed{" "}
        {(stage.threshold * 100).toFixed(0)}%
      </p>
    </div>
  );
}

/**
 * The "why" behind a verdict.
 *
 * The written reasons are always available. The pictures, meaning the boxes,
 * the photo chain and the package comparison, appear only when an
 * administrator has switched visual evidence on, which is how a demonstration
 * shows its working without production handing claimants a map of what the
 * detector looks for.
 */
export default function VerdictReasoning({ complaintId }: { complaintId: string }) {
  const [open, setOpen] = useState(false);
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!open || report || loading || failed) return;
    setLoading(true);
    apiFetch<Report>(`/customer/complaints/${complaintId}/evidence`)
      .then(setReport)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [open, report, loading, failed, complaintId]);

  return (
    <div className="mt-m border-t border-rule pt-s">
      <button
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-2xs text-forest font-medium whitespace-nowrap
                   transition-opacity duration-150 ease-out hover:opacity-80"
      >
        <ScanSearch aria-hidden={true} className="w-4 h-4" />
        {open ? "Hide the details" : "Why was this decided?"}
        {open ? (
          <ChevronUp aria-hidden={true} className="w-4 h-4" />
        ) : (
          <ChevronDown aria-hidden={true} className="w-4 h-4" />
        )}
      </button>

      {open && (
        <div className="mt-s space-y-m">
          {loading && (
            <p className="flex items-center gap-2xs text-ink-muted">
              <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
              Loading
            </p>
          )}

          {failed && (
            <p className="text-ink-muted">
              The details could not be loaded right now.
            </p>
          )}

          {report && (
            <>
              {/* Always available: the reasons, written out. */}
              {report.reasoning.length > 0 && (
                <ul className="space-y-2xs list-disc pl-m marker:text-ink-faint">
                  {report.reasoning.map((line, i) => (
                    <li key={i} className="text-ink">
                      {line}
                    </li>
                  ))}
                </ul>
              )}

              {report.models && report.models.length > 0 && (
                <ul className="flex flex-wrap gap-2xs">
                  {report.models.map((m, i) => (
                    <li
                      key={i}
                      className="px-2xs py-3xs rounded-s border border-rule figure-mono text-sm text-ink-muted"
                    >
                      {m.model_name.replace(/_/g, " ")}{" "}
                      {m.summary_verdict.toLowerCase()}
                      {m.confidence > 0 && ` ${(m.confidence * 100).toFixed(0)}%`}
                    </li>
                  ))}
                </ul>
              )}

              {/* Only when an administrator has turned visual evidence on. */}
              {report.visual_included && (
                <>
                  {report.findings && report.findings.length > 0 && (
                    <div className="overflow-x-auto">
                      <table className="w-full border-collapse text-left min-w-[20rem]">
                        <caption className="sr-only">
                          What was expected in your order against what the
                          detector found.
                        </caption>
                        <thead>
                          <tr className="border-b border-rule-strong">
                            <th scope="col" className="py-2xs pr-s font-medium text-forest">
                              Item
                            </th>
                            <th scope="col" className="py-2xs pr-s font-medium text-forest">
                              Expected
                            </th>
                            <th scope="col" className="py-2xs font-medium text-forest">
                              Found
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.findings.map((f, i) => (
                            <tr key={i} className="border-b border-rule">
                              <td className="py-2xs pr-s text-ink">
                                {f.detector_class}
                              </td>
                              <td className="py-2xs pr-s figure-mono text-sm text-ink">
                                {f.measurement === "PRESENCE"
                                  ? "present"
                                  : f.expected_count}
                              </td>
                              <td className="py-2xs figure-mono text-sm text-ink">
                                {f.detected_count}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {report.annotated_url && (
                    <figure>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={report.annotated_url}
                        alt="Your photograph with the detector's boxes drawn on it"
                        className="w-full rounded-l border border-rule"
                      />
                      <figcaption className="mt-3xs text-sm text-ink-muted">
                        What the model found in your photograph
                        {report.detection_count
                          ? `, ${report.detection_count} in total`
                          : ""}
                      </figcaption>
                    </figure>
                  )}

                  {report.package_stages && (
                    <div>
                      <h3 className="font-display text-xl text-ink">
                        Your package through its journey
                      </h3>
                      <div className="mt-2xs flex flex-wrap gap-s">
                        <Stage
                          label="Restaurant to the door"
                          stage={report.package_stages.dispatch_to_delivery}
                        />
                        <Stage
                          label="Door to your photograph"
                          stage={report.package_stages.delivery_to_complaint}
                        />
                      </div>
                    </div>
                  )}

                  {/* One column on a phone. This was a fixed three-column grid,
                      which squeezed each photograph to about 90px on a narrow
                      screen and made the captions unreadable. */}
                  {report.chain && report.chain.length > 0 && (
                    <ul className="grid gap-s grid-cols-1 sm:grid-cols-3">
                      {report.chain.map((c) => (
                        <li key={c.label}>
                          <figure>
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img
                              src={c.url}
                              alt={c.label}
                              className="w-full aspect-square object-cover rounded-m border border-rule"
                            />
                            <figcaption className="mt-3xs text-sm text-ink-muted">
                              {c.label}
                            </figcaption>
                          </figure>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
