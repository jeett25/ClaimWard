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
    <main className="min-h-screen bg-cream-ivory px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-5xl">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <button
              onClick={() => router.push("/admin")}
              className="mb-2 inline-flex items-center gap-1 text-sm text-text-muted hover:text-olive-dark"
            >
              <ArrowLeft className="h-4 w-4" /> Admin
            </button>
            <h1 className="flex items-center gap-2 text-2xl font-semibold text-text-primary">
              <Scale className="h-6 w-6" /> Score appeals
            </h1>
            <p className="mt-1 text-sm text-text-muted">
              Customers, restaurants and delivery partners contesting a decision
              or a penalty. Oldest first.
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
        ) : appeals.length === 0 ? (
          <div className="rounded-lg border border-olive-sage bg-cream-white p-8 text-center">
            <p className="text-text-primary">No open appeals.</p>
            <p className="mt-1 text-sm text-text-muted">
              Any party may contest a specific decision or penalty. One at a
              time, with a cooldown after a decision.
            </p>
          </div>
        ) : (
          <div className="grid gap-3">
            {appeals.map((a) => (
              <div
                key={a.id}
                className="rounded-lg border border-olive-sage bg-cream-white p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <p className="font-medium text-text-primary">
                      {a.subject_name}{" "}
                      <span className="text-xs font-normal text-text-muted">
                        · {a.subject_type.replace(/_/g, " ").toLowerCase()}
                      </span>
                    </p>
                    <p className="text-xs text-text-muted">
                      raised by {a.raised_by}
                      {a.complaint_number && <> · {a.complaint_number}</>}
                    </p>
                  </div>
                  <span className="inline-flex items-center gap-1 text-xs text-text-muted">
                    <Clock className="h-3 w-3" />
                    {a.age_hours < 24
                      ? `${a.age_hours}h`
                      : `${Math.floor(a.age_hours / 24)}d`}
                  </span>
                </div>

                <p className="mt-3 rounded bg-cream-ivory p-3 text-sm text-text-primary">
                  {a.reason}
                </p>

                {/* An appeal is a claim about history, so the history sits
                    beside it. Deciding from the reason text alone is deciding
                    blind. */}
                <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
                  <span className="text-text-muted">
                    Score{" "}
                    <strong className={`${bandTone(a.band)} font-semibold`}>
                      {a.score ?? "—"}
                    </strong>
                    {a.band && (
                      <span className="ml-1 text-xs">
                        ({a.band.replace("_", " ").toLowerCase()})
                      </span>
                    )}
                  </span>
                  <span className="text-text-muted">
                    {a.confirmed_faults} confirmed fault
                    {a.confirmed_faults === 1 ? "" : "s"} in {a.orders} order
                    {a.orders === 1 ? "" : "s"}
                  </span>
                  {a.orders > 0 && (
                    <span className="text-text-muted">
                      {a.fault_rate_per_100} per 100
                    </span>
                  )}
                </div>

                {a.recent_events.length > 0 && (
                  <details className="mt-3">
                    <summary className="cursor-pointer text-xs text-text-muted hover:text-olive-dark">
                      Ledger history ({a.recent_events.length})
                    </summary>
                    <ul className="mt-2 space-y-1">
                      {a.recent_events.map((e, i) => (
                        <li key={i} className="flex justify-between gap-3 text-xs">
                          <span className="text-text-primary">
                            {e.event_type.replace(/_/g, " ").toLowerCase()}
                          </span>
                          <span
                            className={
                              e.delta < 0
                                ? "text-feedback-error"
                                : e.delta > 0
                                ? "text-feedback-success"
                                : "text-text-muted"
                            }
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
                  className="mt-3 rounded-lg bg-olive-dark px-3 py-1.5 text-sm font-medium text-cream-white hover:bg-olive-dark/90"
                >
                  Decide
                </button>
              </div>
            ))}
          </div>
        )}

        {open && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
            <div className="w-full max-w-lg rounded-xl bg-cream-white p-5 shadow-xl">
              <h2 className="text-lg font-semibold text-text-primary">
                Decide appeal — {open.subject_name}
              </h2>
              <p className="mt-1 text-sm text-text-muted">{open.reason}</p>

              <label className="mt-4 block text-sm font-medium text-text-primary">
                Decision note <span className="text-feedback-error">*</span>
                <textarea
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  rows={3}
                  className="mt-1 w-full rounded-lg border border-olive-sage bg-cream-white p-2 text-sm"
                  placeholder="What you reviewed and why you reached this decision."
                />
                {/* This note is the appellant's reply -- it is shown to them
                    verbatim on /appeals. The score is on this screen and they
                    are never allowed to see it (section 8 rule 5), so the one
                    way it can escape is somebody typing it in here. */}
                <span className="mt-1 block text-xs text-text-muted">
                  Shown to the appellant word for word. Explain the decision,
                  but <strong>do not quote their score or band</strong> — they
                  are not permitted to see either.
                </span>
              </label>

              <label className="mt-3 block text-sm font-medium text-text-primary">
                New score <span className="text-text-muted">(optional)</span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={newScore}
                  onChange={(e) => setNewScore(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-olive-sage bg-cream-white p-2 text-sm"
                />
                <span className="mt-1 block text-xs text-text-muted">
                  Leave blank to uphold the appeal without changing the score —
                  a complaint can be mishandled without the score being wrong.
                </span>
              </label>

              <div className="mt-5 flex flex-wrap justify-end gap-2">
                <button
                  onClick={() => setOpen(null)}
                  disabled={busy}
                  className="rounded-lg border border-olive-sage px-3 py-2 text-sm text-text-primary hover:bg-olive-sage disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  onClick={() => void decide(false)}
                  disabled={busy}
                  className="rounded-lg border border-feedback-error px-3 py-2 text-sm text-feedback-error hover:bg-red-50 disabled:opacity-50"
                >
                  Reject appeal
                </button>
                <button
                  onClick={() => void decide(true)}
                  disabled={busy}
                  className="rounded-lg bg-feedback-success px-3 py-2 text-sm font-medium text-cream-white hover:opacity-90 disabled:opacity-50"
                >
                  Uphold appeal
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
