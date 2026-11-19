"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  ShieldAlert, Layers, CheckCircle2, XCircle, AlertTriangle, FileText,
  DollarSign, Clock, User, Eye, Edit3, ArrowRight, LogOut, RefreshCw
} from "lucide-react";
import { apiFetch } from "@/lib/api";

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

export default function AdminPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<"dashboard" | "complaints" | "refunds" | "audit">("dashboard");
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
      const [m, c, r, a] = await Promise.all([
        apiFetch<AdminMetrics>("/admin/metrics"),
        apiFetch<Complaint[]>("/admin/complaints"),
        apiFetch<RefundTx[]>("/admin/refunds"),
        apiFetch<AuditLog[]>("/admin/audit-logs"),
      ]);
      setMetrics(m);
      setComplaints(c);
      setRefunds(r);
      setAuditLogs(a);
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
        <div className="max-w-7xl mx-auto px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-olive-light flex items-center justify-center text-olive-dark font-black">
              🛡️
            </div>
            <div>
              <span className="font-extrabold text-base tracking-tight">Admin & Fraud Decision Support</span>
              <span className="text-[10px] block opacity-75 font-normal">Customer Care Oversight Console</span>
            </div>
          </div>

          <div className="flex items-center gap-3">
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
    </div>
  );
}
