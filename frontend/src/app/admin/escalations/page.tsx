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
      <div className="rounded-m border border-rule bg-paper p-s">
        <p className="text-ink-muted">{label}</p>
        <p className="mt-3xs text-ink-muted">Not assigned</p>
      </div>
    );
  }
  // The band is drawn as an edge rather than coloured text: three of these sit
  // side by side, and three differently coloured words read as noise.
  const bandEdge =
    block.band === "HIGH_RISK"
      ? "border-l-outcome-danger"
      : block.band === "WATCH"
      ? "border-l-outcome-warn"
      : "border-l-outcome-ok";

  return (
    <div className={`rounded-m border border-rule border-l-4 bg-paper-raised p-s ${bandEdge}`}>
      <p className="text-ink-muted">{label}</p>
      <p className="mt-3xs truncate text-ink">{block.name}</p>
      <div className="mt-2xs flex items-baseline gap-2xs">
        <span className="figure-mono text-2xl text-ink">{block.score}</span>
        <span className="text-sm text-ink-muted">
          {block.band.replace("_", " ").toLowerCase()}
        </span>
      </div>
      {/* The honest number to read beside a score: penalties alone cannot
          compare a 500-order kitchen with a 50-order one. */}

      <p className="mt-1 text-sm text-ink-muted">
        {block.confirmed_faults} confirmed fault
        {block.confirmed_faults === 1 ? "" : "s"} in {block.orders} order
        {block.orders === 1 ? "" : "s"}
        {block.orders > 0 && <>, {block.fault_rate_per_100} per 100</>}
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
    <main className="min-h-dvh bg-paper px-s py-l sm:px-l">
      <div className="mx-auto max-w-shell">
        <div className="flex flex-wrap items-start justify-between gap-s">
          <div>
            <button
              onClick={() => router.push("/admin")}
              className="inline-flex items-center gap-2xs text-forest font-medium
                         whitespace-nowrap transition-opacity duration-150 ease-out hover:opacity-80"
            >
              <ArrowLeft aria-hidden={true} className="h-4 w-4" />
              Console
            </button>
            <h1 className="mt-2xs font-display text-3xl text-ink">Review queue</h1>
            <p className="mt-2xs text-ink-muted max-w-prose">
              Complaints the automation did not settle, oldest first. No
              response time is promised anywhere, in the code or here.
            </p>
          </div>
          <button
            onClick={() => void load()}
            className="h-11 px-s rounded-m border border-forest text-forest font-medium
                       whitespace-nowrap inline-flex items-center gap-2xs
                       transition-colors duration-150 ease-out
                       hover:bg-paper-sunken active:bg-paper-sunken"
          >
            <RefreshCw aria-hidden={true} className="h-4 w-4" />
            Refresh
          </button>
        </div>

        {error && (
          <p
            role="alert"
            className="mt-m flex items-start gap-2xs rounded-m border border-outcome-danger p-s text-outcome-danger"
          >
            <AlertTriangle aria-hidden={true} className="h-5 w-5 shrink-0" />
            <span className="break-words">{error}</span>
          </p>
        )}

        {loading ? (
          <p className="mt-m text-ink-muted">Loading</p>
        ) : rows.length === 0 ? (
          <div className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center">
            <p className="text-ink">Nothing waiting for review.</p>
            <p className="mt-2xs text-ink-muted max-w-prose mx-auto">
              Complaints arrive here when the models cannot decide, or when a
              customer asks for a person after a confident rejection.
            </p>
          </div>
        ) : (
          <ul className="mt-m grid gap-s">
            {rows.map((row) => {
              const stale = row.age_hours >= STALE_AFTER_HOURS;
              return (
                <li key={row.id}>
                  <button
                    onClick={() => void openReview(row.id)}
                    className={`w-full rounded-l border bg-paper-raised p-m text-left
                                transition-colors duration-150 ease-out
                                hover:border-forest active:bg-paper-sunken ${
                                  stale ? "border-outcome-warn" : "border-rule"
                                }`}
                  >
                    <span className="flex flex-wrap items-baseline justify-between gap-s">
                      <span className="figure-mono text-ink">
                        {row.complaint_number}
                      </span>
                      <span className="inline-flex items-center gap-2xs text-sm text-ink-muted">
                        <Clock aria-hidden={true} className="h-4 w-4" />
                        {row.age_hours < 24
                          ? `${row.age_hours} hours old`
                          : `${Math.floor(row.age_hours / 24)} days old`}
                      </span>
                    </span>

                    <span className="mt-2xs block text-ink">
                      {row.category.replace(/_/g, " ").toLowerCase()}
                    </span>
                    <span className="block text-sm text-ink-muted">
                      Order {row.order_number}, {row.customer_name}
                      {row.claim_magnitude && `, ${row.claim_magnitude.toLowerCase()}`}
                    </span>

                    {/* Which route brought it here is the first thing a
                        reviewer needs: a model that could not decide is our
                        problem, a customer who asked is a judgement call. */}
                    <span className="mt-s flex flex-wrap items-center gap-2xs">
                      <span className="rounded-s border border-rule px-2xs py-3xs text-sm text-ink-muted">
                        {row.status.replace(/_/g, " ").toLowerCase()}
                      </span>
                      {row.customer_requested ? (
                        <span className="inline-flex items-center gap-2xs rounded-s border border-decision px-2xs py-3xs text-sm text-ink">
                          <UserIcon aria-hidden={true} className="h-4 w-4" />
                          The customer asked, attempt{" "}
                          <span className="figure-mono">{row.attempt_count}</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-2xs rounded-s border border-rule px-2xs py-3xs text-sm text-ink-muted">
                          <ShieldAlert aria-hidden={true} className="h-4 w-4" />
                          The models could not decide
                        </span>
                      )}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        {selected && (
          <div
            className="fixed inset-0 z-50 overflow-y-auto bg-forest-deep/70 p-s"
            role="dialog"
            aria-modal="true"
            aria-labelledby="review-title"
          >
            <div className="mx-auto max-w-4xl rounded-l border border-rule bg-paper p-m">
              <div className="flex items-start justify-between gap-s">
                <div className="min-w-0">
                  <h2 id="review-title" className="figure-mono text-ink">
                    {selected.complaint_number}
                  </h2>
                  <p className="font-display text-2xl text-ink">
                    {selected.category.replace(/_/g, " ").toLowerCase()}
                  </p>
                  <p className="text-sm text-ink-muted">
                    {selected.attempts} attempt
                    {selected.attempts === 1 ? "" : "s"}, {selected.age_hours} hours
                    old
                  </p>
                </div>
                <button
                  onClick={() => setSelected(null)}
                  className="shrink-0 h-11 px-s rounded-m border border-rule text-ink-muted
                             whitespace-nowrap transition-colors duration-150 ease-out
                             hover:border-forest active:bg-paper-sunken"
                >
                  Close
                </button>
              </div>

              <section className="mt-m grid gap-s sm:grid-cols-3">
                <Party label="Customer" block={selected.parties.customer} />
                <Party label="Restaurant" block={selected.parties.restaurant} />
                <Party label="Courier" block={selected.parties.delivery_partner} />
              </section>

              <section className="mt-m rounded-m border border-rule p-s">
                <h3 className="font-medium text-forest">
                  What the customer was told
                </h3>
                <p className="mt-2xs text-ink">{selected.summary}</p>
                {selected.reasoning.length > 0 && (
                  <ul className="mt-2xs list-disc pl-m marker:text-ink-faint text-ink-muted">
                    {selected.reasoning.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="mt-m rounded-m border border-rule p-s">
                <h3 className="font-medium text-forest">What each model returned</h3>
                <ul className="mt-2xs grid gap-2xs">
                  {selected.models.map((m, i) => (
                    <li key={i} className="flex flex-wrap justify-between gap-s">
                      <span className="figure-mono text-sm text-ink">
                        {m.model_name}
                      </span>
                      <span className="text-ink-muted">
                        {m.summary_verdict}
                        <span className="figure-mono">
                          {" "}
                          {(m.confidence * 100).toFixed(0)}%
                        </span>
                        {m.status !== "SUCCESS" && `, ${m.status.toLowerCase()}`}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>

              {selected.attempt_photos.length > 0 && (
                <section className="mt-m rounded-m border border-rule p-s">
                  <h3 className="font-medium text-forest">Every photograph attempt</h3>
                  <ul className="mt-2xs flex flex-wrap gap-s">
                    {selected.attempt_photos.map((p) => (
                      <li key={p.attempt_number}>
                        <figure className="w-32">
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={p.url}
                            alt={`Attempt ${p.attempt_number}`}
                            className="h-32 w-32 rounded-m border border-rule object-cover"
                          />
                          <figcaption className="mt-3xs text-sm text-ink-muted">
                            Attempt{" "}
                            <span className="figure-mono">{p.attempt_number}</span>,{" "}
                            {p.capture_source.toLowerCase()}
                          </figcaption>
                        </figure>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {selected.conversation && (
                <section className="mt-m rounded-m border border-rule p-s">
                  <h3 className="font-medium text-forest">Transcript</h3>
                  <ul className="mt-2xs max-h-64 space-y-2xs overflow-y-auto">
                    {selected.conversation.messages.map((m, i) => (
                      <li
                        key={i}
                        className={`rounded-m p-2xs ${
                          m.role === "CUSTOMER"
                            ? "bg-forest text-paper"
                            : "bg-paper-raised text-ink"
                        }`}
                      >
                        <span className="block text-sm opacity-70">
                          {m.role.toLowerCase()}
                        </span>
                        {m.content}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
