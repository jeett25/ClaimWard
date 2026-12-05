"use client";

/**
 * Model behaviour over a window, from telemetry the system already recorded.
 *
 * `model_inference_results` has carried duration_ms, confidence and status for
 * every run since the system was built; nothing read it in aggregate. This
 * panel is that read. It answers two questions the project actually has open:
 *
 *   1. Did the foreign-object swap (768px -> 512px) make inference faster in
 *      production? The bench said 2.15x. The p50/p95 column is the check.
 *   2. Where should conf_high sit? MODEL_SELECTION.md section 6 records that
 *      0.65 was never tuned against a measured distribution. The histogram is
 *      that distribution, with the two thresholds drawn on it.
 *
 * Register: a records system, not a marketplace -- dense rows, hairline rules,
 * no motion beyond a fade. Figures use `figure-mono` so columns align, which is
 * the whole point of a table nobody reads top-to-bottom.
 *
 * Latency is per-model and NOT comparable across models: siamese_dinov2 times
 * the embedding comparison only, because the DINOv2 forward pass happens at
 * upload time and is cached (see `embedding_service`). Stated in the UI too.
 *
 * Colour: `decision` (purple) marks only the automatic-approval threshold,
 * because that is the point at which the system decides by itself. It is a
 * surface and a rule here, never type -- #8B5CF6 fails AA on all our grounds.
 */

import React, { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

const WINDOWS = [
  { key: "24h", label: "24 hours" },
  { key: "7d", label: "7 days" },
  { key: "30d", label: "30 days" },
  { key: "all", label: "All time" },
] as const;

// Mirrors settings_service DEFAULTS. Shown as reference lines, not enforced
// here -- an admin may have changed them, and this panel reports rather than
// decides.
const CONF_HIGH = 0.65;
const CONF_LOW = 0.35;

interface ModelRow {
  model_name: string;
  model_version: string;
  runs: number;
  failures: number;
  failure_rate: number;
  p50_ms: number | null;
  p95_ms: number | null;
  max_ms: number | null;
  mean_confidence: number | null;
}

interface Bucket {
  from: number;
  to: number;
  count: number;
  fraction: number;
}

interface Histogram {
  model_name: string;
  total: number;
  buckets: Bucket[];
}

interface Telemetry {
  window: string;
  since: string | null;
  generated_at: string;
  models: ModelRow[];
  confidence: Histogram[];
  verdicts: Record<string, number>;
  llm: {
    by_source: Record<string, number>;
    models: Record<string, number>;
    decided: number;
    fallback: number;
    fallback_rate: number | null;
    with_error: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    cost_usd: number | null;
    cost_per_conversation_usd: number | null;
    priced_conversations: number;
    latency_p50_ms: number | null;
    latency_p95_ms: number | null;
  };
  refunds: { count: number; amount: string };
  complaints_by_category: Record<string, number>;
}

/** An em dash, not a zero: "no data" is not a measurement. */
const figure = (value: number | null | undefined, suffix = "") =>
  value === null || value === undefined ? "—" : `${value}${suffix}`;

export default function TelemetryPanel() {
  const [window_, setWindow] = useState<string>("7d");
  const [data, setData] = useState<Telemetry | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (which: string) => {
    setLoading(true);
    setError(null);
    try {
      // apiFetch returns the parsed body, throws on a non-ok status with a
      // message already fit to show, and prefixes /api itself.
      setData(await apiFetch<Telemetry>(`/admin/telemetry?window=${which}`));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Telemetry unavailable");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(window_);
  }, [window_, load]);

  return (
    <div>
      <h1 className="font-display text-3xl text-ink">Model behaviour</h1>
      <p className="mt-2xs max-w-prose text-ink-muted">
        Measured from the inference rows the system writes on every complaint.
        Nothing here is new instrumentation; it is the first time these rows
        have been read in aggregate.
      </p>

      <div
        role="group"
        aria-label="Reporting window"
        className="mt-m flex gap-3xs border-b border-rule"
      >
        {WINDOWS.map((w) => (
          <button
            key={w.key}
            onClick={() => setWindow(w.key)}
            aria-current={window_ === w.key ? "true" : undefined}
            className={`px-s py-2xs border-b-2 transition-colors duration-150 ease-out ${
              window_ === w.key
                ? "border-forest text-ink"
                : "border-transparent text-ink-muted hover:text-ink"
            }`}
          >
            {w.label}
          </button>
        ))}
      </div>

      {error && (
        <p role="alert" className="mt-m text-outcome-danger">
          {error}
        </p>
      )}
      {loading && !data && <p className="mt-m text-ink-muted">Reading…</p>}

      {data && (
        <div className={loading ? "opacity-60 transition-opacity" : ""}>
          {/* ── Latency and failure rate ───────────────────────────── */}
          <section className="mt-l" aria-labelledby="latency-heading">
            <h2 id="latency-heading" className="font-display text-xl text-ink">
              Latency and failures, per model
            </h2>
            <p className="mt-3xs text-sm text-ink-muted">
              Failed runs are counted but excluded from the percentiles: a
              failure records nothing for duration, and averaging those zeros in
              would make a broken model look like the fastest one here.
            </p>
            <p className="mt-2xs text-sm text-ink-faint">
              The rows are not like-for-like, and the fastest one is the
              clearest example. <span className="figure-mono">siamese_dinov2</span>{" "}
              times only the comparison: the DINOv2 pass that produces the
              embeddings runs when a photograph is uploaded, is cached to disk,
              and is not counted here. The detector rows do include their
              forward pass. Compare each model against itself over time rather
              than against the others.
            </p>

            {data.models.length === 0 ? (
              <p className="mt-s text-ink-muted">
                No inference in this window.
              </p>
            ) : (
              <div className="mt-s overflow-x-auto">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-rule-strong text-sm text-ink-muted">
                      <th scope="col" className="py-2xs pr-m font-medium">Model</th>
                      <th scope="col" className="py-2xs pr-m font-medium">Version</th>
                      <th scope="col" className="py-2xs pr-m font-medium text-right">Runs</th>
                      <th scope="col" className="py-2xs pr-m font-medium text-right">Failed</th>
                      <th scope="col" className="py-2xs pr-m font-medium text-right">p50</th>
                      <th scope="col" className="py-2xs pr-m font-medium text-right">p95</th>
                      <th scope="col" className="py-2xs pr-m font-medium text-right">Slowest</th>
                      <th scope="col" className="py-2xs font-medium text-right">Mean conf.</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.models.map((m) => (
                      <tr key={`${m.model_name}@${m.model_version}`} className="border-b border-rule">
                        <td className="py-2xs pr-m text-ink">{m.model_name}</td>
                        <td className="py-2xs pr-m figure-mono text-sm text-ink-muted">
                          {m.model_version}
                        </td>
                        <td className="py-2xs pr-m figure-mono text-right text-ink">{m.runs}</td>
                        <td
                          className={`py-2xs pr-m figure-mono text-right ${
                            m.failures > 0 ? "text-outcome-danger" : "text-ink-muted"
                          }`}
                        >
                          {m.failures > 0
                            ? `${m.failures} (${(m.failure_rate * 100).toFixed(1)}%)`
                            : "0"}
                        </td>
                        <td className="py-2xs pr-m figure-mono text-right text-ink">
                          {figure(m.p50_ms, " ms")}
                        </td>
                        <td className="py-2xs pr-m figure-mono text-right text-ink">
                          {figure(m.p95_ms, " ms")}
                        </td>
                        <td className="py-2xs pr-m figure-mono text-right text-ink-muted">
                          {figure(m.max_ms, " ms")}
                        </td>
                        <td className="py-2xs figure-mono text-right text-ink">
                          {m.mean_confidence === null
                            ? "—"
                            : m.mean_confidence.toFixed(3)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* ── Confidence distribution ─────────────────────────────── */}
          <section className="mt-l" aria-labelledby="confidence-heading">
            <h2 id="confidence-heading" className="font-display text-xl text-ink">
              Confidence distribution
            </h2>
            <p className="mt-3xs max-w-prose text-sm text-ink-muted">
              Read against the two thresholds. A model whose mass sits below{" "}
              <span className="figure-mono">{CONF_HIGH}</span> can never produce
              an automatic approval, however good its mAP looks — the band at or
              above it is the only part that decides by itself.
            </p>

            <p className="mt-s flex items-center gap-2xs text-sm text-ink-muted">
              <span
                aria-hidden={true}
                className="inline-block h-3 w-3 rounded-sm bg-decision"
              />
              at or above {CONF_HIGH} — decides automatically
              <span
                aria-hidden={true}
                className="ml-s inline-block h-3 w-3 rounded-sm bg-forest"
              />
              between {CONF_LOW} and {CONF_HIGH} — escalates
              <span
                aria-hidden={true}
                className="ml-s inline-block h-3 w-3 rounded-sm bg-forest-soft"
              />
              below {CONF_LOW}
            </p>

            {data.confidence.length === 0 ? (
              <p className="mt-s text-ink-muted">No successful runs in this window.</p>
            ) : (
              <div className="mt-s grid gap-m lg:grid-cols-2">
                {data.confidence.map((h) => {
                  const peak = Math.max(...h.buckets.map((b) => b.count), 1);
                  const decides = h.buckets
                    .filter((b) => b.from >= CONF_HIGH)
                    .reduce((sum, b) => sum + b.fraction, 0);
                  return (
                    <div
                      key={h.model_name}
                      className="rounded-l border border-rule bg-paper-raised p-m"
                    >
                      <div className="flex items-baseline justify-between gap-s">
                        <h3 className="text-ink">{h.model_name}</h3>
                        <p className="text-sm text-ink-muted">
                          <span className="figure-mono">{h.total}</span> runs
                        </p>
                      </div>
                      <p className="mt-3xs text-sm text-ink-muted">
                        <span className="figure-mono">
                          {(decides * 100).toFixed(1)}%
                        </span>{" "}
                        at or above {CONF_HIGH}
                      </p>

                      <ul className="mt-s space-y-3xs">
                        {h.buckets.map((b) => (
                          <li key={b.from} className="flex items-center gap-2xs">
                            <span className="w-20 shrink-0 figure-mono text-xs text-ink-muted">
                              {b.from.toFixed(1)}–{b.to.toFixed(1)}
                            </span>
                            <span className="h-3 flex-1 bg-paper-sunken">
                              <span
                                className={`block h-full ${
                                  b.from >= CONF_HIGH
                                    ? "bg-decision"
                                    : b.from >= CONF_LOW
                                      ? "bg-forest"
                                      : "bg-forest-soft"
                                }`}
                                style={{ width: `${(b.count / peak) * 100}%` }}
                              />
                            </span>
                            <span className="w-10 shrink-0 figure-mono text-xs text-right text-ink-muted">
                              {b.count}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* ── Verdicts and the assistant ──────────────────────────── */}
          <section className="mt-l grid gap-m lg:grid-cols-2" aria-label="Outcomes">
            <div className="rounded-l border border-rule bg-paper-raised p-m">
              <h2 className="font-display text-xl text-ink">Verdicts</h2>
              <p className="mt-3xs text-sm text-ink-muted">
                The manual-review share is the system&apos;s own admission that
                it could not decide — the cost the automation was meant to remove.
              </p>
              {Object.keys(data.verdicts).length === 0 ? (
                <p className="mt-s text-ink-muted">No decisions in this window.</p>
              ) : (
                <dl className="mt-s space-y-2xs">
                  {Object.entries(data.verdicts)
                    .sort((a, b) => b[1] - a[1])
                    .map(([verdict, count]) => (
                      <div key={verdict} className="flex justify-between border-b border-rule pb-2xs">
                        <dt className="text-ink">{verdict.replace(/_/g, " ")}</dt>
                        <dd className="figure-mono text-ink">{count}</dd>
                      </div>
                    ))}
                </dl>
              )}
            </div>

            <div className="rounded-l border border-rule bg-paper-raised p-m">
              <h2 className="font-display text-xl text-ink">Intake assistant</h2>
              <p className="mt-3xs text-sm text-ink-muted">
                A rising fallback share means the assistant is quietly degrading
                while every complaint still completes — the deterministic path
                is correct, just blunter.
              </p>
              <dl className="mt-s space-y-2xs">
                <div className="flex justify-between border-b border-rule pb-2xs">
                  <dt className="text-ink">Conversations routed</dt>
                  <dd className="figure-mono text-ink">{data.llm.decided}</dd>
                </div>
                <div className="flex justify-between border-b border-rule pb-2xs">
                  <dt className="text-ink">Fell back to rules</dt>
                  <dd className="figure-mono text-ink">{data.llm.fallback}</dd>
                </div>
                <div className="flex justify-between border-b border-rule pb-2xs">
                  <dt className="text-ink">Fallback rate</dt>
                  <dd className="figure-mono text-ink">
                    {data.llm.fallback_rate === null
                      ? "—"
                      : `${(data.llm.fallback_rate * 100).toFixed(1)}%`}
                  </dd>
                </div>
                <div className="flex justify-between border-b border-rule pb-2xs">
                  <dt className="text-ink">Routings carrying an error</dt>
                  <dd className="figure-mono text-ink">{data.llm.with_error}</dd>
                </div>
                <div className="flex justify-between border-b border-rule pb-2xs">
                  <dt className="text-ink">Tokens in / out</dt>
                  <dd className="figure-mono text-ink">
                    {data.llm.prompt_tokens} / {data.llm.completion_tokens}
                  </dd>
                </div>
                <div className="flex justify-between border-b border-rule pb-2xs">
                  <dt className="text-ink">Call latency p50 / p95</dt>
                  <dd className="figure-mono text-ink">
                    {figure(data.llm.latency_p50_ms, " ms")} /{" "}
                    {figure(data.llm.latency_p95_ms, " ms")}
                  </dd>
                </div>
                <div className="flex justify-between pb-2xs">
                  <dt className="text-ink">Estimated cost</dt>
                  <dd className="figure-mono text-ink">
                    {data.llm.cost_usd === null
                      ? "—"
                      : `$${data.llm.cost_usd.toFixed(4)}`}
                  </dd>
                </div>
              </dl>
              {data.llm.cost_usd === null && data.llm.decided > 0 && (
                <p className="mt-2xs text-sm text-ink-faint">
                  Token counts are exact. Cost needs a rate: set{" "}
                  <span className="figure-mono">GROQ_COST_PER_MTOK_IN</span> and{" "}
                  <span className="figure-mono">GROQ_COST_PER_MTOK_OUT</span> from
                  Groq&apos;s pricing page. Left unset it shows nothing rather
                  than a figure that looks free.
                </p>
              )}
            </div>
          </section>

          <p className="mt-l text-sm text-ink-faint">
            Window <span className="figure-mono">{data.window}</span>
            {data.since && (
              <>
                {" "}from <span className="figure-mono">{data.since}</span>
              </>
            )}
            , read at <span className="figure-mono">{data.generated_at}</span>.
          </p>
        </div>
      )}
    </div>
  );
}
