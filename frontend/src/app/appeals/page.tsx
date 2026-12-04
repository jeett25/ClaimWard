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
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  FileText,
  Info,
  Loader2,
  XCircle,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { apiFetch } from "@/lib/api";
import Logo from "@/components/Logo";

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

const STATUS_STYLES: Record<
  MyAppeal["status"],
  { border: string; icon: LucideIcon; label: string }
> = {
  OPEN: { border: "border-outcome-warn", icon: Clock, label: "Being reviewed" },
  UPHELD: { border: "border-decision", icon: CheckCircle2, label: "Upheld" },
  REJECTED: { border: "border-outcome-danger", icon: XCircle, label: "Not upheld" },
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
    <div className="min-h-dvh bg-paper flex flex-col">
      <header className="bg-forest text-paper">
        <div className="mx-auto max-w-shell px-s sm:px-l py-s flex items-center justify-between gap-s">
          <span className="inline-flex items-center gap-2xs min-w-0">
            <Logo className="w-8 h-8 shrink-0" />
            <span className="min-w-0">
              <span className="block font-display text-xl truncate">Appeals</span>
              <span className="block text-sm text-paper/70 truncate">
                Contest a decision or a penalty
              </span>
            </span>
          </span>

          <button
            onClick={() =>
              router.push(eligible ? PORTAL_HOME[eligible.subject_type] : "/")
            }
            className="shrink-0 whitespace-nowrap px-s py-2xs rounded-m border border-paper/40
                       inline-flex items-center gap-2xs
                       transition-colors duration-150 ease-out
                       hover:border-paper active:bg-forest-deep"
          >
            <ArrowLeft aria-hidden={true} className="w-4 h-4" />
            Back
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-shell w-full px-s sm:px-l py-l flex-1 space-y-l">
        {loading && (
          <p className="flex items-center justify-center gap-2xs py-3xl text-ink-muted">
            <Loader2 aria-hidden={true} className="w-5 h-5 motion-safe:animate-spin" />
            Loading your appeals
          </p>
        )}

        {loadError && !loading && (
          <p
            role="alert"
            className="rounded-l border border-outcome-danger bg-paper-raised p-m
                       flex items-start gap-2xs text-outcome-danger"
          >
            <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
            <span className="break-words">{loadError}</span>
          </p>
        )}

        {!loading && !loadError && eligible && (
          <>
            {submitted && (
              <p className="rounded-l border-2 border-decision bg-decision-soft p-m
                            flex items-start gap-2xs text-ink">
                <CheckCircle2 aria-hidden={true} className="w-5 h-5 shrink-0" />
                <span>
                  Your appeal has been sent. Someone will look at the record you
                  named and reply on this page.
                </span>
              </p>
            )}

            {/* Section 2c: the fault figures, for a restaurant only. Never a
                score, and never a band. Section 8 rule 5. */}
            {isRestaurant && (
              <section className="rounded-l border border-rule bg-paper-raised p-m">
                <h2 className="font-display text-2xl text-ink">
                  Your confirmed faults
                </h2>
                <p className="mt-3xs text-ink-muted">
                  Faults confirmed against your kitchen, as a share of the
                  orders you have handled.
                </p>
                <dl className="mt-s grid gap-s sm:grid-cols-3">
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
                      className="rounded-m border border-rule bg-paper px-s py-2xs"
                    >
                      <dt className="text-ink-muted">{stat.label}</dt>
                      <dd className="figure-mono text-2xl text-ink">{stat.value}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            )}

            <section>
              <h2 className="font-display text-3xl text-ink">
                What you can contest
              </h2>
              <p className="mt-2xs text-ink-muted">
                Each entry is a decision or a penalty recorded against you. An
                appeal names one of them.
              </p>

              {hasOpen && (
                <p className="mt-s rounded-m border border-outcome-warn p-s
                              flex items-start gap-2xs text-ink">
                  <Info aria-hidden={true} className="w-5 h-5 shrink-0 text-outcome-warn" />
                  <span>
                    You have an appeal open. Someone will reply on that one
                    rather than on a second, so nothing further can be raised
                    until it is decided.
                  </span>
                </p>
              )}

              {eligible.events.length === 0 ? (
                <div className="mt-s rounded-l border border-rule bg-paper-raised p-xl text-center">
                  <FileText aria-hidden={true} className="w-8 h-8 mx-auto text-ink-faint" />
                  <p className="mt-s text-ink">There is nothing to contest.</p>
                  <p className="mt-2xs text-ink-muted max-w-prose mx-auto">
                    No decision has gone against you. If that changes, it will
                    appear here with a way to appeal it.
                  </p>
                </div>
              ) : (
                <ul className="mt-s space-y-s">
                  {eligible.events.map((event) => {
                    const isTarget =
                      target?.fraud_event_id === event.fraud_event_id;
                    return (
                      <li
                        key={event.fraud_event_id}
                        className={`rounded-l border bg-paper-raised p-m ${
                          isTarget ? "border-forest" : "border-rule"
                        }`}
                      >
                        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-s">
                          <div className="min-w-0">
                            <p className="text-ink">{eventLabel(event.event_type)}</p>
                            {event.reason && (
                              <p className="mt-3xs text-ink-muted break-words">
                                {event.reason}
                              </p>
                            )}
                            <p className="mt-3xs figure-mono text-sm text-ink-muted">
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
                              className="shrink-0 self-start h-11 px-m rounded-m border border-forest
                                         text-forest font-medium whitespace-nowrap
                                         transition-colors duration-150 ease-out
                                         hover:bg-paper-sunken active:bg-paper-sunken"
                            >
                              Appeal this
                            </button>
                          )}
                        </div>

                        {/* The form, opened from the row it contests. An appeal
                            against nothing in particular is an appeal against
                            the score, which the service refuses outright. */}
                        {isTarget && (
                          <form onSubmit={submit} className="mt-m pt-m border-t border-rule">
                            <label
                              htmlFor="appeal-reason"
                              className="block font-medium text-ink mb-2xs"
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
                              placeholder="In your own words. Anything that can be checked is worth including."
                              className="w-full p-s bg-paper border border-ink-faint rounded-m resize-y
                                         text-ink placeholder:text-ink-faint
                                         focus:outline-none focus-visible:outline-none
                                         disabled:opacity-50"
                            />
                            <div className="mt-2xs flex items-center justify-between gap-s text-ink-muted">
                              <span>A person reads this and replies with their reasoning.</span>
                              <span className="figure-mono text-sm shrink-0">
                                {reason.length}/2000
                              </span>
                            </div>

                            {formError && (
                              <p
                                role="alert"
                                className="mt-2xs rounded-m border border-outcome-danger p-s
                                           flex items-start gap-2xs text-outcome-danger"
                              >
                                <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                                <span className="break-words">{formError}</span>
                              </p>
                            )}

                            <div className="mt-s flex flex-col sm:flex-row gap-2xs">
                              <button
                                type="submit"
                                disabled={submitting || reason.trim().length < MIN_REASON}
                                className="flex-1 h-12 rounded-m bg-forest text-paper font-medium
                                           whitespace-nowrap inline-flex items-center justify-center gap-2xs
                                           transition-colors duration-150 ease-out
                                           hover:bg-forest-soft active:bg-forest-deep
                                           disabled:opacity-50 disabled:cursor-not-allowed"
                              >
                                {submitting && (
                                  <Loader2
                                    aria-hidden={true}
                                    className="w-4 h-4 motion-safe:animate-spin"
                                  />
                                )}
                                {submitting ? "Sending" : "Send appeal"}
                              </button>
                              <button
                                type="button"
                                onClick={closeForm}
                                disabled={submitting}
                                className="h-12 px-m rounded-m border border-rule text-ink-muted
                                           whitespace-nowrap transition-colors duration-150 ease-out
                                           hover:border-forest active:bg-paper-sunken
                                           disabled:opacity-50 disabled:cursor-not-allowed"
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

            <section>
              <h2 className="font-display text-3xl text-ink">Your appeals</h2>
              <p className="mt-2xs text-ink-muted">
                Every appeal you have raised, and what came of it.
              </p>

              {mine.length === 0 ? (
                <p className="mt-s rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                  You have not appealed anything yet.
                </p>
              ) : (
                <ul className="mt-s space-y-s">
                  {mine.map((appeal) => {
                    const style = STATUS_STYLES[appeal.status];
                    const Icon = style.icon;
                    return (
                      <li
                        key={appeal.id}
                        className={`rounded-l border-2 bg-paper-raised p-m ${style.border}`}
                      >
                        <div className="flex flex-wrap items-baseline justify-between gap-s">
                          <p className="font-display text-2xl text-ink inline-flex items-center gap-2xs">
                            <Icon aria-hidden={true} className="w-5 h-5" />
                            {style.label}
                          </p>
                          <p className="figure-mono text-sm text-ink-muted">
                            {appeal.complaint_number
                              ? `${appeal.complaint_number}, raised `
                              : "Raised "}
                            {new Date(appeal.created_at).toLocaleDateString()}
                          </p>
                        </div>

                        <p className="mt-s text-ink break-words">
                          <span className="text-ink-muted">You said: </span>
                          {appeal.reason}
                        </p>

                        {appeal.decision_note ? (
                          <div className="mt-s rounded-m border border-rule bg-paper p-s">
                            <h3 className="font-medium text-forest">
                              The reply
                              {appeal.decided_at &&
                                `, ${new Date(appeal.decided_at).toLocaleDateString()}`}
                            </h3>
                            <p className="mt-3xs text-ink-muted break-words">
                              {appeal.decision_note}
                            </p>
                          </div>
                        ) : (
                          <p className="mt-s text-ink-muted">
                            Waiting on a reviewer. Their reasoning appears here
                            once it is decided.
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
