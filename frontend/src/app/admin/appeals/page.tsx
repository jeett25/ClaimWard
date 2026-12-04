"use client";

/**
 * The appeals queue.
 *
 * An appeal is a claim about *history*, so the history is shown beside it:
 * score, band, confirmed-fault rate and recent ledger rows. Deciding one from
 * the reason text alone would be deciding it blind.
 *
 * This is the admin console, which is the one place §8 rule 5 permits a score
 * to appear. The appellant's own view (`/api/appeals/eligible`) deliberately
 * omits it and shows the confirmed-fault count instead.
 *
 * Oldest first, same as the escalation queue: newest-first starves the items
 * someone has actually been waiting on.
 */

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, ArrowLeft, Clock, RefreshCw, Scale } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface LedgerRow {
  event_type: string;
  delta: number;
  reason: string;
  created_at: string;
}

interface Appeal {
  id: string;
  subject_type: string;
  subject_name: string;
  reason: string;
  complaint_number: string | null;
  fraud_event_id: string | null;
  raised_by: string;
  created_at: string;
  age_hours: number;
  score: number | null;
  band: string | null;
  confirmed_faults: number;
  orders: number;
  fault_rate_per_100: number;
  recent_events: LedgerRow[];
}

export default function AppealsPage() {
  const router = useRouter();
  const [appeals, setAppeals] = useState<Appeal[]>([]);
  const [open, setOpen] = useState<Appeal | null>(null);
  const [note, setNote] = useState("");
  const [newScore, setNewScore] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setAppeals(await apiFetch<Appeal[]>("/admin/appeals"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load appeals.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function decide(uphold: boolean) {
    if (!open) return;
    if (note.trim().length < 5) {
      setError("A decision note is required.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/admin/appeals/${open.id}/decide`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          uphold,
          note: note.trim(),
          // Only sent when upholding AND a number was entered: an admin may
          // agree a complaint was mishandled without concluding the score is
          // wrong.
          new_score:
            uphold && newScore.trim() !== "" ? Number(newScore) : null,
        }),
      });
      setOpen(null);
      setNote("");
      setNewScore("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not record the decision.");
    } finally {
      setBusy(false);
    }
  }

  const bandTone = (band: string | null) =>
    band === "HIGH_RISK"
      ? "text-feedback-error"
      : band === "WATCH"
      ? "text-amber-700"
      : "text-feedback-success";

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
            <h1 className="mt-2xs font-display text-3xl text-ink inline-flex items-center gap-2xs">
              <Scale aria-hidden={true} className="h-6 w-6 text-forest" />
              Appeals
            </h1>
            <p className="mt-2xs text-ink-muted max-w-prose">
              Customers, restaurants and couriers contesting a decision or a
              penalty. Each one names a specific event, never a figure. Oldest
              first.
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
        ) : appeals.length === 0 ? (
          <div className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center">
            <p className="text-ink">No open appeals.</p>
            <p className="mt-2xs text-ink-muted max-w-prose mx-auto">
              Any party may contest a specific decision or penalty. One at a
              time, with a cooldown after a decision.
            </p>
          </div>
        ) : (
          <ul className="mt-m grid gap-s">
            {appeals.map((a) => (
              <li
                key={a.id}
                className="rounded-l border border-rule bg-paper-raised p-m"
              >
                <div className="flex flex-wrap items-start justify-between gap-s">
                  <div className="min-w-0">
                    <p className="font-display text-2xl text-ink">
                      {a.subject_name}
                    </p>
                    <p className="text-sm text-ink-muted">
                      {a.subject_type.replace(/_/g, " ").toLowerCase()}, raised
                      by {a.raised_by}
                    </p>
                    {a.complaint_number && (
                      <p className="figure-mono text-sm text-ink-muted">
                        {a.complaint_number}
                      </p>
                    )}
                  </div>
                  <span className="inline-flex items-center gap-2xs text-sm text-ink-muted">
                    <Clock aria-hidden={true} className="h-4 w-4" />
                    {a.age_hours < 24
                      ? `${a.age_hours} hours`
                      : `${Math.floor(a.age_hours / 24)} days`}
                  </span>
                </div>

                <p className="mt-s rounded-m border border-rule bg-paper p-s text-ink">
                  {a.reason}
                </p>

                {/* An appeal is a claim about history, so the history sits
                    beside it. Deciding from the reason text alone is deciding
                    blind. */}
                <dl className="mt-s flex flex-wrap items-baseline gap-x-l gap-y-2xs">
                  <div className="flex items-baseline gap-2xs">
                    <dt className="text-ink-muted">Standing</dt>
                    <dd className="figure-mono text-xl text-ink">
                      {a.score ?? "not recorded"}
                    </dd>
                    {a.band && (
                      <dd className="text-sm text-ink-muted">
                        {a.band.replace("_", " ").toLowerCase()}
                      </dd>
                    )}
                  </div>
                  <div className="flex items-baseline gap-2xs">
                    <dt className="text-ink-muted">Confirmed faults</dt>
                    <dd className="figure-mono text-ink">
                      {a.confirmed_faults} of {a.orders}
                      {a.orders > 0 && ` (${a.fault_rate_per_100}/100)`}
                    </dd>
                  </div>
                </dl>

                {a.recent_events.length > 0 && (
                  <details className="mt-s">
                    <summary className="cursor-pointer text-forest">
                      Ledger history{" "}
                      <span className="figure-mono">{a.recent_events.length}</span>
                    </summary>
                    <ul className="mt-2xs space-y-3xs">
                      {a.recent_events.map((e, i) => (
                        <li key={i} className="flex justify-between gap-s">
                          <span className="text-ink">
                            {e.event_type.replace(/_/g, " ").toLowerCase()}
                          </span>
                          <span
                            className={`figure-mono ${
                              e.delta < 0
                                ? "text-outcome-danger"
                                : e.delta > 0
                                ? "text-outcome-ok"
                                : "text-ink-muted"
                            }`}
                          >
                            {e.delta > 0 ? "+" : ""}
                            {e.delta}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}

                <button
                  onClick={() => {
                    setOpen(a);
                    setNote("");
                    setNewScore(a.score !== null ? String(a.score) : "");
                    setError(null);
                  }}
                  className="mt-s h-11 px-m rounded-m bg-forest text-paper font-medium
                             whitespace-nowrap transition-colors duration-150 ease-out
                             hover:bg-forest-soft active:bg-forest-deep"
                >
                  Decide this
                </button>
              </li>
            ))}
          </ul>
        )}

        {open && (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-forest-deep/70 p-s"
            role="dialog"
            aria-modal="true"
            aria-labelledby="decide-title"
          >
            <div className="w-full max-w-lg rounded-l border border-rule bg-paper p-m max-h-[88dvh] overflow-y-auto">
              <h2 id="decide-title" className="font-display text-2xl text-ink">
                Decide the appeal from {open.subject_name}
              </h2>
              <p className="mt-2xs text-ink-muted">{open.reason}</p>

              <div className="mt-m">
                <label htmlFor="decision-note" className="block font-medium text-ink mb-2xs">
                  Your reply
                </label>
                <textarea
                  id="decision-note"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  rows={3}
                  required
                  className="w-full p-s bg-paper-raised border border-ink-faint rounded-m resize-y
                             text-ink placeholder:text-ink-faint
                             focus:outline-none focus-visible:outline-none"
                  placeholder="What you reviewed, and why you reached this decision."
                />
                {/* This note is the appellant's reply: it is shown to them
                    verbatim on /appeals. The score is on this screen and they
                    are never allowed to see it (section 8 rule 5), so the one
                    way it can escape is somebody typing it in here. */}
                <p className="mt-2xs text-sm text-ink-muted">
                  Shown to them word for word. Explain the decision, but do not
                  quote their standing or their band. They are not permitted to
                  see either, and this field is the one way those could escape.
                </p>
              </div>

              <div className="mt-m">
                <label htmlFor="new-score" className="block font-medium text-ink mb-2xs">
                  New standing, if it should change
                </label>
                <input
                  id="new-score"
                  type="number"
                  min={0}
                  max={100}
                  value={newScore}
                  onChange={(e) => setNewScore(e.target.value)}
                  className="w-full h-12 px-s bg-paper-raised border border-ink-faint rounded-m
                             figure-mono text-ink
                             focus:outline-none focus-visible:outline-none"
                />
                <p className="mt-2xs text-sm text-ink-muted">
                  Leave it blank to uphold the appeal without moving anything. A
                  complaint can be mishandled without the figure being wrong.
                </p>
              </div>

              <div className="mt-l flex flex-wrap justify-end gap-2xs">
                <button
                  onClick={() => setOpen(null)}
                  disabled={busy}
                  className="h-12 px-m rounded-m border border-rule text-ink-muted whitespace-nowrap
                             transition-colors duration-150 ease-out
                             hover:border-forest active:bg-paper-sunken
                             disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  Cancel
                </button>
                <button
                  onClick={() => void decide(false)}
                  disabled={busy}
                  className="h-12 px-m rounded-m border border-outcome-danger text-outcome-danger
                             whitespace-nowrap transition-colors duration-150 ease-out
                             hover:bg-paper-sunken active:bg-paper-sunken
                             disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  Not upheld
                </button>
                <button
                  onClick={() => void decide(true)}
                  disabled={busy}
                  className="h-12 px-m rounded-m bg-decision text-decision-ink font-medium
                             whitespace-nowrap transition-opacity duration-150 ease-out
                             hover:opacity-90 active:opacity-80
                             disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  Uphold it
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
