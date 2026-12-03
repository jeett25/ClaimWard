"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  CheckCircle2, AlertTriangle, Eye, Edit3, LogOut, Save, Gauge,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import EvidenceDrawer from "@/components/EvidenceDrawer";

interface AdminMetrics {
  total_orders: number;
  active_orders: number;
  delivered_orders: number;
  total_complaints: number;
  pending_ai_review: number;
  approved_complaints: number;
  rejected_complaints: number;
  escalated_complaints: number;
  total_refund_amount: string;
}

interface Complaint {
  id: string;
  complaint_number: string;
  order_id: string;
  order_number: string;
  customer_id: string;
  category: string;
  affected_item_name?: string;
  description: string;
  status: string;
  created_at: string;
  refund_amount: string;
  evidence_items: {
    id: string;
    file_name: string;
    url: string;
  }[];
  inference_results: {
    id: string;
    model_name: string;
    status: string;
    summary_verdict: string;
    confidence: string;
    duration_ms: string;
  }[];
  decisions: {
    id: string;
    decision: string;
    recommended_refund_amount: string;
    explanation: string;
    is_automated: boolean;
    override_reason?: string;
    decided_at: string;
  }[];
  latest_decision?: {
    decision: string;
    recommended_refund_amount: string;
    explanation: string;
    is_automated: boolean;
    override_reason?: string;
  };
}

interface RefundTx {
  id: string;
  order_number: string;
  complaint_number: string;
  amount: string;
  status: string;
  reason: string;
  processed_by?: string;
  created_at: string;
}

interface AuditLog {
  id: string;
  user_name: string;
  action: string;
  target_type: string;
  target_id: string;
  details?: any;
  created_at: string;
}

interface TrustSummary {
  subject_type: string;
  subject_id: string;
  name: string;
  score: number;
  band: string;
  event_count: number;
  orders: number;
  confirmed_faults: number;
  fault_rate_per_100: number;
  recent_events: {
    id: string;
    event_type: string;
    delta: number;
    score_after: number;
    reason: string;
    created_at: string;
  }[];
}

const BAND_STYLE: Record<string, string> = {
  TRUSTED: "bg-feedback-success/15 text-feedback-success",
  WATCH: "bg-amber-100 text-amber-800",
  HIGH_RISK: "bg-feedback-error/15 text-feedback-error",
};

const SUBJECT_LABEL: Record<string, string> = {
  CUSTOMER: "Customer",
  DELIVERY_PARTNER: "Delivery",
  RESTAURANT: "Restaurant",
};

// Settings whose meaning is not obvious from the key alone.
const SETTING_HELP: Record<string, string> = {
  capture_window_seconds: "Seconds the customer has to take the photo once the camera opens. Enforced on the server.",
  duplicate_detection_enabled: "Refuse a complaint photo that has been submitted before. Turn OFF when demoing with repeated sample images.",
  dev_upload_enabled: "Allow choosing an image from the device instead of the live camera. Turn OFF for the presentation.",
  visual_evidence_enabled: "Show customers WHY a decision was made: annotated detections, the photo chain, the package comparison. ON for a demo, OFF in production so claimants cannot learn what the detector keys on.",
  scene_consistency_floor: "Below this similarity, a package photo is treated as showing a different order.",
  max_quality_retakes: "Blurry or dark photos allowed before the complaint is closed.",
  blur_threshold: "Sharpness floor. Lower is more forgiving — raise it only if blurry photos are getting through.",
  trust_auto_approve_floor: "Below this trust score nothing auto-approves; unverifiable claims go to a person.",
  goodwill_cap_per_window: "Unverifiable ingredient complaints resolved with an apology before they stop.",
  confidence_threshold_high: "Model confidence needed to decide automatically.",
  count_tolerance_percent: "How far a detected count may fall short before it counts as missing, as a fraction of what was expected. 0.15 allows one item short on a plate of eight and none on an order of three.",
};

export default function AdminPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<
    "dashboard" | "complaints" | "trust" | "settings" | "refunds" | "audit"
  >("dashboard");
  const [trust, setTrust] = useState<TrustSummary[]>([]);
  const [expandedTrust, setExpandedTrust] = useState<string | null>(null);
  const [adjusting, setAdjusting] = useState<TrustSummary | null>(null);
  const [adjustScore, setAdjustScore] = useState("100");
  const [adjustReason, setAdjustReason] = useState("");
  const [settingsMap, setSettingsMap] = useState<Record<string, any>>({});
  const [settingDrafts, setSettingDrafts] = useState<Record<string, string>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [evidenceFor, setEvidenceFor] = useState<Complaint | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<AdminMetrics | null>(null);
  const [complaints, setComplaints] = useState<Complaint[]>([]);
  const [refunds, setRefunds] = useState<RefundTx[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLog[]>([]);
  const [loading, setLoading] = useState(false);

  // Override Modal
  const [overrideComplaint, setOverrideComplaint] = useState<Complaint | null>(null);
  const [overrideDecision, setOverrideDecision] = useState("APPROVED");
  const [overrideRefundAmt, setOverrideRefundAmt] = useState("0.00");
  const [overrideReason, setOverrideReason] = useState("");
  const [overrideSubmitting, setOverrideSubmitting] = useState(false);
  const [overrideError, setOverrideError] = useState<string | null>(null);

  useEffect(() => {
    loadAll();
  }, []);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [m, c, r, a, tr, st] = await Promise.all([
        apiFetch<AdminMetrics>("/admin/metrics"),
        apiFetch<Complaint[]>("/admin/complaints"),
        apiFetch<RefundTx[]>("/admin/refunds"),
        apiFetch<AuditLog[]>("/admin/audit-logs"),
        apiFetch<TrustSummary[]>("/admin/trust"),
        apiFetch<{ settings: Record<string, any> }>("/admin/settings"),
      ]);
      setMetrics(m);
      setComplaints(c);
      setRefunds(r);
      setAuditLogs(a);
      setTrust(tr);
      setSettingsMap(st.settings);
      setSettingDrafts(
        Object.fromEntries(
          Object.entries(st.settings).map(([k, v]) => [
            k,
            typeof v === "object" ? JSON.stringify(v) : String(v),
          ])
        )
      );
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    await apiFetch("/auth/logout", { method: "POST" });
    if (typeof window !== "undefined") localStorage.clear();
    router.push("/");
  };

  const handleAdjustTrust = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!adjusting) return;
    setActionError(null);
    try {
      await apiFetch("/admin/trust/adjust", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subject_type: adjusting.subject_type,
          subject_id: adjusting.subject_id,
          new_score: parseFloat(adjustScore),
          reason: adjustReason,
        }),
      });
      setAdjusting(null);
      setAdjustReason("");
      await loadAll();
    } catch (err: any) {
      setActionError(err.message || "The score could not be adjusted.");
    }
  };

  const handleSaveSetting = async (key: string) => {
    setSavingKey(key);
    setActionError(null);
    const raw = settingDrafts[key];
    const original = settingsMap[key];

    // Keep the stored type: a number must not become the string "30".
    let value: any = raw;
    if (typeof original === "boolean") value = raw === "true";
    else if (typeof original === "number") value = Number(raw);
    else if (typeof original === "object") {
      try { value = JSON.parse(raw); } catch { 
        setActionError(`${key}: that is not valid JSON.`);
        setSavingKey(null);
        return;
      }
    }

    try {
      await apiFetch("/admin/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key, value }),
      });
      await loadAll();
    } catch (err: any) {
      setActionError(err.message || "That setting could not be saved.");
    } finally {
      setSavingKey(null);
    }
  };

  const handleApplyOverride = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!overrideComplaint) return;
    setOverrideSubmitting(true);
    setOverrideError(null);

    try {
      await apiFetch(`/admin/complaints/${overrideComplaint.id}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision: overrideDecision,
          override_reason: overrideReason,
          refund_amount: parseFloat(overrideRefundAmt),
        }),
      });

      setOverrideComplaint(null);
      setOverrideReason("");
      await loadAll();
    } catch (err: any) {
      setOverrideError(err.message || "Override failed.");
    } finally {
      setOverrideSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-cream-white flex flex-col">
      {/* Header */}
      <header className="bg-olive-dark text-cream-white sticky top-0 z-40 shadow-sm">
        <div className="max-w-7xl mx-auto px-3 sm:px-4 py-2.5 sm:py-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-olive-light flex items-center justify-center text-olive-dark font-black">
              🛡️
            </div>
            <div>
              <span className="font-extrabold text-base tracking-tight">Admin & Fraud Decision Support</span>
              <span className="text-[10px] block opacity-75 font-normal">Customer Care Oversight Console</span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
            <button
              onClick={() => setActiveTab("dashboard")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "dashboard" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Dashboard
            </button>
            <button
              onClick={() => setActiveTab("complaints")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "complaints" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              AI Complaints ({complaints.length})
            </button>
            {/* A route, not a tab: the review queue lives at its own URL so a
                reviewer can be linked straight to it, and so this file does not
                grow a seventh screen. */}
            <button
              onClick={() => router.push("/admin/escalations")}
              className="px-3 py-1.5 text-xs font-semibold rounded-lg transition hover:bg-olive-dark/80"
            >
              Review Queue
            </button>
            <button
              onClick={() => router.push("/admin/appeals")}
              className="px-3 py-1.5 text-xs font-semibold rounded-lg transition hover:bg-olive-dark/80"
            >
              Appeals
            </button>
            <button
              onClick={() => setActiveTab("trust")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "trust" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Trust
            </button>
            <button
              onClick={() => setActiveTab("settings")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "settings" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Settings
            </button>
            <button
              onClick={() => setActiveTab("refunds")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "refunds" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Refund Ledger
            </button>
            <button
              onClick={() => setActiveTab("audit")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "audit" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Audit Logs
            </button>
            <button
              onClick={handleLogout}
              className="p-1.5 hover:bg-red-800/50 rounded-lg text-cream-white/80 hover:text-white transition"
              title="Sign Out"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-7xl mx-auto px-4 py-6 flex-1 w-full space-y-6">
        {/* Override Modal */}
        {overrideComplaint && (
          <div className="bg-cream-ivory border-2 border-olive-dark rounded-2xl p-6 shadow-xl space-y-4">
            <div className="flex justify-between items-center pb-3 border-b border-olive-sage">
              <div>
                <h3 className="font-bold text-base text-text-primary">
                  Manual Admin Override: {overrideComplaint.complaint_number}
                </h3>
                <p className="text-xs text-text-muted">
                  Order {overrideComplaint.order_number} • Current Status: {overrideComplaint.status}
                </p>
              </div>
              <button
                onClick={() => setOverrideComplaint(null)}
                className="text-xs text-text-muted hover:text-text-primary"
              >
                Close
              </button>
            </div>

            {overrideError && (
              <div className="p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-xs font-medium">
                {overrideError}
              </div>
            )}

            <form onSubmit={handleApplyOverride} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium text-text-primary mb-1">
                    New Decision Authority
                  </label>
                  <select
                    value={overrideDecision}
                    onChange={(e) => setOverrideDecision(e.target.value)}
                    className="w-full p-2.5 text-xs bg-cream-white border border-olive-sage rounded-xl focus:outline-none"
                  >
                    <option value="APPROVED">APPROVED (Grant Refund)</option>
                    <option value="REJECTED">REJECTED (Deny Claim)</option>
                    <option value="ESCALATED">ESCALATED (Senior Escalation)</option>
                    <option value="MANUAL_REVIEW">MANUAL_REVIEW (Further Investigation)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-medium text-text-primary mb-1">
                    Refund Amount (₹ INR) — Strict DB Limits Enforced
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={overrideRefundAmt}
                    onChange={(e) => setOverrideRefundAmt(e.target.value)}
                    className="w-full p-2.5 text-xs bg-cream-white border border-olive-sage rounded-xl focus:outline-none font-bold"
                  />
                  <p className="text-[10px] text-text-muted mt-0.5">
                    Cannot exceed remaining refundable balance or issue duplicate full refunds.
                  </p>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-text-primary mb-1">
                  Supervisor Audit Reason (Mandatory)
                </label>
                <textarea
                  rows={2}
                  required
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  placeholder="State the justification for manual intervention (e.g. visual evidence confirmation)..."
                  className="w-full p-2.5 text-xs bg-cream-white border border-olive-sage rounded-xl focus:outline-none"
                />
              </div>

              <button
                type="submit"
                disabled={overrideSubmitting}
                className="w-full py-2.5 bg-olive-dark text-white font-bold rounded-xl text-xs shadow hover:bg-olive-dark/95 transition disabled:opacity-50"
              >
                {overrideSubmitting ? "Executing Transactional Override..." : "Confirm & Execute Override"}
              </button>
            </form>
          </div>
        )}

        {/* TAB 1: METRICS DASHBOARD */}
        {activeTab === "dashboard" && metrics && (
          <div className="space-y-6">
            <h2 className="text-xl font-bold text-text-primary">System Operations Overview</h2>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
              <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-4 shadow-sm">
                <div className="text-xs text-text-muted font-medium">Total Orders Placed</div>
                <div className="text-2xl font-black text-olive-dark mt-1">{metrics.total_orders}</div>
                <div className="text-[11px] text-text-muted mt-1">{metrics.delivered_orders} Delivered Successfully</div>
              </div>

              <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-4 shadow-sm">
                <div className="text-xs text-text-muted font-medium">Total Complaints</div>
                <div className="text-2xl font-black text-text-primary mt-1">{metrics.total_complaints}</div>
                <div className="text-[11px] text-amber-700 mt-1">{metrics.pending_ai_review} Under Review</div>
              </div>

              <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-4 shadow-sm">
                <div className="text-xs text-text-muted font-medium">Approved / Resolved</div>
                <div className="text-2xl font-black text-feedback-success mt-1">{metrics.approved_complaints}</div>
                <div className="text-[11px] text-feedback-error mt-1">{metrics.rejected_complaints} Rejected Claims</div>
              </div>

              <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-4 shadow-sm">
                <div className="text-xs text-text-muted font-medium">Total Refunds Granted</div>
                <div className="text-2xl font-black text-olive-dark mt-1">
                  ₹{parseFloat(metrics.total_refund_amount).toFixed(2)}
                </div>
                <div className="text-[11px] text-text-muted mt-1">Protected by Invariants</div>
              </div>
            </div>

            {/* Quick Links / Status */}
            <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-5 shadow-sm space-y-3">
              <h3 className="font-bold text-sm text-text-primary">Multimodal Verification Architecture</h3>
              <p className="text-xs text-text-muted leading-relaxed">
                FoodGuard routes customer complaint categories deterministically to four specialized vision models:
                <br />• <strong>Missing / Shortage</strong>: FoodSeg103 + Roboflow YOLOv11s (104 classes with item detection mapping).
                <br />• <strong>Spillage</strong>: Ultralytics YOLOv11s neat vs spill classifier.
                <br />• <strong>Foreign Object</strong>: Food contaminant YOLOv11s model (insects, plastics, safe food).
                <br />• <strong>Packaging Tampering</strong>: DINOv2 ViT visual token matcher with fitted scoring threshold.
              </p>
            </div>
          </div>
        )}

        {/* TAB 2: COMPLAINTS & AI FINDINGS */}
        {activeTab === "complaints" && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-bold text-text-primary">Complaint Verification & Decisions</h2>
                <p className="text-xs text-text-muted">
                  Inspect raw model predictions, confidence scores, and perform manual supervisor overrides
                </p>
              </div>
              <button
                onClick={loadAll}
                className="px-3 py-1.5 bg-olive-sage/30 hover:bg-olive-sage/50 text-olive-dark text-xs font-semibold rounded-lg"
              >
                Refresh Complaints
              </button>
            </div>

            {complaints.length === 0 ? (
              <div className="bg-cream-ivory border border-olive-sage/60 rounded-2xl p-12 text-center text-text-muted text-sm">
                No customer complaints recorded.
              </div>
            ) : (
              <div className="space-y-4">
                {complaints.map((c) => (
                  <div
                    key={c.id}
                    className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-5 shadow-sm space-y-4"
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3 border-b border-olive-sage/40 gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-extrabold text-sm text-text-primary">{c.complaint_number}</span>
                          <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-olive-sage/40 text-olive-dark">
                            Order {c.order_number}
                          </span>
                        </div>
                        <span className="text-[11px] text-text-muted">
                          {c.category.replace(/_/g, " ")} • Filed {new Date(c.created_at).toLocaleString()}
                        </span>
                      </div>

                      <div className="flex items-center gap-3">
                        <span className={`text-xs font-bold px-3 py-1 rounded-full ${
                          c.status === "APPROVED" || c.status === "RESOLVED"
                            ? "bg-feedback-success/15 text-feedback-success"
                            : c.status === "REJECTED"
                            ? "bg-feedback-error/15 text-feedback-error"
                            : "bg-amber-100 text-amber-800"
                        }`}>
                          {c.status}
                        </span>

                        <button
                          onClick={() => setEvidenceFor(c)}
                          className="px-3 py-1 bg-olive-sage/40 hover:bg-olive-sage/60 text-olive-dark text-xs font-semibold rounded-lg flex items-center gap-1"
                        >
                          <Eye className="w-3.5 h-3.5" /> Evidence
                        </button>

                        <button
                          onClick={() => {
                            setOverrideComplaint(c);
                            setOverrideRefundAmt(c.refund_amount || "0.00");
                            setOverrideDecision(c.status === "REJECTED" ? "APPROVED" : "REJECTED");
                          }}
                          className="px-3 py-1 bg-olive-dark hover:bg-olive-dark/90 text-white text-xs font-semibold rounded-lg shadow-sm flex items-center gap-1"
                        >
                          <Edit3 className="w-3.5 h-3.5" /> Override
                        </button>
                      </div>
                    </div>

                    <p className="text-xs text-text-primary">
                      <strong className="font-semibold">Customer Claim:</strong> {c.description}
                    </p>

                    {/* AI Inference Detail */}
                    {c.inference_results.length > 0 && (
                      <div className="bg-cream-white p-3 rounded-xl border border-olive-sage/40 space-y-2">
                        <div className="flex items-center justify-between text-xs font-bold text-olive-dark">
                          <span>AI Model: {c.inference_results[0].model_name}</span>
                          <span>Duration: {c.inference_results[0].duration_ms}ms</span>
                        </div>
                        <div className="flex items-center gap-4 text-xs text-text-muted">
                          <span>Verdict: <strong className="text-text-primary">{c.inference_results[0].summary_verdict}</strong></span>
                          <span>Confidence: <strong className="text-text-primary">{(parseFloat(c.inference_results[0].confidence) * 100).toFixed(1)}%</strong></span>
                        </div>
                      </div>
                    )}

                    {/* Decision Explanation */}
                    {c.latest_decision && (
                      <div className="bg-olive-sage/20 p-3 rounded-xl text-xs text-text-primary">
                        <div className="font-bold text-olive-dark mb-0.5">Decision Finding & Rationale:</div>
                        <p className="text-[11px] text-text-muted leading-relaxed">
                          {c.latest_decision.explanation}
                        </p>
                      </div>
                    )}

                    {/* Evidence Photos */}
                    {c.evidence_items.length > 0 && (
                      <div className="pt-2 flex items-center gap-3">
                        {c.evidence_items.map((ev) => (
                          <a
                            key={ev.id}
                            href={ev.url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-xs text-olive-dark hover:underline font-semibold"
                          >
                            <Eye className="w-3.5 h-3.5" /> View Photo Evidence ({ev.file_name})
                          </a>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB: TRUST SCORES */}
        {activeTab === "trust" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg sm:text-xl font-bold text-text-primary">Trust Standing</h2>
              <p className="text-[11px] sm:text-xs text-text-muted">
                Derived from the complaint ledger. Admin-visible only — customers,
                restaurants and couriers never see their own score.
              </p>
            </div>

            {actionError && (
              <div className="p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-xs">
                {actionError}
              </div>
            )}

            {adjusting && (
              <form onSubmit={handleAdjustTrust} className="bg-cream-ivory border-2 border-olive-dark rounded-2xl p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="font-bold text-sm">Adjust: {adjusting.name}</h3>
                  <button type="button" onClick={() => setAdjusting(null)} className="text-xs text-text-muted">Cancel</button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-[11px] font-medium mb-1">New score (0–100)</label>
                    <input
                      type="number" min="0" max="100" step="0.5" required
                      value={adjustScore}
                      onChange={(e) => setAdjustScore(e.target.value)}
                      className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] font-medium mb-1">Reason (recorded in the ledger)</label>
                    <input
                      type="text" required minLength={5}
                      value={adjustReason}
                      onChange={(e) => setAdjustReason(e.target.value)}
                      className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg"
                    />
                  </div>
                </div>
                <button type="submit" className="px-4 py-2 bg-olive-dark text-white text-xs font-bold rounded-xl">
                  Apply adjustment
                </button>
              </form>
            )}

            <div className="space-y-2">
              {trust.map((s) => {
                const key = `${s.subject_type}:${s.subject_id}`;
                const open = expandedTrust === key;
                return (
                  <div key={key} className="bg-cream-ivory border border-olive-sage/70 rounded-xl overflow-hidden">
                    <div className="p-3 flex flex-wrap items-center gap-x-3 gap-y-2">
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-olive-sage/40 text-olive-dark">
                        {SUBJECT_LABEL[s.subject_type]}
                      </span>
                      <span className="font-bold text-xs text-text-primary flex-1 min-w-[120px] truncate">{s.name}</span>
                      <span className={`text-xs font-bold px-2.5 py-0.5 rounded-full ${BAND_STYLE[s.band]}`}>
                        {s.score.toFixed(1)} · {s.band.replace("_", " ")}
                      </span>
                      <span className="text-[11px] text-text-muted">
                        {s.confirmed_faults} fault{s.confirmed_faults === 1 ? "" : "s"} / {s.orders} orders
                        {s.orders > 0 && <span className="ml-1 font-semibold">({s.fault_rate_per_100}/100)</span>}
                      </span>
                      <button
                        onClick={() => setExpandedTrust(open ? null : key)}
                        className="text-[11px] text-olive-dark font-semibold hover:underline"
                      >
                        {open ? "Hide" : "History"} ({s.event_count})
                      </button>
                      <button
                        onClick={() => { setAdjusting(s); setAdjustScore(String(s.score)); }}
                        className="px-2.5 py-1 bg-olive-dark text-white text-[11px] font-semibold rounded-lg flex items-center gap-1"
                      >
                        <Edit3 className="w-3 h-3" /> Adjust
                      </button>
                    </div>

                    {open && (
                      <div className="border-t border-olive-sage/50 bg-cream-white/60 p-3 space-y-1.5">
                        {s.recent_events.length === 0 && (
                          <div className="text-[11px] text-text-muted">No events recorded yet.</div>
                        )}
                        {s.recent_events.map((e) => (
                          <div key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] border-b border-olive-sage/20 pb-1.5 last:border-0">
                            <span className={`font-bold w-14 ${
                              e.delta < 0 ? "text-feedback-error" : e.delta > 0 ? "text-feedback-success" : "text-text-muted"
                            }`}>
                              {e.delta > 0 ? "+" : ""}{e.delta}
                            </span>
                            <span className="font-semibold text-text-primary">{e.event_type.replace(/_/g, " ").toLowerCase()}</span>
                            <span className="text-text-muted">→ {e.score_after}</span>
                            <span className="text-text-muted flex-1 min-w-[160px] truncate">{e.reason}</span>
                            <span className="text-text-muted/70">{new Date(e.created_at).toLocaleString()}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
              {trust.length === 0 && (
                <div className="bg-cream-ivory border border-olive-sage/60 rounded-2xl p-10 text-center text-text-muted text-sm">
                  No trust records yet.
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB: SETTINGS */}
        {activeTab === "settings" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg sm:text-xl font-bold text-text-primary">Operational Settings</h2>
              <p className="text-[11px] sm:text-xs text-text-muted">
                Changed live, no redeploy. Every change is written to the audit log.
              </p>
            </div>

            {actionError && (
              <div className="p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-xs">
                {actionError}
              </div>
            )}

            <div className="space-y-2">
              {Object.entries(settingsMap).map(([key, value]) => {
                const isBool = typeof value === "boolean";
                const isObject = typeof value === "object" && value !== null;
                const dirty = settingDrafts[key] !== (isObject ? JSON.stringify(value) : String(value));
                return (
                  <div key={key} className="bg-cream-ivory border border-olive-sage/70 rounded-xl p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <div className="flex-1 min-w-[180px]">
                        <div className="font-bold text-xs text-text-primary">
                          {key.replace(/_/g, " ")}
                        </div>
                        {SETTING_HELP[key] && (
                          <div className="text-[10px] text-text-muted mt-0.5">{SETTING_HELP[key]}</div>
                        )}
                      </div>

                      {isBool ? (
                        <select
                          value={settingDrafts[key]}
                          onChange={(e) => setSettingDrafts({ ...settingDrafts, [key]: e.target.value })}
                          className="p-1.5 text-xs bg-cream-white border border-olive-sage rounded-lg"
                        >
                          <option value="true">On</option>
                          <option value="false">Off</option>
                        </select>
                      ) : isObject ? (
                        <textarea
                          rows={3}
                          value={settingDrafts[key] ?? ""}
                          onChange={(e) => setSettingDrafts({ ...settingDrafts, [key]: e.target.value })}
                          className="w-full sm:w-96 p-2 text-[10px] font-mono bg-cream-white border border-olive-sage rounded-lg"
                        />
                      ) : (
                        <input
                          type="text"
                          value={settingDrafts[key] ?? ""}
                          onChange={(e) => setSettingDrafts({ ...settingDrafts, [key]: e.target.value })}
                          className="w-28 p-1.5 text-xs bg-cream-white border border-olive-sage rounded-lg text-right"
                        />
                      )}

                      <button
                        onClick={() => handleSaveSetting(key)}
                        disabled={!dirty || savingKey === key}
                        className="px-2.5 py-1.5 bg-olive-dark text-white text-[11px] font-semibold rounded-lg flex items-center gap-1 disabled:opacity-30"
                      >
                        <Save className="w-3 h-3" />
                        {savingKey === key ? "Saving…" : "Save"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* TAB 3: REFUND LEDGER */}
        {activeTab === "refunds" && (
          <div className="space-y-4">
            <h2 className="text-xl font-bold text-text-primary">Financial Refund Ledger</h2>
            <p className="text-xs text-text-muted">
              Immutable ledger of simulated refunds. Governed by Rules A-E (No duplicate full refunds, cumulative limit capped).
            </p>

            <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl overflow-hidden shadow-sm">
              <table className="w-full text-left text-xs">
                <thead className="bg-olive-sage/40 text-text-primary font-bold border-b border-olive-sage/60">
                  <tr>
                    <th className="p-3">Order Number</th>
                    <th className="p-3">Complaint</th>
                    <th className="p-3">Amount</th>
                    <th className="p-3">Status</th>
                    <th className="p-3">Reason</th>
                    <th className="p-3">Timestamp</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-olive-sage/30">
                  {refunds.map((tx) => (
                    <tr key={tx.id} className="hover:bg-cream-white/50">
                      <td className="p-3 font-bold">{tx.order_number}</td>
                      <td className="p-3 text-text-muted">{tx.complaint_number}</td>
                      <td className="p-3 font-extrabold text-feedback-success">₹{parseFloat(tx.amount).toFixed(2)}</td>
                      <td className="p-3 font-semibold text-olive-dark">{tx.status}</td>
                      <td className="p-3 text-[11px] text-text-muted max-w-xs truncate">{tx.reason}</td>
                      <td className="p-3 text-[11px] text-text-muted">{new Date(tx.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                  {refunds.length === 0 && (
                    <tr>
                      <td colSpan={6} className="p-6 text-center text-text-muted">
                        No refund transactions executed yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* TAB 4: AUDIT LOGS */}
        {activeTab === "audit" && (
          <div className="space-y-4">
            <h2 className="text-xl font-bold text-text-primary">System Security & Action Audit Trail</h2>

            <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl overflow-hidden shadow-sm">
              <table className="w-full text-left text-xs">
                <thead className="bg-olive-sage/40 text-text-primary font-bold border-b border-olive-sage/60">
                  <tr>
                    <th className="p-3">Actor</th>
                    <th className="p-3">Action</th>
                    <th className="p-3">Target</th>
                    <th className="p-3">Details</th>
                    <th className="p-3">Timestamp</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-olive-sage/30">
                  {auditLogs.map((log) => (
                    <tr key={log.id} className="hover:bg-cream-white/50">
                      <td className="p-3 font-bold">{log.user_name}</td>
                      <td className="p-3 font-semibold text-olive-dark">{log.action}</td>
                      <td className="p-3 text-text-muted">{log.target_type} ({log.target_id.slice(0, 8)}...)</td>
                      <td className="p-3 text-[11px] text-text-muted max-w-sm truncate">{JSON.stringify(log.details)}</td>
                      <td className="p-3 text-[11px] text-text-muted">{new Date(log.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                  {auditLogs.length === 0 && (
                    <tr>
                      <td colSpan={5} className="p-6 text-center text-text-muted">
                        No admin override actions logged yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </main>

      {evidenceFor && (
        <EvidenceDrawer
          complaintId={evidenceFor.id}
          complaintNumber={evidenceFor.complaint_number}
          onClose={() => setEvidenceFor(null)}
        />
      )}
    </div>
  );
}
