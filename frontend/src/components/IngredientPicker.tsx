"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Search, X, Plus, Minus, Star, AlertTriangle, Loader2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

export type Measurement = "COUNTED" | "PRESENCE";

export interface DetectionMapping {
  expected_ingredient_or_class: string;
  min_expected_count: number;
  measurement: Measurement;
  is_primary: boolean;
  is_removable: boolean;
}

interface DetectorClass {
  index: number;
  name: string;
}

interface IngredientPickerProps {
  value: DetectionMapping[];
  onChange: (mappings: DetectionMapping[]) => void;
}

// The class list is immutable for the lifetime of the app, so fetch it once and
// share the promise across every mount of this component.
let classesPromise: Promise<DetectorClass[]> | null = null;

function loadDetectorClasses(): Promise<DetectorClass[]> {
  if (!classesPromise) {
    classesPromise = apiFetch<{ classes: DetectorClass[] }>("/system/detector-classes")
      .then((data) => data.classes)
      .catch((err) => {
        classesPromise = null; // allow a retry after a failure
        throw err;
      });
  }
  return classesPromise;
}

export default function IngredientPicker({ value, onChange }: IngredientPickerProps) {
  const [classes, setClasses] = useState<DetectorClass[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    loadDetectorClasses()
      .then((list) => {
        if (active) {
          setClasses(list);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (active) {
          setLoadError(err.message || "Could not load the ingredient list.");
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const selectedNames = useMemo(
    () => new Set(value.map((m) => m.expected_ingredient_or_class)),
    [value]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return classes
      .filter((c) => !selectedNames.has(c.name))
      .filter((c) => (q ? c.name.toLowerCase().includes(q) : true));
  }, [classes, query, selectedNames]);

  const addIngredient = (name: string) => {
    // The first ingredient added becomes the main one by default; the
    // restaurant can move the marker afterwards.
    const next: DetectionMapping = {
      expected_ingredient_or_class: name,
      min_expected_count: 1,
      measurement: "COUNTED",
      is_primary: value.length === 0,
      is_removable: false,
    };
    onChange([...value, next]);
    setQuery("");
    searchRef.current?.focus();
  };

  const removeIngredient = (name: string) => {
    const remaining = value.filter((m) => m.expected_ingredient_or_class !== name);
    // Never leave a dish with ingredients but no main one.
    if (remaining.length > 0 && !remaining.some((m) => m.is_primary)) {
      remaining[0] = { ...remaining[0], is_primary: true };
    }
    onChange(remaining);
  };

  const setCount = (name: string, delta: number) => {
    onChange(
      value.map((m) =>
        m.expected_ingredient_or_class === name
          ? { ...m, min_expected_count: Math.min(50, Math.max(1, m.min_expected_count + delta)) }
          : m
      )
    );
  };

  const setPrimary = (name: string) => {
    onChange(
      value.map((m) => ({
        ...m,
        is_primary: m.expected_ingredient_or_class === name,
        // The main item of a dish can never be something the customer removes.
        is_removable:
          m.expected_ingredient_or_class === name ? false : m.is_removable,
        // A shortfall on the main item drives the refund, so it must be counted.
        measurement:
          m.expected_ingredient_or_class === name ? "COUNTED" : m.measurement,
      }))
    );
  };

  const setMeasurement = (name: string, measurement: Measurement) => {
    onChange(
      value.map((m) =>
        m.expected_ingredient_or_class === name
          ? { ...m, measurement, min_expected_count: measurement === "PRESENCE" ? 1 : m.min_expected_count }
          : m
      )
    );
  };

  const toggleRemovable = (name: string) => {
    onChange(
      value.map((m) =>
        m.expected_ingredient_or_class === name && !m.is_primary
          ? { ...m, is_removable: !m.is_removable }
          : m
      )
    );
  };

  return (
    <div className="space-y-3">
      <div>
        <label className="block text-[11px] font-semibold text-text-primary mb-1">
          Detectable Ingredients
        </label>
        <p className="text-[11px] text-text-muted leading-relaxed">
          Choose what the AI should expect to see in a photo of this dish. Only
          ingredients the model can recognise are listed. Mark one as the{" "}
          <span className="font-semibold text-olive-dark">main item</span> — the
          one that stands for the whole dish, so a missing dish can be told
          apart from a missing ingredient. Use{" "}
          <span className="font-semibold">Present</span> for garnishes and
          sauces that cannot be counted, and{" "}
          <span className="font-semibold">Removable</span> for anything a
          customer may ask to leave out.
        </p>
      </div>

      {loadError && (
        <div className="p-2.5 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-lg text-[11px] flex items-start gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{loadError}</span>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {/* Available */}
        <div className="border border-olive-sage/60 rounded-xl bg-cream-white/60 overflow-hidden flex flex-col">
          <div className="p-2 border-b border-olive-sage/50 bg-olive-sage/15">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-text-muted absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                ref={searchRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={loading ? "Loading ingredients…" : "Search ingredients…"}
                disabled={loading || !!loadError}
                className="w-full pl-8 pr-2 py-1.5 text-[11px] bg-cream-white border border-olive-sage rounded-lg focus:outline-none focus:ring-2 focus:ring-olive-light disabled:opacity-60"
              />
            </div>
          </div>

          <div className="max-h-44 sm:max-h-52 overflow-y-auto p-1.5">
            {loading ? (
              <div className="flex items-center justify-center gap-2 py-8 text-[11px] text-text-muted">
                <Loader2 className="w-4 h-4 animate-spin" /> Loading…
              </div>
            ) : filtered.length === 0 ? (
              <div className="py-8 text-center text-[11px] text-text-muted">
                {query ? `No ingredient matches "${query}".` : "All ingredients added."}
              </div>
            ) : (
              <div className="flex flex-wrap gap-1">
                {filtered.map((c) => (
                  <button
                    key={c.index}
                    type="button"
                    onClick={() => addIngredient(c.name)}
                    className="inline-flex items-center gap-1 px-2 py-1 text-[11px] bg-cream-white border border-olive-sage/70 rounded-md hover:border-olive-dark hover:bg-olive-sage/20 transition text-text-primary"
                  >
                    <Plus className="w-3 h-3 text-olive-dark" />
                    {c.name}
                  </button>
                ))}
              </div>
            )}
          </div>

          {!loading && !loadError && (
            <div className="px-2.5 py-1.5 border-t border-olive-sage/40 text-[10px] text-text-muted">
              {filtered.length} of {classes.length} ingredients available
            </div>
          )}
        </div>

        {/* Selected */}
        <div className="border border-olive-sage/60 rounded-xl bg-cream-white/60 overflow-hidden flex flex-col">
          <div className="px-2.5 py-2 border-b border-olive-sage/50 bg-olive-sage/15 text-[11px] font-semibold text-text-primary">
            This dish contains ({value.length})
          </div>

          <div className="max-h-44 sm:max-h-52 overflow-y-auto divide-y divide-olive-sage/30">
            {value.length === 0 ? (
              <div className="py-8 px-3 text-center text-[11px] text-text-muted">
                No ingredients selected. Complaints about this dish cannot be
                checked against the photo.
              </div>
            ) : (
              value.map((m) => (
                <div key={m.expected_ingredient_or_class} className="p-2 space-y-1.5">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-[11px] text-text-primary flex-1 min-w-0 truncate">
                      {m.expected_ingredient_or_class}
                    </span>

                    <button
                      type="button"
                      onClick={() => setPrimary(m.expected_ingredient_or_class)}
                      title="The item that represents the whole dish"
                      className={`inline-flex items-center gap-1 px-1.5 py-1 rounded-md text-[10px] font-semibold transition border ${
                        m.is_primary
                          ? "bg-olive-dark text-white border-olive-dark"
                          : "bg-cream-white text-text-muted border-olive-sage hover:border-olive-dark"
                      }`}
                    >
                      <Star className={`w-3 h-3 ${m.is_primary ? "fill-current" : ""}`} />
                      <span className="hidden sm:inline">Main</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => removeIngredient(m.expected_ingredient_or_class)}
                      className="p-1 text-feedback-error hover:bg-red-50 rounded-md"
                      aria-label={`Remove ${m.expected_ingredient_or_class}`}
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 pl-0.5">
                    {/* Counted vs presence */}
                    <div className="inline-flex rounded-md border border-olive-sage overflow-hidden">
                      <button
                        type="button"
                        onClick={() => setMeasurement(m.expected_ingredient_or_class, "COUNTED")}
                        className={`px-1.5 py-0.5 text-[10px] font-semibold transition ${
                          m.measurement === "COUNTED"
                            ? "bg-olive-sage/60 text-olive-dark"
                            : "bg-cream-white text-text-muted hover:bg-olive-sage/20"
                        }`}
                      >
                        Counted
                      </button>
                      <button
                        type="button"
                        onClick={() => setMeasurement(m.expected_ingredient_or_class, "PRESENCE")}
                        disabled={m.is_primary}
                        title={m.is_primary ? "The main item is always counted" : "Just check it is there"}
                        className={`px-1.5 py-0.5 text-[10px] font-semibold transition border-l border-olive-sage disabled:opacity-40 ${
                          m.measurement === "PRESENCE"
                            ? "bg-olive-sage/60 text-olive-dark"
                            : "bg-cream-white text-text-muted hover:bg-olive-sage/20"
                        }`}
                      >
                        Present
                      </button>
                    </div>

                    {m.measurement === "COUNTED" ? (
                      <div className="flex items-center gap-0.5 bg-cream-white border border-olive-sage rounded-md">
                        <button
                          type="button"
                          onClick={() => setCount(m.expected_ingredient_or_class, -1)}
                          disabled={m.min_expected_count <= 1}
                          className="p-1 hover:bg-olive-sage/30 rounded-l-md disabled:opacity-30"
                          aria-label="Decrease expected count"
                        >
                          <Minus className="w-3 h-3" />
                        </button>
                        <span className="text-[11px] font-bold w-5 text-center tabular-nums">
                          {m.min_expected_count}
                        </span>
                        <button
                          type="button"
                          onClick={() => setCount(m.expected_ingredient_or_class, 1)}
                          className="p-1 hover:bg-olive-sage/30 rounded-r-md"
                          aria-label="Increase expected count"
                        >
                          <Plus className="w-3 h-3" />
                        </button>
                      </div>
                    ) : (
                      <span className="text-[10px] text-text-muted italic">no count</span>
                    )}

                    <label
                      title={
                        m.is_primary
                          ? "The main item cannot be removed"
                          : "Customer may order this dish without it"
                      }
                      className={`inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded-md border cursor-pointer transition ${
                        m.is_primary
                          ? "opacity-40 cursor-not-allowed border-olive-sage text-text-muted"
                          : m.is_removable
                          ? "bg-olive-light/30 border-olive-light text-olive-dark font-semibold"
                          : "bg-cream-white border-olive-sage text-text-muted hover:border-olive-dark"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={m.is_removable}
                        disabled={m.is_primary}
                        onChange={() => toggleRemovable(m.expected_ingredient_or_class)}
                        className="hidden"
                      />
                      Removable
                    </label>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {value.length === 0 && (
        <div className="p-2.5 bg-amber-50 border border-amber-300/60 text-amber-800 rounded-lg text-[11px] flex items-start gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>
            Without ingredients, a customer complaint about this dish cannot be
            verified from the photo and will be handled manually.
          </span>
        </div>
      )}
    </div>
  );
}
