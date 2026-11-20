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

function Stage({ label, stage }: { label: string; stage: any }) {
  if (!stage) return null;
  const changed = stage.changed;
  return (
    <div className={`flex-1 min-w-[140px] p-2 rounded-lg border text-[11px] ${
      changed ? "bg-red-50 border-feedback-error/40" : "bg-green-50 border-feedback-success/40"
    }`}>
      <div className="font-semibold text-text-primary">{label}</div>
      <div className={changed ? "text-feedback-error font-bold" : "text-feedback-success font-bold"}>
        {changed ? "Looked different" : "Looked the same"}
      </div>
      <div className="text-text-muted mt-0.5">
        match {(stage.same_probability * 100).toFixed(0)}% · needed {(stage.threshold * 100).toFixed(0)}%
      </div>
    </div>
  );
}

/**
 * The "why" behind a verdict.
 *
 * The written reasons are always available. The pictures -- boxes, the photo
 * chain, the package comparison -- appear only when the admin has switched
 * visual evidence on, which is how a demonstration shows its working without
 * production handing claimants a map of what the detector looks for.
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
    <div className="mt-3 border-t border-current/15 pt-2.5">
      <button
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1.5 text-[12px] font-bold opacity-80 hover:opacity-100 transition"
      >
        <ScanSearch className="w-3.5 h-3.5" />
        {open ? "Hide the details" : "Why was this decided?"}
        {open ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
      </button>

      {open && (
        <div className="mt-2.5 space-y-3">
          {loading && (
            <div className="flex items-center gap-2 text-[11px] opacity-70">
              <Loader2 className="w-3.5 h-3.5 animate-spin" /> Loading…
            </div>
          )}

          {failed && (
            <div className="text-[11px] opacity-70">
              The details could not be loaded right now.
            </div>
          )}

          {report && (
            <>
              {/* Always available: the reasons, written out */}
              {report.reasoning.length > 0 && (
                <ul className="space-y-1">
                  {report.reasoning.map((line, i) => (
                    <li key={i} className="text-[12px] leading-relaxed flex gap-1.5">
                      <span className="opacity-50 shrink-0">•</span>
                      <span>{line}</span>
                    </li>
                  ))}
                </ul>
              )}

              {report.models && report.models.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {report.models.map((m, i) => (
                    <span
                      key={i}
                      className="text-[10px] px-2 py-0.5 rounded-full bg-black/5 border border-current/15"
                    >
                      {m.model_name.replace(/_/g, " ")} · {m.summary_verdict.toLowerCase()}
                      {m.confidence > 0 && ` · ${(m.confidence * 100).toFixed(0)}%`}
                    </span>
                  ))}
                </div>
              )}

              {/* Only when the admin has turned visual evidence on */}
              {report.visual_included && (
                <>
                  {report.findings && report.findings.length > 0 && (
                    <div className="overflow-x-auto">
                      <table className="w-full text-[11px] rounded-lg overflow-hidden border border-current/15">
                        <thead className="bg-black/5">
                          <tr>
                            <th className="p-1.5 text-left">Item</th>
                            <th className="p-1.5">Expected</th>
                            <th className="p-1.5">Found</th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.findings.map((f, i) => (
                            <tr key={i} className="border-t border-current/10">
                              <td className="p-1.5 font-semibold">{f.detector_class}</td>
                              <td className="p-1.5 text-center">
                                {f.measurement === "PRESENCE" ? "present" : f.expected_count}
                              </td>
                              <td className="p-1.5 text-center font-bold">{f.detected_count}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {report.annotated_url && (
                    <figure className="space-y-1">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={report.annotated_url}
                        alt="What the model detected"
                        className="w-full rounded-xl border border-current/20 bg-black/5"
                      />
                      <figcaption className="text-[10px] opacity-70">
                        What the model detected in your photo
                        {report.detection_count ? ` — ${report.detection_count} item(s)` : ""}
                      </figcaption>
                    </figure>
                  )}

                  {report.package_stages && (
                    <div className="space-y-1.5">
                      <div className="text-[11px] font-semibold">
                        Your package through its journey
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Stage label="Restaurant → door" stage={report.package_stages.dispatch_to_delivery} />
                        <Stage label="Door → your photo" stage={report.package_stages.delivery_to_complaint} />
                      </div>
                    </div>
                  )}

                  {report.chain && report.chain.length > 0 && (
                    <div className="grid grid-cols-3 gap-2">
                      {report.chain.map((c) => (
                        <figure key={c.label} className="space-y-1">
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={c.url}
                            alt={c.label}
                            className="w-full aspect-square object-cover rounded-lg border border-current/20"
                          />
                          <figcaption className="text-[9px] opacity-70 leading-tight">
                            {c.label}
                          </figcaption>
                        </figure>
                      ))}
                    </div>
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
