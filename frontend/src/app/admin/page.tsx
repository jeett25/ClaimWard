"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  AlertTriangle,
  Edit3,
  Eye,
  Loader2,
  LogOut,
  RefreshCw,
  Save,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import EvidenceDrawer from "@/components/EvidenceDrawer";
import Logo from "@/components/Logo";
import TelemetryPanel from "@/components/admin/TelemetryPanel";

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

// A band is a reading of the score, so it is drawn as an edge on the row
// rather than as a filled chip. Three filled colours in a dense list is noise;
// an edge is legible at a glance and leaves the figures to carry the weight.
const BAND_STYLE: Record<string, string> = {
  TRUSTED: "border-outcome-ok",
  WATCH: "border-outcome-warn",
  HIGH_RISK: "border-outcome-danger",
};

const TABS = [
  { key: "dashboard", label: "Overview" },
  { key: "complaints", label: "Complaints" },
  { key: "telemetry", label: "Models" },
  { key: "trust", label: "Standing" },
  { key: "settings", label: "Settings" },
  { key: "refunds", label: "Refunds" },
  { key: "audit", label: "Audit" },
] as const;

const prettyWords = (value: string) => {
  const words = value.replace(/_/g, " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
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
    | "dashboard"
    | "complaints"
    | "telemetry"
    | "trust"
    | "settings"
    | "refunds"
    | "audit"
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
    router.push("/login");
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

  const pendingReview = metrics?.pending_ai_review ?? 0;
  const escalated = metrics?.escalated_complaints ?? 0;

  return (
    <div className="min-h-dvh bg-paper flex flex-col">
      <header className="bg-forest text-paper">
        <div className="mx-auto max-w-shell px-s sm:px-l py-s flex items-center justify-between gap-s">
          <span className="inline-flex items-center gap-2xs min-w-0">
            <Logo className="w-8 h-8 shrink-0" />
            <span className="min-w-0">
              <span className="block font-display text-xl truncate">ClaimWard</span>
              <span className="block text-sm text-paper/70 truncate">
                Oversight console
              </span>
            </span>
          </span>

          <div className="flex items-center gap-2xs shrink-0">
            <button
              onClick={loadAll}
              disabled={loading}
              className="whitespace-nowrap px-s py-2xs rounded-m border border-paper/40
                         inline-flex items-center gap-2xs
                         transition-colors duration-150 ease-out
                         hover:border-paper active:bg-forest-deep
                         disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <RefreshCw
                aria-hidden={true}
                className={`w-4 h-4 ${loading ? "motion-safe:animate-spin" : ""}`}
              />
              <span className="sr-only sm:not-sr-only">Refresh</span>
            </button>
            <button
              onClick={handleLogout}
              className="whitespace-nowrap px-s py-2xs rounded-m border border-paper/40
                         inline-flex items-center gap-2xs
                         transition-colors duration-150 ease-out
                         hover:border-paper active:bg-forest-deep"
            >
              <LogOut aria-hidden={true} className="w-4 h-4" />
              <span className="sr-only sm:not-sr-only">Sign out</span>
            </button>
          </div>
        </div>

        <nav
          aria-label="Console sections"
          className="mx-auto max-w-shell px-s sm:px-l flex gap-3xs overflow-x-auto"
        >
          {TABS.map((tab) => (
            <button
              key={tab.key}
              onClick={() => setActiveTab(tab.key)}
              aria-current={activeTab === tab.key ? "page" : undefined}
              className={`whitespace-nowrap px-s py-s border-b-2 transition-colors duration-150 ease-out ${
                activeTab === tab.key
                  ? "border-paper text-paper"
                  : "border-transparent text-paper/65 hover:text-paper"
              }`}
            >
              {tab.label}
            </button>
          ))}
          <span aria-hidden="true" className="flex-1" />
          <Link
            href="/admin/escalations"
            className="whitespace-nowrap px-s py-s text-paper/65 border-b-2 border-transparent
                       transition-colors duration-150 ease-out hover:text-paper"
          >
            Escalations
          </Link>
          <Link
            href="/admin/appeals"
            className="whitespace-nowrap px-s py-s text-paper/65 border-b-2 border-transparent
                       transition-colors duration-150 ease-out hover:text-paper"
          >
            Appeals
          </Link>
        </nav>
      </header>

      <main className="mx-auto max-w-shell w-full px-s sm:px-l py-l flex-1">
        {actionError && (
          <p
            role="alert"
            className="mb-m rounded-m border border-outcome-danger p-s
                       flex items-start gap-2xs text-outcome-danger"
          >
            <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
            <span className="break-words">{actionError}</span>
          </p>
        )}

        {/* The override panel, wherever it was opened from. */}
        {overrideComplaint && (
          <section className="mb-l rounded-l border-2 border-decision bg-paper-raised p-m">
            <div className="flex items-start justify-between gap-s">
              <div className="min-w-0">
                <h2 className="font-display text-2xl text-ink">
                  Override this decision
                </h2>
                <p className="figure-mono text-sm text-ink-muted">
                  {overrideComplaint.complaint_number}
                </p>
                <p className="text-ink-muted">
                  Order {overrideComplaint.order_number}, currently{" "}
                  {prettyWords(overrideComplaint.status)}
                </p>
              </div>
              <button
                onClick={() => setOverrideComplaint(null)}
                className="shrink-0 h-11 px-s rounded-m border border-rule text-ink-muted
                           whitespace-nowrap transition-colors duration-150 ease-out
                           hover:border-forest active:bg-paper-sunken"
              >
                Close
              </button>
            </div>

            {overrideError && (
              <p
                role="alert"
                className="mt-s rounded-m border border-outcome-danger p-s
                           flex items-start gap-2xs text-outcome-danger"
              >
                <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                <span className="break-words">{overrideError}</span>
              </p>
            )}

            <form onSubmit={handleApplyOverride} className="mt-m space-y-m">
              <div className="grid gap-m sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="override-decision"
                    className="block font-medium text-ink mb-2xs"
                  >
                    New decision
                  </label>
                  <select
                    id="override-decision"
                    value={overrideDecision}
                    onChange={(e) => setOverrideDecision(e.target.value)}
                    className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m text-ink
                               focus:outline-none focus-visible:outline-none"
                  >
                    <option value="APPROVED">Approved, pay the claim</option>
                    <option value="REJECTED">Rejected, refuse the claim</option>
                    <option value="ESCALATED">Escalated</option>
                    <option value="MANUAL_REVIEW">Manual review</option>
                  </select>
                </div>

                <div>
                  <label
                    htmlFor="override-amount"
                    className="block font-medium text-ink mb-2xs"
                  >
                    Refund amount
                  </label>
                  <input
                    id="override-amount"
                    type="number"
                    step="0.01"
                    min="0"
                    value={overrideRefundAmt}
                    onChange={(e) => setOverrideRefundAmt(e.target.value)}
                    className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m
                               figure-mono text-ink
                               focus:outline-none focus-visible:outline-none"
                  />
                  {/* An override is exempt from the refund percentage ceiling,
                      deliberately: it exists to handle what the rules got
                      wrong. It is NOT exempt from the two money invariants,
                      which the database enforces whatever is typed here. */}
                  <p className="mt-3xs text-sm text-ink-muted">
                    The ledger still refuses a second full refund on an order,
                    or anything beyond what remains refundable.
                  </p>
                </div>
              </div>

              <div>
                <label
                  htmlFor="override-reason"
                  className="block font-medium text-ink mb-2xs"
                >
                  Why you are overriding it
                </label>
                <textarea
                  id="override-reason"
                  rows={3}
                  required
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  placeholder="What you saw that the automated decision did not."
                  className="w-full p-s bg-paper border border-ink-faint rounded-m resize-y
                             text-ink placeholder:text-ink-faint
                             focus:outline-none focus-visible:outline-none"
                />
                <p className="mt-3xs text-sm text-ink-muted">
                  Required, and written to the audit log with your name against
                  it. The appellant never sees this text.
                </p>
              </div>

              <button
                type="submit"
                disabled={overrideSubmitting}
                className="w-full h-12 rounded-m bg-decision text-decision-ink font-medium
                           whitespace-nowrap inline-flex items-center justify-center gap-2xs
                           transition-opacity duration-150 ease-out
                           hover:opacity-90 active:opacity-80
                           disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {overrideSubmitting && (
                  <Loader2 aria-hidden={true} className="w-5 h-5 motion-safe:animate-spin" />
                )}
                {overrideSubmitting ? "Applying the override" : "Apply the override"}
              </button>
            </form>
          </section>
        )}

        {/* Overview */}
        {activeTab === "dashboard" && metrics && (
          <div className="space-y-l">
            <section>
              <h1 className="font-display text-3xl text-ink">Waiting on you</h1>
              <p className="mt-2xs text-ink-muted">
                Everything the automation could not settle on its own.
              </p>

              <div className="mt-s grid gap-s sm:grid-cols-3">
                <Link
                  href="/admin/escalations"
                  className="rounded-l border border-rule bg-paper-raised p-m
                             transition-colors duration-150 ease-out
                             hover:border-forest active:bg-paper-sunken"
                >
                  <span className="block figure-mono text-4xl text-ink">
                    {escalated}
                  </span>
                  <span className="block mt-2xs text-ink">In the escalation queue</span>
                  <span className="block text-sm text-ink-muted">
                    Oldest first, with no response time promised anywhere.
                  </span>
                </Link>

                <Link
                  href="/admin/appeals"
                  className="rounded-l border border-rule bg-paper-raised p-m
                             transition-colors duration-150 ease-out
                             hover:border-forest active:bg-paper-sunken"
                >
                  <span className="block font-display text-2xl text-ink">Appeals</span>
                  <span className="block mt-2xs text-sm text-ink-muted">
                    Each one names a specific event, never a score.
                  </span>
                </Link>

                <div className="rounded-l border border-rule bg-paper-raised p-m">
                  <span className="block figure-mono text-4xl text-ink">
                    {pendingReview}
                  </span>
                  <span className="block mt-2xs text-ink">Still being checked</span>
                  <span className="block text-sm text-ink-muted">
                    Running, or waiting on the customer’s second photograph.
                  </span>
                </div>
              </div>
            </section>

            <section>
              <h2 className="font-display text-2xl text-ink">The numbers</h2>
              <dl className="mt-s grid gap-s grid-cols-2 lg:grid-cols-4">
                {[
                  {
                    label: "Orders placed",
                    value: metrics.total_orders,
                    note: `${metrics.delivered_orders} delivered`,
                  },
                  {
                    label: "Complaints filed",
                    value: metrics.total_complaints,
                    note: `${pendingReview} still open`,
                  },
                  {
                    label: "Upheld",
                    value: metrics.approved_complaints,
                    note: `${metrics.rejected_complaints} refused`,
                  },
                  {
                    label: "Refunded",
                    value: `₹${parseFloat(metrics.total_refund_amount).toFixed(2)}`,
                    note: "Simulated ledger",
                  },
                ].map((stat) => (
                  <div
                    key={stat.label}
                    className="rounded-l border border-rule bg-paper-raised p-m"
                  >
                    <dt className="text-ink-muted">{stat.label}</dt>
                    <dd className="figure-mono text-3xl text-ink">{stat.value}</dd>
                    <dd className="text-sm text-ink-muted">{stat.note}</dd>
                  </div>
                ))}
              </dl>
            </section>
          </div>
        )}

        {/* Models -- fetches its own window, so no shared loader to feed it. */}
        {activeTab === "telemetry" && <TelemetryPanel />}

        {/* Complaints */}
        {activeTab === "complaints" && (
          <div>
            <h1 className="font-display text-3xl text-ink">Complaints</h1>
            <p className="mt-2xs text-ink-muted">
              What each model returned, and the decision that followed from it.
            </p>

            {complaints.length === 0 ? (
              <p className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                No complaints recorded.
              </p>
            ) : (
              <ul className="mt-m space-y-m">
                {complaints.map((c) => {
                  const inference = c.inference_results[0];
                  return (
                    <li
                      key={c.id}
                      className="rounded-l border border-rule bg-paper-raised p-m"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-s">
                        <div className="min-w-0">
                          <p className="figure-mono text-ink">{c.complaint_number}</p>
                          <p className="font-display text-2xl text-ink">
                            {prettyWords(c.status)}
                          </p>
                          <p className="text-sm text-ink-muted">
                            Order {c.order_number}, {prettyWords(c.category)},{" "}
                            {new Date(c.created_at).toLocaleString()}
                          </p>
                        </div>
                        <div className="flex gap-2xs shrink-0">
                          <button
                            onClick={() => setEvidenceFor(c)}
                            className="h-11 px-s rounded-m border border-forest text-forest
                                       font-medium whitespace-nowrap inline-flex items-center gap-2xs
                                       transition-colors duration-150 ease-out
                                       hover:bg-paper-sunken active:bg-paper-sunken"
                          >
                            <Eye aria-hidden={true} className="w-4 h-4" />
                            Evidence
                          </button>
                          <button
                            onClick={() => {
                              setOverrideComplaint(c);
                              setOverrideRefundAmt(c.refund_amount || "0.00");
                              setOverrideDecision(
                                c.status === "REJECTED" ? "APPROVED" : "REJECTED"
                              );
                            }}
                            className="h-11 px-s rounded-m bg-forest text-paper font-medium
                                       whitespace-nowrap inline-flex items-center gap-2xs
                                       transition-colors duration-150 ease-out
                                       hover:bg-forest-soft active:bg-forest-deep"
                          >
                            <Edit3 aria-hidden={true} className="w-4 h-4" />
                            Override
                          </button>
                        </div>
                      </div>

                      <p className="mt-s text-ink">
                        <span className="text-ink-muted">The claim: </span>
                        {c.description}
                      </p>

                      {inference && (
                        <dl className="mt-s grid gap-s sm:grid-cols-3 rounded-m border border-rule bg-paper p-s">
                          <div>
                            <dt className="text-ink-muted">Model</dt>
                            <dd className="figure-mono text-ink break-words">
                              {inference.model_name}
                            </dd>
                          </div>
                          <div>
                            <dt className="text-ink-muted">Returned</dt>
                            <dd className="text-ink">{inference.summary_verdict}</dd>
                          </div>
                          <div>
                            <dt className="text-ink-muted">Confidence</dt>
                            <dd className="figure-mono text-ink">
                              {(parseFloat(inference.confidence) * 100).toFixed(1)}%
                              <span className="text-ink-muted">
                                {" "}
                                in {inference.duration_ms}ms
                              </span>
                            </dd>
                          </div>
                        </dl>
                      )}

                      {c.latest_decision && (
                        <div className="mt-s rounded-m border border-rule bg-paper p-s">
                          <h3 className="font-medium text-forest">
                            Why it was decided that way
                          </h3>
                          <p className="mt-3xs text-ink-muted">
                            {c.latest_decision.explanation}
                          </p>
                        </div>
                      )}

                      {c.evidence_items.length > 0 && (
                        <ul className="mt-s flex flex-wrap gap-s">
                          {c.evidence_items.map((ev) => (
                            <li key={ev.id}>
                              <a
                                href={ev.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-2xs text-forest underline rounded-s"
                              >
                                <Eye aria-hidden={true} className="w-4 h-4" />
                                {ev.file_name}
                              </a>
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}

        {/* Standing */}
        {activeTab === "trust" && (
          <div>
            <h1 className="font-display text-3xl text-ink">Standing</h1>
            <p className="mt-2xs text-ink-muted max-w-prose">
              Derived from the complaint ledger, and visible here and nowhere
              else. Customers, restaurants and couriers never see their own
              figure, which is what stops it being played against.
            </p>

            {adjusting && (
              <form
                onSubmit={handleAdjustTrust}
                className="mt-m rounded-l border-2 border-forest bg-paper-raised p-m"
              >
                <div className="flex items-start justify-between gap-s">
                  <h2 className="font-display text-2xl text-ink">
                    Adjust {adjusting.name}
                  </h2>
                  <button
                    type="button"
                    onClick={() => setAdjusting(null)}
                    className="shrink-0 h-11 px-s rounded-m border border-rule text-ink-muted
                               whitespace-nowrap transition-colors duration-150 ease-out
                               hover:border-forest active:bg-paper-sunken"
                  >
                    Cancel
                  </button>
                </div>

                <div className="mt-m grid gap-m sm:grid-cols-3">
                  <div>
                    <label htmlFor="adjust-score" className="block font-medium text-ink mb-2xs">
                      New figure
                    </label>
                    <input
                      id="adjust-score"
                      type="number"
                      min="0"
                      max="100"
                      step="0.5"
                      required
                      value={adjustScore}
                      onChange={(e) => setAdjustScore(e.target.value)}
                      className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m
                                 figure-mono text-ink
                                 focus:outline-none focus-visible:outline-none"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label htmlFor="adjust-reason" className="block font-medium text-ink mb-2xs">
                      Reason
                    </label>
                    <input
                      id="adjust-reason"
                      type="text"
                      required
                      minLength={5}
                      value={adjustReason}
                      onChange={(e) => setAdjustReason(e.target.value)}
                      className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m text-ink
                                 focus:outline-none focus-visible:outline-none"
                    />
                    {/* The appellant is shown the event, never this text: an
                        admin writes it with the score on screen, so it is the
                        one place the number could leak out. */}
                    <p className="mt-3xs text-sm text-ink-muted">
                      Recorded in the ledger. Withheld from the subject, because
                      it is written while the figure is on screen.
                    </p>
                  </div>
                </div>

                <button
                  type="submit"
                  className="mt-m h-12 px-m rounded-m bg-forest text-paper font-medium whitespace-nowrap
                             transition-colors duration-150 ease-out
                             hover:bg-forest-soft active:bg-forest-deep"
                >
                  Apply the adjustment
                </button>
              </form>
            )}

            {trust.length === 0 ? (
              <p className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                No standing records yet.
              </p>
            ) : (
              <ul className="mt-m space-y-2xs">
                {trust.map((s) => {
                  const key = `${s.subject_type}:${s.subject_id}`;
                  const open = expandedTrust === key;
                  return (
                    <li
                      key={key}
                      className={`rounded-m border-l-4 border-y border-r border-rule bg-paper-raised ${
                        BAND_STYLE[s.band] ?? "border-l-rule-strong"
                      }`}
                    >
                      <div className="p-s flex flex-wrap items-center gap-x-m gap-y-2xs">
                        <span className="text-sm text-ink-muted w-20 shrink-0">
                          {SUBJECT_LABEL[s.subject_type]}
                        </span>
                        <span className="flex-1 min-w-[10rem] truncate text-ink">
                          {s.name}
                        </span>
                        <span className="figure-mono text-xl text-ink">
                          {s.score.toFixed(1)}
                        </span>
                        <span className="text-sm text-ink-muted w-24 shrink-0">
                          {prettyWords(s.band)}
                        </span>
                        <span className="text-sm text-ink-muted">
                          {s.confirmed_faults} of {s.orders}
                          {s.orders > 0 && (
                            <span className="figure-mono">
                              {" "}
                              ({s.fault_rate_per_100}/100)
                            </span>
                          )}
                        </span>
                        <button
                          onClick={() => setExpandedTrust(open ? null : key)}
                          aria-expanded={open}
                          className="whitespace-nowrap text-forest underline rounded-s"
                        >
                          {open ? "Hide" : "History"}
                          <span className="figure-mono"> {s.event_count}</span>
                        </button>
                        <button
                          onClick={() => {
                            setAdjusting(s);
                            setAdjustScore(String(s.score));
                          }}
                          className="h-10 px-s rounded-m border border-forest text-forest
                                     whitespace-nowrap inline-flex items-center gap-2xs
                                     transition-colors duration-150 ease-out
                                     hover:bg-paper-sunken active:bg-paper-sunken"
                        >
                          <Edit3 aria-hidden={true} className="w-4 h-4" />
                          Adjust
                        </button>
                      </div>

                      {open && (
                        <div className="border-t border-rule bg-paper p-s overflow-x-auto">
                          {s.recent_events.length === 0 ? (
                            <p className="text-ink-muted">No events recorded yet.</p>
                          ) : (
                            <table className="w-full text-left border-collapse min-w-[36rem]">
                              <caption className="sr-only">
                                Ledger events for {s.name}
                              </caption>
                              <thead>
                                <tr className="border-b border-rule-strong">
                                  <th scope="col" className="py-2xs pr-s font-medium text-forest">
                                    Change
                                  </th>
                                  <th scope="col" className="py-2xs pr-s font-medium text-forest">
                                    Event
                                  </th>
                                  <th scope="col" className="py-2xs pr-s font-medium text-forest">
                                    After
                                  </th>
                                  <th scope="col" className="py-2xs pr-s font-medium text-forest">
                                    Reason
                                  </th>
                                  <th scope="col" className="py-2xs font-medium text-forest">
                                    When
                                  </th>
                                </tr>
                              </thead>
                              <tbody>
                                {s.recent_events.map((e) => (
                                  <tr key={e.id} className="border-b border-rule">
                                    <td
                                      className={`py-2xs pr-s figure-mono ${
                                        e.delta < 0
                                          ? "text-outcome-danger"
                                          : e.delta > 0
                                          ? "text-outcome-ok"
                                          : "text-ink-muted"
                                      }`}
                                    >
                                      {e.delta > 0 ? "+" : ""}
                                      {e.delta}
                                    </td>
                                    <td className="py-2xs pr-s text-ink">
                                      {prettyWords(e.event_type)}
                                    </td>
                                    <td className="py-2xs pr-s figure-mono text-ink">
                                      {e.score_after}
                                    </td>
                                    <td className="py-2xs pr-s text-ink-muted max-w-[18rem] truncate">
                                      {e.reason}
                                    </td>
                                    <td className="py-2xs figure-mono text-sm text-ink-muted">
                                      {new Date(e.created_at).toLocaleString()}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}

        {/* Settings */}
        {activeTab === "settings" && (
          <div>
            <h1 className="font-display text-3xl text-ink">Settings</h1>
            <p className="mt-2xs text-ink-muted max-w-prose">
              These are rows in the database, not constants, so a change takes
              effect without a redeploy. Every one is written to the audit log.
            </p>

            <ul className="mt-m space-y-2xs">
              {Object.entries(settingsMap).map(([key, value]) => {
                const isBool = typeof value === "boolean";
                const isObject = typeof value === "object" && value !== null;
                const dirty =
                  settingDrafts[key] !== (isObject ? JSON.stringify(value) : String(value));
                return (
                  <li
                    key={key}
                    className={`rounded-m border bg-paper-raised p-s ${
                      dirty ? "border-decision" : "border-rule"
                    }`}
                  >
                    <div className="flex flex-wrap items-start gap-s">
                      <div className="flex-1 min-w-[14rem]">
                        <label htmlFor={`setting-${key}`} className="block text-ink">
                          {key.replace(/_/g, " ")}
                        </label>
                        {SETTING_HELP[key] && (
                          <p className="mt-3xs text-sm text-ink-muted">
                            {SETTING_HELP[key]}
                          </p>
                        )}
                      </div>

                      {isBool ? (
                        <select
                          id={`setting-${key}`}
                          value={settingDrafts[key]}
                          onChange={(e) =>
                            setSettingDrafts({ ...settingDrafts, [key]: e.target.value })
                          }
                          className="h-11 px-s bg-paper border border-ink-faint rounded-m text-ink
                                     focus:outline-none focus-visible:outline-none"
                        >
                          <option value="true">On</option>
                          <option value="false">Off</option>
                        </select>
                      ) : isObject ? (
                        <textarea
                          id={`setting-${key}`}
                          rows={3}
                          value={settingDrafts[key] ?? ""}
                          onChange={(e) =>
                            setSettingDrafts({ ...settingDrafts, [key]: e.target.value })
                          }
                          className="w-full sm:w-96 p-s bg-paper border border-ink-faint rounded-m
                                     figure-mono text-sm resize-y
                                     focus:outline-none focus-visible:outline-none"
                        />
                      ) : (
                        <input
                          id={`setting-${key}`}
                          type="text"
                          value={settingDrafts[key] ?? ""}
                          onChange={(e) =>
                            setSettingDrafts({ ...settingDrafts, [key]: e.target.value })
                          }
                          className="w-32 h-11 px-s bg-paper border border-ink-faint rounded-m
                                     figure-mono text-ink text-right
                                     focus:outline-none focus-visible:outline-none"
                        />
                      )}

                      <button
                        onClick={() => handleSaveSetting(key)}
                        disabled={!dirty || savingKey === key}
                        className="h-11 px-s rounded-m bg-forest text-paper font-medium
                                   whitespace-nowrap inline-flex items-center gap-2xs
                                   transition-colors duration-150 ease-out
                                   hover:bg-forest-soft active:bg-forest-deep
                                   disabled:opacity-40 disabled:cursor-not-allowed"
                      >
                        {savingKey === key ? (
                          <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
                        ) : (
                          <Save aria-hidden={true} className="w-4 h-4" />
                        )}
                        Save
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {/* Refunds */}
        {activeTab === "refunds" && (
          <div>
            <h1 className="font-display text-3xl text-ink">Refunds</h1>
            <p className="mt-2xs text-ink-muted max-w-prose">
              Append-only. At most one full refund per order, never more than
              the order was worth, written through a single conditional update
              so two requests at once cannot both succeed.
            </p>

            <div className="mt-m overflow-x-auto rounded-l border border-rule bg-paper-raised">
              <table className="w-full text-left border-collapse min-w-[48rem]">
                <caption className="sr-only">Every refund recorded</caption>
                <thead>
                  <tr className="border-b border-rule-strong">
                    {["Order", "Complaint", "Amount", "State", "Reason", "When"].map((h) => (
                      <th key={h} scope="col" className="p-s font-medium text-forest">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {refunds.map((tx) => (
                    <tr key={tx.id} className="border-b border-rule">
                      <td className="p-s figure-mono text-ink">{tx.order_number}</td>
                      <td className="p-s figure-mono text-sm text-ink-muted">
                        {tx.complaint_number}
                      </td>
                      <td className="p-s figure-mono text-ink">
                        ₹{parseFloat(tx.amount).toFixed(2)}
                      </td>
                      <td className="p-s text-ink-muted">{prettyWords(tx.status)}</td>
                      <td className="p-s text-ink-muted max-w-[18rem] truncate">
                        {tx.reason}
                      </td>
                      <td className="p-s figure-mono text-sm text-ink-muted">
                        {new Date(tx.created_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                  {refunds.length === 0 && (
                    <tr>
                      <td colSpan={6} className="p-xl text-center text-ink-muted">
                        No refunds recorded yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Audit */}
        {activeTab === "audit" && (
          <div>
            <h1 className="font-display text-3xl text-ink">Audit</h1>
            <p className="mt-2xs text-ink-muted max-w-prose">
              Every action an administrator took that the rules did not take by
              themselves.
            </p>

            <div className="mt-m overflow-x-auto rounded-l border border-rule bg-paper-raised">
              <table className="w-full text-left border-collapse min-w-[48rem]">
                <caption className="sr-only">Administrator actions</caption>
                <thead>
                  <tr className="border-b border-rule-strong">
                    {["Who", "Did what", "To", "Details", "When"].map((h) => (
                      <th key={h} scope="col" className="p-s font-medium text-forest">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {auditLogs.map((log) => (
                    <tr key={log.id} className="border-b border-rule">
                      <td className="p-s text-ink">{log.user_name}</td>
                      <td className="p-s text-ink">{prettyWords(log.action)}</td>
                      <td className="p-s figure-mono text-sm text-ink-muted">
                        {log.target_type} {log.target_id.slice(0, 8)}
                      </td>
                      <td className="p-s figure-mono text-sm text-ink-muted max-w-[20rem] truncate">
                        {JSON.stringify(log.details)}
                      </td>
                      <td className="p-s figure-mono text-sm text-ink-muted">
                        {new Date(log.created_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                  {auditLogs.length === 0 && (
                    <tr>
                      <td colSpan={5} className="p-xl text-center text-ink-muted">
                        Nothing logged yet.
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
