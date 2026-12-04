"use client";

import React, { useEffect, useState } from "react";
import { X, Loader2, Bot, User as UserIcon, AlertTriangle } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface EvidenceDrawerProps {
  complaintId: string;
  complaintNumber: string;
  onClose: () => void;
}

interface Evidence {
  complaint_number: string;
  category: string;
  status: string;
  closure_reason?: string;
  summary?: string;
  reasoning: string[];
  chain: { label: string; url: string; captured_at: string; capture_source?: string; quality?: any }[];
  annotated_url?: string;
  detection_count: number;
  package_stages?: {
    attribution?: string;
    note?: string;
    dispatch_to_delivery?: any;
    delivery_to_complaint?: any;
  };
  findings: any[];
  models: { model_name: string; summary_verdict: string; confidence: number; status: string; duration_ms: number; error_message?: string }[];
  conversation?: {
    llm_model?: string;
    llm_routing?: any;
    messages: { role: string; content: string; message_type: string }[];
  };
}

function StageScore({ label, stage }: { label: string; stage: any }) {
  if (!stage) {
    return (
      <div className="p-2.5 rounded-lg border border-olive-sage/50 bg-cream-white text-[11px] text-text-muted">
        <div className="font-semibold text-text-primary">{label}</div>
        Not available
      </div>
    );
  }
  const changed = stage.changed;
  return (
    <div className={`p-2.5 rounded-lg border text-[11px] ${
      changed ? "bg-red-50 border-feedback-error/40" : "bg-green-50 border-feedback-success/40"
    }`}>
      <div className="font-semibold text-text-primary">{label}</div>
      <div className={changed ? "text-feedback-error font-bold" : "text-feedback-success font-bold"}>
        {changed ? "Condition changed" : "Same condition"}
      </div>
      <div className="text-text-muted mt-1 space-y-0.5">
        <div>P(same) {(stage.same_probability * 100).toFixed(1)}% vs threshold {(stage.threshold * 100).toFixed(1)}%</div>
        <div>global {(stage.global_similarity * 100).toFixed(1)}%</div>
        <div>patch {(stage.patch_similarity * 100).toFixed(1)}%</div>
        <div>worst {(stage.patch_worst * 100).toFixed(1)}%</div>
      </div>
    </div>
  );
}

export default function EvidenceDrawer({ complaintId, complaintNumber, onClose }: EvidenceDrawerProps) {
  const [data, setData] = useState<Evidence | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showVisual, setShowVisual] = useState(true);

  useEffect(() => {
    apiFetch<Evidence>(`/admin/complaints/${complaintId}/evidence`)
      .then(setData)
      .catch((e) => setError(e.message || "Evidence could not be loaded."));
  }, [complaintId]);

  return (
    <div className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/40 p-2 sm:p-6 overflow-y-auto">
      <div className="bg-cream-ivory w-full max-w-4xl rounded-2xl shadow-xl border border-olive-sage my-4">
        <div className="flex items-center justify-between px-4 py-3 border-b border-olive-sage bg-olive-dark text-cream-white rounded-t-2xl sticky top-0 z-10">
          <div className="min-w-0">
            <div className="font-bold text-sm truncate">Evidence · {complaintNumber}</div>
            <div className="text-[10px] opacity-75">What the models actually saw</div>
          </div>
          <div className="flex items-center gap-3 shrink-0">
            <label className="flex items-center gap-1.5 text-[11px] cursor-pointer">
              <input
                type="checkbox"
                checked={showVisual}
                onChange={(e) => setShowVisual(e.target.checked)}
                className="accent-olive-light"
              />
              Visual evidence
            </label>
            <button onClick={onClose} aria-label="Close" className="p-1 hover:bg-white/10 rounded">
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-4 space-y-5">
          {error && (
            <div className="p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" /> {error}
            </div>
          )}

          {!data && !error && (
            <div className="flex items-center justify-center gap-2 py-12 text-xs text-text-muted">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading evidence…
            </div>
          )}

          {data && (
            <>
              {/* Why, in words — always shown */}
              {(data.reasoning?.length > 0 || data.summary) && (
                <section>
                  <h4 className="text-xs font-bold text-text-primary mb-2">Reasoning</h4>
                  {data.summary && (
                    <p className="text-[12px] text-text-primary mb-2 leading-relaxed">
                      {data.summary}
                    </p>
                  )}
                  <ul className="space-y-1">
                    {(data.reasoning ?? []).map((line, i) => (
                      <li key={i} className="text-[11px] text-text-muted flex gap-1.5">
                        <span className="opacity-50">•</span>
                        <span>{line}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section>
                <h4 className="text-xs font-bold text-text-primary mb-2">Model findings</h4>
                <div className="space-y-1.5">
                  {data.models.map((i, idx) => (
                    <div key={idx} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] bg-cream-white border border-olive-sage/50 rounded-lg p-2">
                      <span className="font-bold text-olive-dark">{i.model_name}</span>
                      <span className="text-text-primary">{i.summary_verdict}</span>
                      <span className="text-text-muted">{(i.confidence * 100).toFixed(1)}% confidence</span>
                      <span className="text-text-muted">{i.duration_ms.toFixed(0)}ms</span>
                      {i.error_message && <span className="text-feedback-error">{i.error_message}</span>}
                    </div>
                  ))}
                  {data.models.length === 0 && (
                    <div className="text-[11px] text-text-muted">No model was run for this complaint.</div>
                  )}
                </div>
              </section>

              {(data.findings ?? []).length > 0 && (
                <section>
                  <h4 className="text-xs font-bold text-text-primary mb-2">Ingredient check</h4>
                  <div className="overflow-x-auto">
                    <table className="w-full text-[11px] border border-olive-sage/50 rounded-lg overflow-hidden">
                      <thead className="bg-olive-sage/30 text-text-primary">
                        <tr>
                          <th className="p-2 text-left">Ingredient</th>
                          <th className="p-2 text-left">Dish</th>
                          <th className="p-2">Expected</th>
                          <th className="p-2">Found</th>
                          <th className="p-2 text-left">Outcome</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-olive-sage/30">
                        {data.findings.map((f, i) => (
                          <tr key={i} className="bg-cream-white">
                            <td className="p-2 font-semibold">
                              {f.detector_class}
                              {f.is_primary && (
                                <span className="ml-1 text-olive-dark">(main)</span>
                              )}
                              {f.is_excluded && (
                                <span className="ml-1 text-feedback-error">(excluded)</span>
                              )}
                            </td>
                            <td className="p-2 text-text-muted">{f.item_name}</td>
                            <td className="p-2 text-center">{f.measurement === "PRESENCE" ? "present" : f.expected_count}</td>
                            <td className="p-2 text-center font-bold">{f.detected_count}</td>
                            <td className={`p-2 font-semibold ${
                              ["MISSING", "SHORTFALL", "UNWANTED_PRESENT"].includes(f.outcome)
                                ? "text-feedback-error" : "text-feedback-success"
                            }`}>
                              {f.outcome.replace(/_/g, " ").toLowerCase()}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              {/* Visual evidence — behind the toggle */}
              {showVisual && (
                <>
                  {data.annotated_url && (
                    <section>
                      <h4 className="text-xs font-bold text-text-primary mb-2">
                        Detections ({data.detection_count})
                      </h4>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={data.annotated_url}
                        alt="Annotated detections"
                        className="w-full max-h-[420px] object-contain rounded-xl border border-olive-sage bg-black/5"
                      />
                    </section>
                  )}

                  <section>
                    <h4 className="text-xs font-bold text-text-primary mb-2">The photographic chain</h4>
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                      {data.chain.map((e) => (
                        <figure key={e.label} className="space-y-1">
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={e.url}
                            alt={e.label}
                            className="w-full aspect-square object-cover rounded-lg border border-olive-sage bg-black/5"
                          />
                          <figcaption className="text-[10px] text-text-muted">
                            <span className="font-semibold text-text-primary block">{e.label}</span>
                            {new Date(e.captured_at).toLocaleString()}
                            {e.capture_source === "DEV_UPLOAD" && (
                              <span className="block text-amber-700 font-semibold">uploaded, not camera</span>
                            )}
                            {e.quality?.metrics && (
                              <span className="block">sharpness {Math.round(e.quality.metrics.blur_score)}</span>
                            )}
                          </figcaption>
                        </figure>
                      ))}
                    </div>
                  </section>

                  {data.package_stages && (
                    <section>
                      <h4 className="text-xs font-bold text-text-primary mb-2">
                        Package comparison: {data.package_stages.attribution?.replace(/_/g, " ").toLowerCase()}
                      </h4>
                      <p className="text-[11px] text-text-muted mb-2">{data.package_stages.note}</p>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <StageScore label="Restaurant → door" stage={data.package_stages.dispatch_to_delivery} />
                        <StageScore label="Door → customer photo" stage={data.package_stages.delivery_to_complaint} />
                      </div>
                    </section>
                  )}
                </>
              )}

              {/* Transcript */}
              {data.conversation && (
                <section>
                  <h4 className="text-xs font-bold text-text-primary mb-2">
                    Conversation
                    {data.conversation.llm_model && (
                      <span className="ml-2 font-normal text-text-muted">
                        routed by {data.conversation.llm_model}
                        {data.conversation.llm_routing?.source === "fallback" && " (fallback)"}
                      </span>
                    )}
                  </h4>
                  <div className="space-y-1.5 max-h-72 overflow-y-auto pr-1">
                    {data.conversation.messages.map((m, i) => (
                      <div key={i} className={`flex gap-2 ${m.role === "CUSTOMER" ? "flex-row-reverse" : ""}`}>
                        <div className={`w-6 h-6 rounded-full flex items-center justify-center shrink-0 ${
                          m.role === "CUSTOMER" ? "bg-olive-light/40 text-olive-dark" : "bg-olive-dark text-cream-white"
                        }`}>
                          {m.role === "CUSTOMER" ? <UserIcon className="w-3 h-3" /> : <Bot className="w-3 h-3" />}
                        </div>
                        <div className={`max-w-[78%] px-2.5 py-1.5 rounded-xl text-[11px] ${
                          m.role === "CUSTOMER"
                            ? "bg-olive-dark text-cream-white"
                            : "bg-cream-white border border-olive-sage/60"
                        }`}>
                          {m.content}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
