"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Loader2,
  LogOut,
  MapPin,
  Package,
  X,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import CameraCapture from "@/components/CameraCapture";
import Logo from "@/components/Logo";

interface DeliveryOrder {
  id: string;
  order_number: string;
  status: string;
  total_amount: string;
  restaurant_name: string;
  restaurant_address: string;
  delivery_address: string;
  special_instructions?: string;
  placed_at: string;
  assigned_at?: string;
  has_dispatch_evidence: boolean;
  has_delivery_evidence: boolean;
  items: {
    item_name: string;
    quantity: number;
  }[];
}

/**
 * The three legs of a delivery, and the one action that ends each.
 *
 * These are the only transitions `VALID_DELIVERY_TRANSITIONS` allows, so the
 * courier is never offered a button the server would refuse. The last one has
 * no `next`: marking an order delivered is gated on the doorstep photograph
 * existing, so it opens the camera instead.
 */
const LEGS = [
  {
    status: "ASSIGNED",
    label: "Collect",
    action: "Picked it up",
    next: "PICKED_UP",
  },
  {
    status: "PICKED_UP",
    label: "On the way",
    action: "On the way",
    next: "OUT_FOR_DELIVERY",
  },
  {
    status: "OUT_FOR_DELIVERY",
    label: "At the door",
    action: "Take the doorstep photograph",
    next: null,
  },
] as const;

const legIndex = (status: string) => LEGS.findIndex((l) => l.status === status);

export default function DeliveryPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<"now" | "delivered">("now");
  const [availableOrders, setAvailableOrders] = useState<DeliveryOrder[]>([]);
  const [assignedOrders, setAssignedOrders] = useState<DeliveryOrder[]>([]);
  const [loading, setLoading] = useState(true);

  // Doorstep camera state.
  const [orderForCompletion, setOrderForCompletion] = useState<DeliveryOrder | null>(null);
  const [deliveryPhotoFile, setDeliveryPhotoFile] = useState<File | null>(null);
  const [uploadingDelivery, setUploadingDelivery] = useState(false);
  const [deliveryErrorMsg, setDeliveryErrorMsg] = useState<string | null>(null);
  // Bumped when the server refuses a photograph, remounting the camera so the
  // rejected shot cannot simply be resubmitted.
  const [captureAttempt, setCaptureAttempt] = useState(0);

  // Refusals are shown on the job they belong to. An alert() blocks the tab,
  // cannot be styled, and throws the message away on dismissal, which on a
  // phone outdoors is exactly when it is needed.
  const [busyId, setBusyId] = useState<string | null>(null);
  const [jobErrors, setJobErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    (async () => {
      await loadData();
      setLoading(false);
    })();
  }, []);

  const loadData = async () => {
    try {
      const avail = await apiFetch<DeliveryOrder[]>("/delivery/available");
      setAvailableOrders(avail);

      const assigned = await apiFetch<DeliveryOrder[]>("/delivery/assigned");
      setAssignedOrders(assigned);
    } catch (err) {
      console.error(err);
    }
  };

  const handleLogout = async () => {
    await apiFetch("/auth/logout", { method: "POST" });
    if (typeof window !== "undefined") localStorage.clear();
    router.push("/login");
  };

  const noteError = (orderId: string, message: string) =>
    setJobErrors((prev) => ({ ...prev, [orderId]: message }));

  const clearError = (orderId: string) =>
    setJobErrors(({ [orderId]: _gone, ...rest }) => rest);

  const handleAcceptOrder = async (orderId: string) => {
    clearError(orderId);
    setBusyId(orderId);
    try {
      await apiFetch(`/delivery/orders/${orderId}/accept`, { method: "POST" });
      await loadData();
      setActiveTab("now");
    } catch (err: any) {
      // Another courier almost certainly took it. Reload either way, so the
      // list stops offering a job that is gone.
      noteError(
        orderId,
        err?.message || "That job is no longer available. Someone else took it."
      );
      await loadData();
    } finally {
      setBusyId(null);
    }
  };

  const handleUpdateStatus = async (orderId: string, newStatus: string) => {
    clearError(orderId);
    setBusyId(orderId);
    try {
      await apiFetch(`/delivery/orders/${orderId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      await loadData();
    } catch (err: any) {
      noteError(orderId, err?.message || "That step was refused.");
    } finally {
      setBusyId(null);
    }
  };

  const handleCompleteDelivery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!orderForCompletion || !deliveryPhotoFile) {
      setDeliveryErrorMsg("The doorstep photograph is required before this can be delivered.");
      return;
    }

    setUploadingDelivery(true);
    setDeliveryErrorMsg(null);

    try {
      const formData = new FormData();
      formData.append("photo", deliveryPhotoFile);

      await apiFetch(`/delivery/orders/${orderForCompletion.id}/delivery-evidence`, {
        method: "POST",
        body: formData,
      });

      await apiFetch(`/delivery/orders/${orderForCompletion.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "DELIVERED" }),
      });

      setDeliveryPhotoFile(null);
      setOrderForCompletion(null);
      await loadData();
      setActiveTab("delivered");
    } catch (err: any) {
      setDeliveryErrorMsg(err?.message || "The delivery could not be completed.");
      setDeliveryPhotoFile(null);
      setCaptureAttempt((n) => n + 1);
    } finally {
      setUploadingDelivery(false);
    }
  };

  const currentActiveOrders = assignedOrders.filter(
    (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED"
  );
  const completedOrders = assignedOrders.filter((o) => o.status === "DELIVERED");

  return (
    <div className="min-h-dvh bg-paper flex flex-col">
      <header className="bg-forest text-paper">
        <div className="mx-auto max-w-3xl w-full px-s sm:px-m py-s flex items-center justify-between gap-s">
          <span className="inline-flex items-center gap-2xs min-w-0">
            <Logo className="w-8 h-8 shrink-0" />
            <span className="font-display text-xl truncate">Courier</span>
          </span>
          <div className="flex items-center gap-2xs shrink-0">
            {/* A courier can contest a tamper flag attributed to them. */}
            <Link
              href="/appeals"
              className="whitespace-nowrap px-s py-2xs rounded-m border border-paper/40
                         transition-colors duration-150 ease-out
                         hover:border-paper active:bg-forest-deep"
            >
              Appeals
            </Link>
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
          aria-label="Courier sections"
          className="mx-auto max-w-3xl w-full px-s sm:px-m flex gap-3xs"
        >
          {([
            { key: "now", label: "Now" },
            { key: "delivered", label: "Delivered" },
          ] as const).map((tab) => (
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
              {tab.key === "delivered" && completedOrders.length > 0 && (
                <span className="ml-2xs figure-mono text-sm opacity-70">
                  {completedOrders.length}
                </span>
              )}
            </button>
          ))}
        </nav>
      </header>

      {/* Phone-first, and capped: this is read outdoors on a handset, and a
          line of text stretched across a laptop is harder to scan, not easier. */}
      <main className="mx-auto max-w-3xl w-full px-s sm:px-m py-m flex-1">
        {loading && (
          <p className="flex items-center justify-center gap-2xs py-3xl text-ink-muted">
            <Loader2 aria-hidden={true} className="w-5 h-5 motion-safe:animate-spin" />
            Loading
          </p>
        )}

        {!loading && activeTab === "now" && (
          <div className="space-y-l">
            {/* The job in progress, always first. A courier should never have
                to go looking for the thing they are currently doing. */}
            <section>
              <h1 className="font-display text-3xl text-ink">In progress</h1>

              {currentActiveOrders.length === 0 ? (
                <p className="mt-s rounded-l border border-rule bg-paper-raised p-l text-center text-ink-muted">
                  Nothing in progress. Accept a job below to start one.
                </p>
              ) : (
                <ul className="mt-s space-y-m">
                  {currentActiveOrders.map((o) => {
                    const i = legIndex(o.status);
                    const leg = i >= 0 ? LEGS[i] : null;
                    return (
                      <li
                        key={o.id}
                        className="rounded-l border-2 border-forest bg-paper-raised p-m"
                      >
                        <div className="flex flex-wrap items-baseline justify-between gap-s">
                          <div className="min-w-0">
                            <p className="figure-mono text-ink">{o.order_number}</p>
                            <p className="font-display text-2xl text-ink">
                              {o.restaurant_name}
                            </p>
                          </div>
                          <p className="figure-mono text-xl text-ink">
                            ₹{parseFloat(o.total_amount).toFixed(2)}
                          </p>
                        </div>

                        {/* The three legs. */}
                        <ol className="mt-s flex gap-2xs" aria-label="Delivery progress">
                          {LEGS.map((l, index) => (
                            <li
                              key={l.status}
                              className="flex-1 min-w-0"
                              aria-current={index === i ? "step" : undefined}
                            >
                              <span
                                aria-hidden="true"
                                className={`block h-1.5 rounded-s ${
                                  index <= i ? "bg-forest" : "bg-paper-sunken"
                                }`}
                              />
                              <span
                                className={`block mt-3xs text-sm truncate ${
                                  index === i ? "text-ink" : "text-ink-muted"
                                }`}
                              >
                                {l.label}
                              </span>
                            </li>
                          ))}
                        </ol>

                        <dl className="mt-m space-y-2xs">
                          <div className="flex gap-2xs">
                            <dt className="sr-only">Collect from</dt>
                            <Package
                              aria-hidden={true}
                              className="w-5 h-5 shrink-0 mt-0.5 text-ink-muted"
                            />
                            <dd className="text-ink-muted break-words">
                              {o.restaurant_address}
                            </dd>
                          </div>
                          <div className="flex gap-2xs">
                            <dt className="sr-only">Deliver to</dt>
                            <MapPin
                              aria-hidden={true}
                              className="w-5 h-5 shrink-0 mt-0.5 text-forest"
                            />
                            <dd className="text-ink break-words">
                              {o.delivery_address}
                            </dd>
                          </div>
                        </dl>

                        <ul className="mt-s flex flex-wrap gap-2xs">
                          {o.items.map((it, index) => (
                            <li
                              key={`${o.id}-${index}`}
                              className="px-2xs py-3xs rounded-s border border-rule text-sm text-ink-muted"
                            >
                              {it.item_name}
                              <span className="figure-mono"> ×{it.quantity}</span>
                            </li>
                          ))}
                        </ul>

                        {o.special_instructions && (
                          <p className="mt-s text-ink-muted break-words">
                            Note: {o.special_instructions}
                          </p>
                        )}

                        {jobErrors[o.id] && (
                          <p
                            role="alert"
                            className="mt-s rounded-m border border-outcome-danger p-s
                                       flex items-start gap-2xs text-outcome-danger"
                          >
                            <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                            <span className="break-words">{jobErrors[o.id]}</span>
                          </p>
                        )}

                        {/* One action, large, at the bottom where a thumb is. */}
                        {leg && (
                          <button
                            onClick={() =>
                              leg.next
                                ? handleUpdateStatus(o.id, leg.next)
                                : setOrderForCompletion(o)
                            }
                            disabled={busyId === o.id}
                            className={`mt-m w-full h-14 rounded-m font-medium whitespace-nowrap
                                        inline-flex items-center justify-center gap-2xs
                                        transition-colors duration-150 ease-out
                                        disabled:opacity-50 disabled:cursor-not-allowed ${
                                          leg.next
                                            ? "bg-forest text-paper hover:bg-forest-soft active:bg-forest-deep"
                                            : "bg-decision text-decision-ink hover:opacity-90 active:opacity-80"
                                        }`}
                          >
                            {busyId === o.id ? (
                              <Loader2
                                aria-hidden={true}
                                className="w-5 h-5 motion-safe:animate-spin"
                              />
                            ) : (
                              !leg.next && <Camera aria-hidden={true} className="w-5 h-5" />
                            )}
                            {leg.action}
                          </button>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {/* Jobs anyone can take. */}
            <section>
              <h2 className="font-display text-2xl text-ink">
                Available now{" "}
                <span className="figure-mono text-ink-muted">
                  {availableOrders.length}
                </span>
              </h2>

              {availableOrders.length === 0 ? (
                <p className="mt-s rounded-l border border-rule bg-paper-raised p-l text-center text-ink-muted">
                  No jobs waiting. New ones appear here as kitchens finish
                  packing them.
                </p>
              ) : (
                <ul className="mt-s space-y-s">
                  {availableOrders.map((o) => (
                    <li
                      key={o.id}
                      className="rounded-l border border-rule bg-paper-raised p-m"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-s">
                        <div className="min-w-0">
                          <p className="figure-mono text-sm text-ink-muted">
                            {o.order_number}
                          </p>
                          <p className="font-display text-xl text-ink">
                            {o.restaurant_name}
                          </p>
                        </div>
                        <p className="figure-mono text-ink">
                          ₹{parseFloat(o.total_amount).toFixed(2)}
                        </p>
                      </div>

                      <p className="mt-2xs flex gap-2xs text-ink-muted">
                        <MapPin aria-hidden={true} className="w-4 h-4 shrink-0 mt-0.5" />
                        <span className="break-words">{o.delivery_address}</span>
                      </p>

                      {jobErrors[o.id] && (
                        <p
                          role="alert"
                          className="mt-s rounded-m border border-outcome-danger p-s
                                     flex items-start gap-2xs text-outcome-danger"
                        >
                          <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                          <span className="break-words">{jobErrors[o.id]}</span>
                        </p>
                      )}

                      <button
                        onClick={() => handleAcceptOrder(o.id)}
                        disabled={busyId === o.id}
                        className="mt-s w-full h-12 rounded-m border border-forest text-forest
                                   font-medium whitespace-nowrap inline-flex items-center justify-center gap-2xs
                                   transition-colors duration-150 ease-out
                                   hover:bg-paper-sunken active:bg-paper-sunken
                                   disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        {busyId === o.id && (
                          <Loader2
                            aria-hidden={true}
                            className="w-4 h-4 motion-safe:animate-spin"
                          />
                        )}
                        Accept this job
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}

        {!loading && activeTab === "delivered" && (
          <section>
            <h1 className="font-display text-3xl text-ink">Delivered</h1>

            {completedOrders.length === 0 ? (
              <p className="mt-s rounded-l border border-rule bg-paper-raised p-l text-center text-ink-muted">
                Nothing delivered yet.
              </p>
            ) : (
              <ul className="mt-s space-y-s">
                {completedOrders.map((o) => (
                  <li
                    key={o.id}
                    className="rounded-l border border-rule bg-paper-raised p-m"
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-s">
                      <div className="min-w-0">
                        <p className="figure-mono text-sm text-ink-muted">
                          {o.order_number}
                        </p>
                        <p className="font-display text-xl text-ink">
                          {o.restaurant_name}
                        </p>
                        <p className="text-ink-muted break-words">
                          {o.delivery_address}
                        </p>
                      </div>
                      <p className="figure-mono text-ink">
                        ₹{parseFloat(o.total_amount).toFixed(2)}
                      </p>
                    </div>
                    <p className="mt-2xs inline-flex items-center gap-2xs text-ink-muted">
                      <CheckCircle2
                        aria-hidden={true}
                        className="w-4 h-4 text-outcome-ok"
                      />
                      Doorstep photograph recorded
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
      </main>

      {/* The doorstep photograph, full screen. This is taken on a handset at
          somebody's door, so the preview gets the whole display rather than a
          corner of a card. */}
      {orderForCompletion && (
        <div
          className="fixed inset-0 z-50 bg-paper flex flex-col"
          role="dialog"
          aria-modal="true"
          aria-labelledby="doorstep-title"
        >
          <header className="bg-forest text-paper shrink-0">
            <div className="mx-auto max-w-3xl w-full px-s sm:px-m py-s flex items-center justify-between gap-s">
              <div className="min-w-0">
                <h2 id="doorstep-title" className="font-display text-xl truncate">
                  Doorstep photograph
                </h2>
                <p className="figure-mono text-sm text-paper/70 truncate">
                  {orderForCompletion.order_number}
                </p>
              </div>
              <button
                onClick={() => {
                  setOrderForCompletion(null);
                  setDeliveryPhotoFile(null);
                  setDeliveryErrorMsg(null);
                }}
                className="shrink-0 p-2xs rounded-m transition-colors duration-150 ease-out
                           hover:bg-forest-deep active:bg-forest-deep"
              >
                <X aria-hidden={true} className="w-5 h-5" />
                <span className="sr-only">Cancel</span>
              </button>
            </div>
          </header>

          <form
            onSubmit={handleCompleteDelivery}
            className="flex-1 overflow-y-auto"
          >
            <div className="mx-auto max-w-3xl w-full px-s sm:px-m py-m space-y-s">
              <p className="text-ink-muted">
                Photograph the package where you are leaving it. This is the
                second of the three photographs a claim is weighed against, so
                it is what shows the package was intact when it reached the
                door.
              </p>

              {deliveryErrorMsg && (
                <p
                  role="alert"
                  className="rounded-m border border-outcome-danger p-s
                             flex items-start gap-2xs text-outcome-danger"
                >
                  <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                  <span className="break-words">{deliveryErrorMsg}</span>
                </p>
              )}

              <CameraCapture
                key={captureAttempt}
                onCapture={(file) => setDeliveryPhotoFile(file)}
                label="Open the camera"
                roleHint="Doorstep delivery photograph"
              />
            </div>

            <div className="sticky bottom-0 border-t border-rule bg-paper-raised">
              <div className="mx-auto max-w-3xl w-full px-s sm:px-m py-s">
                <button
                  type="submit"
                  disabled={uploadingDelivery || !deliveryPhotoFile}
                  className="w-full h-14 rounded-m bg-decision text-decision-ink font-medium
                             whitespace-nowrap inline-flex items-center justify-center gap-2xs
                             transition-opacity duration-150 ease-out
                             hover:opacity-90 active:opacity-80
                             disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {uploadingDelivery && (
                    <Loader2
                      aria-hidden={true}
                      className="w-5 h-5 motion-safe:animate-spin"
                    />
                  )}
                  {uploadingDelivery
                    ? "Saving and marking delivered"
                    : "Confirm and mark delivered"}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
