"use client";

/**
 * Appeals — one page for all three parties.
 *
 * One route rather than a copy per portal, mirroring `backend/api/appeals.py`,
 * which is one router "because the rule is identical whoever is appealing and
 * duplicating it per role is how three copies drift apart". The caller's role
 * comes from the API's own `subject_type`, so nothing here trusts a value the
 * browser could set.
 *
 * **No score, band or score_before/after is rendered anywhere on this page.**
 * That is design doc §8 rule 5: a visible score is a gameable one, and an
 * appeal against a number you are not allowed to see would contradict it. The
 * API is built to the same rule and simply does not return one.
 *
 * The confirmed-fault figures are shown to a **restaurant only**, as §2c
 * specifies — factual, already computed, and the thing a kitchen would actually
 * dispute. The endpoint returns them for every subject type, so the narrowing
 * is deliberate and done here.
 *
 * An appeal is always raised **from a specific record**, never from a blank
 * form. `appeal_service.submit_appeal` refuses an appeal naming no target
 * because "an appeal against nothing in particular is an appeal against the
 * score"; opening the form from a row makes that structural instead of a rule
 * the UI has to remember.
 */

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Scale, ArrowLeft, Loader2, AlertTriangle, CheckCircle2, XCircle,
  Clock, FileText, Info,
} from "lucide-react";
import { apiFetch } from "@/lib/api";

interface AppealableEvent {
  fraud_event_id: string;
  event_type: string;
  // Null for events whose reason was written by an admin while reading the
  // score -- the API withholds that text so it cannot leak the number. The
  // event type still says what happened. See `_safe_reason` in api/appeals.py.
  reason: string | null;
  complaint_id: string | null;
  created_at: string;
}

interface Eligible {
  subject_type: "CUSTOMER" | "RESTAURANT" | "DELIVERY_PARTNER";
  confirmed_faults: number;
  orders?: number;
  fault_rate_per_100?: number;
  events: AppealableEvent[];
  has_open_appeal?: boolean;
}

interface MyAppeal {
  id: string;
  status: "OPEN" | "UPHELD" | "REJECTED";
  reason: string;
  complaint_number: string | null;
  decision_note: string | null;
  decided_at: string | null;
  created_at: string;
}

const PORTAL_HOME: Record<Eligible["subject_type"], string> = {
  CUSTOMER: "/customer",
  RESTAURANT: "/restaurant",
  DELIVERY_PARTNER: "/delivery",
};

/** The ledger's own event names, in words a non-engineer can act on. */
const EVENT_LABELS: Record<string, string> = {
  CLAIM_PROVEN_FALSE: "A claim was found to be unsupported",
  CHANGED_AFTER_HANDOVER: "The order was judged to have changed after delivery",
  RESTAURANT_FAULT_FOREIGN_OBJECT: "A foreign object was attributed to the kitchen",
  RESTAURANT_FAULT_MISSING_ITEM: "A missing item was attributed to the kitchen",
  RESTAURANT_FAULT_SPILLAGE: "A spill was attributed to the kitchen",
  TAMPER_IN_TRANSIT: "The package was judged to have been opened in transit",
  GOODWILL_FIRST: "A goodwill refund was paid without proof",
  GOODWILL_REPEAT: "A repeat goodwill refund was paid without proof",
  UNVERIFIABLE_MAJOR_PAID: "An unverifiable claim was paid in full",
  DUPLICATE_EVIDENCE_WARNING: "A reused photograph was detected",
  DUPLICATE_EVIDENCE_CLOSED: "A complaint was closed for reused evidence",
  SCENE_MISMATCH_WARNING: "The photograph did not match the order",
  SCENE_MISMATCH_CLOSED: "A complaint was closed for a mismatched photograph",
  COMPLAINT_ABANDONED: "A complaint was abandoned before it finished",
  INCONCLUSIVE: "The evidence was inconclusive",
  MANUAL_ADJUSTMENT: "A member of our team adjusted your record",
  ADMIN_OVERTURNED_APPROVAL: "A member of our team overturned an approval",
};

const eventLabel = (type: string) =>
  EVENT_LABELS[type] ?? type.replace(/_/g, " ").toLowerCase();

const STATUS_STYLES: Record<MyAppeal["status"], { cls: string; icon: React.ReactNode; label: string }> = {
  OPEN: {
    cls: "bg-amber-100 text-amber-800",
    icon: <Clock className="h-3.5 w-3.5" />,
    label: "Being reviewed",
  },
  UPHELD: {
    cls: "bg-feedback-success/15 text-feedback-success",
    icon: <CheckCircle2 className="h-3.5 w-3.5" />,
    label: "Upheld",
  },
  REJECTED: {
    cls: "bg-feedback-error/15 text-feedback-error",
    icon: <XCircle className="h-3.5 w-3.5" />,
    label: "Not upheld",
  },
};

const MIN_REASON = 10;

export default function AppealsPage() {
  const router = useRouter();

  const [eligible, setEligible] = useState<Eligible | null>(null);
  const [mine, setMine] = useState<MyAppeal[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // The record being appealed. Non-null means the form is open, which is what
  // keeps an appeal bound to a target.
  const [target, setTarget] = useState<AppealableEvent | null>(null);
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [elig, appeals] = await Promise.all([
        apiFetch<Eligible>("/appeals/eligible"),
        apiFetch<MyAppeal[]>("/appeals/mine"),
      ]);
      setEligible(elig);
      setMine(appeals);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Your appeals could not be loaded."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const closeForm = () => {
    setTarget(null);
    setReason("");
    setFormError(null);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target || submitting) return;

    const text = reason.trim();
    if (text.length < MIN_REASON) {
      setFormError(
        `Please say a little more about why you think this was wrong — at least ${MIN_REASON} characters.`
      );
      return;
    }

    setSubmitting(true);
    setFormError(null);
    try {
      await apiFetch("/appeals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reason: text,
          fraud_event_id: target.fraud_event_id,
          // Sent when the event came from a complaint, so the reviewer opens
          // the appeal with that complaint already attached.
          complaint_id: target.complaint_id ?? undefined,
        }),
      });
      closeForm();
      setSubmitted(true);
      await load();
    } catch (err) {
      // The service returns refusals as sentences meant for the appellant
      // ("You already have an appeal open…", "You can raise another in 5
      // days"), so they are shown as they arrive.
      setFormError(
        err instanceof Error ? err.message : "Your appeal could not be sent."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const openAppeals = mine.filter((a) => a.status === "OPEN");
  // Trust the server's own flag, falling back to what /mine shows.
  const hasOpen = eligible?.has_open_appeal ?? openAppeals.length > 0;
  const isRestaurant = eligible?.subject_type === "RESTAURANT";

  return (
    <div className="min-h-screen bg-cream-white flex flex-col">
      <header className="bg-olive-dark text-cream-white sticky top-0 z-40 shadow-sm">
        <div className="max-w-4xl mx-auto w-full px-3 sm:px-4 py-2.5 sm:py-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-olive-light flex items-center justify-center text-olive-dark shrink-0">
              <Scale className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <span className="font-extrabold text-sm sm:text-base tracking-tight block truncate">
                Appeals
              </span>
              <span className="text-[10px] block opacity-75 truncate">
                Contest a decision or a penalty
              </span>
            </div>
          </div>

          <button
            onClick={() =>
              router.push(eligible ? PORTAL_HOME[eligible.subject_type] : "/")
            }
            className="inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 text-[11px] sm:text-xs font-semibold rounded-lg hover:bg-olive-dark/70 transition shrink-0"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Back to my portal</span>
            <span className="sm:hidden">Back</span>
          </button>
        </div>
      </header>

      <main className="max-w-4xl mx-auto w-full px-3 sm:px-4 py-4 sm:py-6 flex-1 space-y-4 sm:space-y-6">
        {loading && (
          <div className="flex items-center justify-center gap-2 py-16 text-sm text-text-muted">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading your appeals…
          </div>
        )}

        {loadError && !loading && (
          <div className="rounded-2xl border border-feedback-error/30 bg-red-50 p-4 flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 text-feedback-error shrink-0 mt-0.5" />
            <div className="min-w-0">
              <p className="text-sm font-semibold text-feedback-error">
                {loadError}
              </p>
              <button
                onClick={load}
                className="mt-2 text-xs font-bold text-olive-dark underline underline-offset-2"
              >
                Try again
              </button>
            </div>
          </div>
        )}

        {!loading && !loadError && eligible && (
          <>
            {submitted && (
              <div className="rounded-2xl border border-feedback-success/40 bg-green-50 p-4 flex items-start gap-2.5">
                <CheckCircle2 className="w-4 h-4 text-feedback-success shrink-0 mt-0.5" />
                <p className="text-sm text-feedback-success">
                  Your appeal has been sent. Our team will look at the record
                  you named and reply on this page.
                </p>
              </div>
            )}

            {/* §2c: the fault figures, for a restaurant only. Never a score. */}
            {isRestaurant && (
              <section className="rounded-2xl border border-olive-sage/70 bg-cream-ivory p-4 sm:p-5">
                <h2 className="text-sm font-bold text-text-primary">
                  Your confirmed faults
                </h2>
                <p className="text-[11px] text-text-muted mt-0.5">
                  Faults confirmed against your kitchen, as a share of the
                  orders you have handled.
                </p>
                <dl className="mt-3 grid grid-cols-1 sm:grid-cols-3 gap-2 sm:gap-3">
                  {[
                    { label: "Confirmed faults", value: eligible.confirmed_faults ?? 0 },
                    { label: "Orders handled", value: eligible.orders ?? 0 },
                    {
                      label: "Per 100 orders",
                      value: (eligible.fault_rate_per_100 ?? 0).toFixed(1),
                    },
                  ].map((stat) => (
                    <div
                      key={stat.label}
                      className="rounded-xl bg-cream-white border border-olive-sage/50 px-3 py-2.5"
                    >
                      <dt className="text-[10px] uppercase tracking-wide text-text-muted">
                        {stat.label}
                      </dt>
                      <dd className="text-lg font-extrabold text-olive-dark tabular-nums">
                        {stat.value}
                      </dd>
                    </div>
                  ))}
                </dl>
              </section>
            )}

            {/* What may be contested */}
            <section className="space-y-3">
              <div>
                <h2 className="text-base sm:text-lg font-bold text-text-primary">
                  What you can contest
                </h2>
                <p className="text-[11px] sm:text-xs text-text-muted">
                  Each entry is a decision or penalty recorded against you. An
                  appeal names one of them.
                </p>
              </div>

              {hasOpen && (
                <div className="rounded-2xl border border-amber-300/60 bg-amber-50 p-3.5 flex items-start gap-2.5">
                  <Info className="w-4 h-4 text-amber-800 shrink-0 mt-0.5" />
                  <p className="text-xs text-amber-900">
                    You have an appeal open. Our team will reply on that one
                    rather than on a second, so nothing further can be raised
                    until it is decided.
                  </p>
                </div>
              )}

              {eligible.events.length === 0 ? (
                <div className="rounded-2xl border border-olive-sage/60 bg-cream-ivory p-8 sm:p-10 text-center">
                  <FileText className="w-7 h-7 mx-auto text-olive-light" />
                  <p className="mt-2 text-sm font-semibold text-text-primary">
                    There is nothing to contest.
                  </p>
                  <p className="mt-1 text-xs text-text-muted max-w-sm mx-auto">
                    No decision has gone against you. If that changes, it will
                    appear here with a way to appeal it.
                  </p>
                </div>
              ) : (
                <ul className="space-y-2.5">
                  {eligible.events.map((event) => {
                    const isTarget =
                      target?.fraud_event_id === event.fraud_event_id;
                    return (
                      <li
                        key={event.fraud_event_id}
                        className={`rounded-2xl border bg-cream-ivory p-3.5 sm:p-4 ${
                          isTarget
                            ? "border-olive-dark ring-1 ring-olive-dark/20"
                            : "border-olive-sage/70"
                        }`}
                      >
                        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2.5">
                          <div className="min-w-0 space-y-1">
                            <p className="text-[13px] font-bold text-text-primary">
                              {eventLabel(event.event_type)}
                            </p>
                            {event.reason && (
                              <p className="text-[11px] text-text-muted break-words">
                                {event.reason}
                              </p>
                            )}
                            <p className="text-[11px] text-text-muted">
                              {new Date(event.created_at).toLocaleString()}
                            </p>
                          </div>

                          {!hasOpen && !isTarget && (
                            <button
                              onClick={() => {
                                setTarget(event);
                                setReason("");
                                setFormError(null);
                                setSubmitted(false);
                              }}
                              className="shrink-0 px-3.5 py-2 text-[11px] font-bold rounded-xl border border-olive-sage bg-cream-white hover:border-olive-dark hover:bg-olive-sage/20 transition self-start"
                            >
                              Appeal this
                            </button>
                          )}
                        </div>

                        {/* The form, opened from the row it contests. */}
                        {isTarget && (
                          <form
                            onSubmit={submit}
                            className="mt-3.5 pt-3.5 border-t border-olive-sage/60 space-y-2.5"
                          >
                            <label
                              htmlFor="appeal-reason"
                              className="block text-xs font-bold text-text-primary"
                            >
                              Why do you believe this was wrong?
                            </label>
                            <textarea
                              id="appeal-reason"
                              rows={4}
                              value={reason}
                              onChange={(e) => setReason(e.target.value)}
                              maxLength={2000}
                              disabled={submitting}
                              autoFocus
                              placeholder="Explain what happened in your own words. Anything our team can check is worth including."
                              className="w-full p-3 text-[13px] bg-cream-white border border-olive-sage rounded-xl resize-y focus:outline-none focus:ring-2 focus:ring-olive-light disabled:opacity-50"
                            />
                            <div className="flex items-center justify-between gap-2 text-[11px] text-text-muted">
                              <span>
                                A person reads this and replies with their
                                reasoning.
                              </span>
                              <span className="tabular-nums shrink-0">
                                {reason.length}/2000
                              </span>
                            </div>

                            {formError && (
                              <div className="rounded-xl bg-red-50 border border-feedback-error/30 p-2.5 flex items-start gap-2 text-[12px] text-feedback-error">
                                <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                                <span className="break-words">{formError}</span>
                              </div>
                            )}

                            <div className="flex flex-col sm:flex-row gap-2 pt-0.5">
                              <button
                                type="submit"
                                disabled={submitting || reason.trim().length < MIN_REASON}
                                className="flex-1 py-2.5 bg-olive-dark text-white text-xs font-bold rounded-xl shadow hover:bg-olive-dark/90 transition disabled:opacity-40 inline-flex items-center justify-center gap-2"
                              >
                                {submitting && (
                                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                )}
                                {submitting ? "Sending…" : "Send appeal"}
                              </button>
                              <button
                                type="button"
                                onClick={closeForm}
                                disabled={submitting}
                                className="px-4 py-2.5 text-xs font-semibold text-text-muted rounded-xl border border-olive-sage hover:border-olive-dark transition disabled:opacity-40"
                              >
                                Cancel
                              </button>
                            </div>
                          </form>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {/* History */}
            <section className="space-y-3">
              <div>
                <h2 className="text-base sm:text-lg font-bold text-text-primary">
                  Your appeals
                </h2>
                <p className="text-[11px] sm:text-xs text-text-muted">
                  Every appeal you have raised, and what came of it.
                </p>
              </div>

              {mine.length === 0 ? (
                <div className="rounded-2xl border border-olive-sage/60 bg-cream-ivory p-8 text-center text-xs text-text-muted">
                  You have not appealed anything yet.
                </div>
              ) : (
                <ul className="space-y-2.5">
                  {mine.map((appeal) => {
                    const style = STATUS_STYLES[appeal.status];
                    return (
                      <li
                        key={appeal.id}
                        className="rounded-2xl border border-olive-sage/70 bg-cream-ivory p-3.5 sm:p-4 space-y-2.5"
                      >
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2 min-w-0">
                            <span
                              className={`inline-flex items-center gap-1.5 text-[11px] font-bold px-2.5 py-1 rounded-full ${style.cls}`}
                            >
                              {style.icon}
                              {style.label}
                            </span>
                            {appeal.complaint_number && (
                              <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-olive-sage/40 text-olive-dark">
                                {appeal.complaint_number}
                              </span>
                            )}
                          </div>
                          <span className="text-[11px] text-text-muted shrink-0">
                            Raised {new Date(appeal.created_at).toLocaleDateString()}
                          </span>
                        </div>

                        <p className="text-[12px] text-text-primary break-words">
                          <span className="font-semibold">You said:</span>{" "}
                          {appeal.reason}
                        </p>

                        {appeal.decision_note ? (
                          <div className="rounded-xl bg-cream-white border border-olive-sage/50 p-3">
                            <div className="text-[11px] font-bold text-olive-dark">
                              Our reply
                              {appeal.decided_at &&
                                ` · ${new Date(appeal.decided_at).toLocaleDateString()}`}
                            </div>
                            <p className="mt-1 text-[12px] text-text-muted leading-relaxed break-words">
                              {appeal.decision_note}
                            </p>
                          </div>
                        ) : (
                          <p className="text-[11px] text-text-muted italic">
                            Waiting on our team. You will see their reasoning
                            here once it is decided.
                          </p>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}
