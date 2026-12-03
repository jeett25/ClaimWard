"use client";

/**
 * The review queue: complaints the automation did not settle.
 *
 * A separate route rather than another tab inside admin/page.tsx, which is
 * already 902 lines. Adding two screens to it would make the Phase 3 UI pass
 * harder, and a new route is additive and risk-free.
 *
 * Two things here are deliberate rather than stylistic:
 *
 * - **Oldest first.** The server sorts that way and this screen does not
 *   re-sort. A review queue ordered newest-first starves its oldest items,
 *   which are exactly the ones someone has been waiting on.
 * - **Age, not an SLA.** Nothing in the system enforces a response time, so
 *   nothing here claims one. Age is shown and coloured past a threshold the
 *   reviewer can see; it is a prompt to a person, not a promise to a customer.
 */

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle, ArrowLeft, Clock, RefreshCw, ShieldAlert, User as UserIcon,
} from "lucide-react";
import { apiFetch } from "@/lib/api";

// Hours after which a queue row is tinted. Not an SLA: a visual prompt only.
const STALE_AFTER_HOURS = 48;

interface QueueRow {
  id: string;
  complaint_number: string;
  order_number: string;
  customer_name: string;
  category: string;
  claim_magnitude: string | null;
  status: string;
  attempt_count: number;
  customer_requested: boolean;
  created_at: string;
  age_hours: number;
  order_total: string | null;
  decision: string | null;
  explanation: string | null;
}

interface TrustBlock {
  name: string;
  score: number;
  band: string;
  orders: number;
  confirmed_faults: number;
  fault_rate_per_100: number;
  recent_events: { event_type: string; delta: number; reason: string }[];
}

interface ReviewBody {
  complaint_number: string;
  category: string;
  status: string;
  claim_magnitude: string | null;
  decision: string | null;
  refund_amount: string;
  summary: string | null;
  reasoning: string[];
  attempts: number;
  age_hours: number;
  human_review_eligible: boolean;
  human_review_requested_at: string | null;
  models: {
    model_name: string;
    summary_verdict: string;
    confidence: number;
    status: string;
    error_message: string | null;
  }[];
  attempt_photos: {
    attempt_number: number;
    file_name: string;
    url: string;
    capture_source: string;
  }[];
  conversation?: {
    messages: { role: string; message_type: string; content: string }[];
  };
  parties: {
    customer: TrustBlock | null;
    restaurant: TrustBlock | null;
    delivery_partner: TrustBlock | null;
  };
}

function Party({ label, block }: { label: string; block: TrustBlock | null }) {
  if (!block) {
    return (
      <div className="rounded-lg border border-olive-sage bg-cream-ivory p-3">
        <p className="text-xs uppercase tracking-wide text-text-muted">{label}</p>
        <p className="mt-1 text-sm text-text-muted">Not assigned</p>
      </div>
    );
  }
  const bandTone =
    block.band === "HIGH_RISK"
      ? "text-feedback-error"
      : block.band === "WATCH"
      ? "text-amber-700"
      : "text-feedback-success";

  return (
    <div className="rounded-lg border border-olive-sage bg-cream-white p-3">
      <p className="text-xs uppercase tracking-wide text-text-muted">{label}</p>
      <p className="mt-1 truncate text-sm font-medium text-text-primary">{block.name}</p>
      <div className="mt-2 flex items-baseline gap-2">
        <span className="text-2xl font-semibold text-text-primary">{block.score}</span>
        <span className={`text-xs font-medium ${bandTone}`}>
          {block.band.replace("_", " ")}
        </span>
      </div>
      {/* The honest number to read beside a score: penalties alone cannot
          compare a 500-order kitchen with a 50-order one. */}
      <p className="mt-1 text-xs text-text-muted">
        {block.confirmed_faults} confirmed fault
        {block.confirmed_faults === 1 ? "" : "s"} in {block.orders} order
        {block.orders === 1 ? "" : "s"}
        {block.orders > 0 && <> · {block.fault_rate_per_100} per 100</>}
      </p>
    </div>
  );
}

export default function EscalationsPage() {
  const router = useRouter();
  const [rows, setRows] = useState<QueueRow[]>([]);
  const [selected, setSelected] = useState<ReviewBody | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setRows(await apiFetch<QueueRow[]>("/admin/escalations"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the queue.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function openReview(id: string) {
    setError(null);
    try {
      setSelected(await apiFetch<ReviewBody>(`/admin/complaints/${id}/review`));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the review.");
    }
  }

  return (
    <main className="min-h-screen bg-cream-ivory px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-6xl">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <button
              onClick={() => router.push("/admin")}
              className="mb-2 inline-flex items-center gap-1 text-sm text-text-muted hover:text-olive-dark"
            >
              <ArrowLeft className="h-4 w-4" /> Admin
            </button>
            <h1 className="text-2xl font-semibold text-text-primary">Review queue</h1>
            <p className="mt-1 text-sm text-text-muted">
              Complaints the automation did not settle. Oldest first.
            </p>
          </div>
          <button
            onClick={() => void load()}
            className="inline-flex items-center gap-2 rounded-lg border border-olive-sage bg-cream-white px-3 py-2 text-sm text-text-primary hover:bg-olive-sage"
          >
            <RefreshCw className="h-4 w-4" /> Refresh
          </button>
        </div>

        {error && (
          <div className="mb-4 flex items-start gap-2 rounded-lg border border-feedback-error bg-red-50 p-3 text-sm text-feedback-error">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {loading ? (
          <p className="text-sm text-text-muted">Loading…</p>
        ) : rows.length === 0 ? (
          <div className="rounded-lg border border-olive-sage bg-cream-white p-8 text-center">
            <p className="text-text-primary">Nothing waiting for review.</p>
            <p className="mt-1 text-sm text-text-muted">
              Complaints arrive here when the models cannot decide, or when a
              customer asks for a person after a confident rejection.
            </p>
          </div>
        ) : (
          <div className="grid gap-3">
            {rows.map((row) => (
              <button
                key={row.id}
                onClick={() => void openReview(row.id)}
                className={`w-full rounded-lg border p-4 text-left transition hover:border-olive-light ${
                  row.age_hours >= STALE_AFTER_HOURS
                    ? "border-amber-300 bg-amber-50"
                    : "border-olive-sage bg-cream-white"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-text-primary">
                    {row.complaint_number}
                  </span>
                  <span className="inline-flex items-center gap-1 text-xs text-text-muted">
                    <Clock className="h-3 w-3" />
                    {row.age_hours < 24
                      ? `${row.age_hours}h old`
                      : `${Math.floor(row.age_hours / 24)}d old`}
                  </span>
                </div>
                <p className="mt-1 text-sm text-text-muted">
                  {row.category.replace(/_/g, " ").toLowerCase()} · order{" "}
                  {row.order_number} · {row.customer_name}
                  {row.claim_magnitude && <> · {row.claim_magnitude.toLowerCase()}</>}
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                  <span className="rounded bg-olive-sage px-2 py-0.5 text-text-primary">
                    {row.status.replace(/_/g, " ")}
                  </span>
                  {/* Which route brought it here is the first thing a reviewer
                      needs: a model that could not decide is our problem, a
                      customer who asked is a judgement call. */}
                  {row.customer_requested ? (
                    <span className="inline-flex items-center gap-1 rounded bg-cream-ivory px-2 py-0.5 text-text-muted">
                      <UserIcon className="h-3 w-3" /> customer asked · attempt{" "}
                      {row.attempt_count}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded bg-cream-ivory px-2 py-0.5 text-text-muted">
                      <ShieldAlert className="h-3 w-3" /> models could not decide
                    </span>
                  )}
                </div>
              </button>
            ))}
          </div>
        )}

        {selected && (
          <div className="fixed inset-0 z-50 overflow-y-auto bg-black/40 p-4">
            <div className="mx-auto max-w-4xl rounded-xl bg-cream-white p-5 shadow-xl">
              <div className="mb-4 flex items-start justify-between gap-3">
                <div>
                  <h2 className="text-xl font-semibold text-text-primary">
                    {selected.complaint_number}
                  </h2>
                  <p className="text-sm text-text-muted">
                    {selected.category.replace(/_/g, " ").toLowerCase()} ·{" "}
                    {selected.attempts} attempt{selected.attempts === 1 ? "" : "s"} ·{" "}
                    {selected.age_hours}h old
                  </p>
                </div>
                <button
                  onClick={() => setSelected(null)}
                  className="rounded-lg border border-olive-sage px-3 py-1.5 text-sm text-text-primary hover:bg-olive-sage"
                >
                  Close
                </button>
              </div>

              <section className="mb-4 grid gap-3 sm:grid-cols-3">
                <Party label="Customer" block={selected.parties.customer} />
                <Party label="Restaurant" block={selected.parties.restaurant} />
                <Party label="Delivery partner" block={selected.parties.delivery_partner} />
              </section>

              <section className="mb-4 rounded-lg border border-olive-sage p-3">
                <h3 className="mb-2 text-sm font-semibold text-text-primary">
                  What the customer was told
                </h3>
                <p className="text-sm text-text-primary">{selected.summary}</p>
                {selected.reasoning.length > 0 && (
                  <ul className="mt-2 list-inside list-disc text-sm text-text-muted">
                    {selected.reasoning.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="mb-4 rounded-lg border border-olive-sage p-3">
                <h3 className="mb-2 text-sm font-semibold text-text-primary">
                  Model output
                </h3>
                <div className="grid gap-2">
                  {selected.models.map((m, i) => (
                    <div key={i} className="flex flex-wrap justify-between gap-2 text-sm">
                      <span className="text-text-primary">{m.model_name}</span>
                      <span className="text-text-muted">
                        {m.summary_verdict} · {(m.confidence * 100).toFixed(0)}%
                        {m.status !== "SUCCESS" && ` · ${m.status}`}
                      </span>
                    </div>
                  ))}
                </div>
              </section>

              {selected.attempt_photos.length > 0 && (
                <section className="mb-4 rounded-lg border border-olive-sage p-3">
                  <h3 className="mb-2 text-sm font-semibold text-text-primary">
                    Every photo attempt
                  </h3>
                  <div className="flex flex-wrap gap-3">
                    {selected.attempt_photos.map((p) => (
                      <figure key={p.attempt_number} className="w-32">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={p.url}
                          alt={`Attempt ${p.attempt_number}`}
                          className="h-32 w-32 rounded object-cover"
                        />
                        <figcaption className="mt-1 text-xs text-text-muted">
                          Attempt {p.attempt_number} · {p.capture_source.toLowerCase()}
                        </figcaption>
                      </figure>
                    ))}
                  </div>
                </section>
              )}

              {selected.conversation && (
                <section className="rounded-lg border border-olive-sage p-3">
                  <h3 className="mb-2 text-sm font-semibold text-text-primary">
                    Transcript
                  </h3>
                  <div className="max-h-64 space-y-2 overflow-y-auto">
                    {selected.conversation.messages.map((m, i) => (
                      <div
                        key={i}
                        className={`rounded p-2 text-sm ${
                          m.role === "CUSTOMER"
                            ? "bg-olive-sage text-text-primary"
                            : "bg-cream-ivory text-text-muted"
                        }`}
                      >
                        <span className="mr-2 text-xs uppercase tracking-wide">
                          {m.role.toLowerCase()}
                        </span>
                        {m.content}
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
