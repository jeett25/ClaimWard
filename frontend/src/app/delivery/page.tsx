"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  Bike, Package, Navigation, CheckCircle2, Clock, AlertCircle,
  Camera, LogOut, ArrowRight, MapPin
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import CameraCapture from "@/components/CameraCapture";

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

export default function DeliveryPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<"available" | "active" | "history">("available");
  const [availableOrders, setAvailableOrders] = useState<DeliveryOrder[]>([]);
  const [assignedOrders, setAssignedOrders] = useState<DeliveryOrder[]>([]);
  const [loading, setLoading] = useState(false);

  // Delivery Camera State
  const [orderForCompletion, setOrderForCompletion] = useState<DeliveryOrder | null>(null);
  const [deliveryPhotoFile, setDeliveryPhotoFile] = useState<File | null>(null);
  const [uploadingDelivery, setUploadingDelivery] = useState(false);
  const [deliveryErrorMsg, setDeliveryErrorMsg] = useState<string | null>(null);
  // Bumped when the server refuses a photo, remounting the camera so the
  // rejected shot cannot simply be resubmitted.
  const [captureAttempt, setCaptureAttempt] = useState(0);

  useEffect(() => {
    loadData();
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
    router.push("/");
  };

  const handleAcceptOrder = async (orderId: string) => {
    try {
      await apiFetch(`/delivery/orders/${orderId}/accept`, { method: "POST" });
      await loadData();
      setActiveTab("active");
    } catch (err: any) {
      alert(err.message || "Could not accept order (already claimed or unavailable).");
      await loadData();
    }
  };

  const handleUpdateStatus = async (orderId: string, newStatus: string) => {
    try {
      await apiFetch(`/delivery/orders/${orderId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      await loadData();
    } catch (err: any) {
      alert(err.message || "Failed to update delivery status.");
    }
  };

  const handleCompleteDelivery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!orderForCompletion || !deliveryPhotoFile) {
      setDeliveryErrorMsg("Mandatory delivery completion photograph required.");
      return;
    }

    setUploadingDelivery(true);
    setDeliveryErrorMsg(null);

    try {
      const formData = new FormData();
      formData.append("photo", deliveryPhotoFile);

      // Upload proof
      await apiFetch(`/delivery/orders/${orderForCompletion.id}/delivery-evidence`, {
        method: "POST",
        body: formData,
      });

      // Complete order
      await apiFetch(`/delivery/orders/${orderForCompletion.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "DELIVERED" }),
      });

      setDeliveryPhotoFile(null);
      setOrderForCompletion(null);
      await loadData();
      setActiveTab("history");
    } catch (err: any) {
      setDeliveryErrorMsg(err.message || "Failed to complete delivery.");
      setDeliveryPhotoFile(null);
      setCaptureAttempt((n) => n + 1);
    } finally {
      setUploadingDelivery(false);
    }
  };

  const currentActiveOrders = assignedOrders.filter((o) => o.status !== "DELIVERED" && o.status !== "CANCELLED");
  const completedOrders = assignedOrders.filter((o) => o.status === "DELIVERED");

  return (
    <div className="min-h-screen bg-cream-white flex flex-col">
      {/* Header */}
      <header className="bg-olive-dark text-cream-white sticky top-0 z-40 shadow-sm">
        <div className="max-w-md lg:max-w-5xl mx-auto px-3 sm:px-4 py-2.5 sm:py-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-olive-light flex items-center justify-center text-olive-dark font-bold shrink-0">
              <Bike className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <span className="font-extrabold text-sm tracking-tight block truncate">
                Delivery Rider Hub
              </span>
              <span className="text-[10px] block opacity-75 font-normal truncate">
                Active Partner Console
              </span>
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            <button
              onClick={loadData}
              className="text-[11px] sm:text-xs px-2.5 py-1.5 bg-olive-light/20 hover:bg-olive-light/30 rounded-lg text-cream-white transition"
            >
              Refresh
            </button>
            {/* A courier can contest a tamper flag attributed to them. */}
            <button
              onClick={() => router.push("/appeals")}
              className="text-[11px] sm:text-xs px-2.5 py-1.5 font-semibold rounded-lg hover:bg-olive-dark/80 transition"
            >
              Appeals
            </button>
            <button
              onClick={handleLogout}
              className="p-1.5 hover:bg-red-800/50 rounded-lg text-cream-white/80 hover:text-white transition"
              title="Sign Out"
              aria-label="Sign out"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      {/* Phone-first, because that is where the camera is -- but the column is
          no longer *locked* to phone width: on a laptop it widens and the order
          lists become a grid rather than a 448px ribbon down the middle. */}
      <main className="max-w-md lg:max-w-5xl mx-auto px-3 sm:px-4 py-4 flex-1 w-full space-y-4">
        {/* Navigation Tabs */}
        <div className="grid grid-cols-3 gap-1 bg-olive-sage/30 p-1 rounded-xl text-xs font-semibold">
          <button
            onClick={() => setActiveTab("available")}
            className={`py-2 rounded-lg transition ${
              activeTab === "available" ? "bg-olive-dark text-white shadow-sm" : "text-text-muted hover:text-text-primary"
            }`}
          >
            Available ({availableOrders.length})
          </button>
          <button
            onClick={() => setActiveTab("active")}
            className={`py-2 rounded-lg transition ${
              activeTab === "active" ? "bg-olive-dark text-white shadow-sm" : "text-text-muted hover:text-text-primary"
            }`}
          >
            Active ({currentActiveOrders.length})
          </button>
          <button
            onClick={() => setActiveTab("history")}
            className={`py-2 rounded-lg transition ${
              activeTab === "history" ? "bg-olive-dark text-white shadow-sm" : "text-text-muted hover:text-text-primary"
            }`}
          >
            Delivered ({completedOrders.length})
          </button>
        </div>

        {/* Completion Modal / Card. Width-capped: it holds a camera preview,
            which should not stretch across the full laptop layout. */}
        {orderForCompletion && (
          <div className="lg:max-w-xl bg-cream-ivory border-2 border-olive-dark rounded-2xl p-5 shadow-lg space-y-3">
            <div className="flex justify-between items-center pb-2 border-b border-olive-sage">
              <div className="flex items-center gap-2">
                <Camera className="w-5 h-5 text-olive-dark" />
                <h3 className="font-bold text-sm text-text-primary">
                  Delivery Proof: {orderForCompletion.order_number}
                </h3>
              </div>
              <button
                onClick={() => { setOrderForCompletion(null); setDeliveryPhotoFile(null); }}
                className="text-xs text-text-muted"
              >
                Cancel
              </button>
            </div>

            <p className="text-[11px] text-text-muted">
              Photograph package placed at customer doorstep before completing drop-off.
            </p>

            {deliveryErrorMsg && (
              <div className="p-2.5 bg-red-50 text-feedback-error rounded-lg text-xs font-medium">
                {deliveryErrorMsg}
              </div>
            )}

            <form onSubmit={handleCompleteDelivery} className="space-y-3">
              <CameraCapture
                key={captureAttempt}
                onCapture={(file) => setDeliveryPhotoFile(file)}
                label="Take Handover / Doorstep Photo"
                roleHint="Courier Delivery Proof"
              />

              <button
                type="submit"
                disabled={uploadingDelivery || !deliveryPhotoFile}
                className="w-full py-3 bg-feedback-success hover:bg-feedback-success/90 text-white font-bold rounded-xl text-xs transition shadow disabled:opacity-50 flex items-center justify-center gap-1.5"
              >
                {uploadingDelivery ? "Verifying Stored Proof..." : "Confirm Photo & Complete Delivery"}
              </button>
            </form>
          </div>
        )}

        {/* TAB 1: AVAILABLE ORDERS */}
        {activeTab === "available" && (
          <div className="space-y-3 lg:grid lg:grid-cols-2 lg:gap-3 lg:space-y-0 lg:items-start">
            {availableOrders.length === 0 ? (
              <div className="lg:col-span-2 bg-cream-ivory border border-olive-sage/60 rounded-xl p-8 text-center text-xs text-text-muted">
                No ready orders available for pickup right now.
              </div>
            ) : (
              availableOrders.map((o) => (
                <div
                  key={o.id}
                  className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-4 shadow-sm space-y-3"
                >
                  <div className="flex items-center justify-between pb-2 border-b border-olive-sage/40">
                    <span className="font-bold text-xs text-text-primary">{o.order_number}</span>
                    <span className="text-xs font-black text-olive-dark">₹{parseFloat(o.total_amount).toFixed(2)}</span>
                  </div>

                  <div className="space-y-1.5 text-xs">
                    <div className="flex items-start gap-1.5 text-text-primary">
                      <MapPin className="w-3.5 h-3.5 text-olive-dark shrink-0 mt-0.5" />
                      <div>
                        <div className="font-bold">{o.restaurant_name}</div>
                        <div className="text-[11px] text-text-muted">{o.restaurant_address}</div>
                      </div>
                    </div>
                    <div className="flex items-start gap-1.5 text-text-primary pt-1">
                      <Navigation className="w-3.5 h-3.5 text-olive-light shrink-0 mt-0.5" />
                      <div>
                        <div className="font-semibold text-text-muted">Drop Location:</div>
                        <div className="text-[11px]">{o.delivery_address}</div>
                      </div>
                    </div>
                  </div>

                  <div className="pt-2 border-t border-olive-sage/40 flex items-center justify-between">
                    <span className="text-[11px] text-text-muted">
                      {o.items.reduce((s, it) => s + it.quantity, 0)} items • Dispatch Photo Ready
                    </span>
                    <button
                      onClick={() => handleAcceptOrder(o.id)}
                      className="px-4 py-2 bg-olive-dark hover:bg-olive-dark/90 text-white text-xs font-bold rounded-xl shadow-sm transition"
                    >
                      Accept Delivery
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* TAB 2: ACTIVE DELIVERIES */}
        {activeTab === "active" && (
          <div className="space-y-3 lg:grid lg:grid-cols-2 lg:gap-3 lg:space-y-0 lg:items-start">
            {currentActiveOrders.length === 0 ? (
              <div className="lg:col-span-2 bg-cream-ivory border border-olive-sage/60 rounded-xl p-8 text-center text-xs text-text-muted">
                No active delivery assignments. Accept orders from Available tab!
              </div>
            ) : (
              currentActiveOrders.map((o) => (
                <div
                  key={o.id}
                  className="bg-cream-ivory border-2 border-olive-light rounded-2xl p-4 shadow-sm space-y-3"
                >
                  <div className="flex items-center justify-between pb-2 border-b border-olive-sage/40">
                    <div>
                      <span className="font-extrabold text-xs text-text-primary">{o.order_number}</span>
                      <span className="text-[10px] block font-semibold text-olive-dark">{o.restaurant_name}</span>
                    </div>
                    <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-olive-dark text-white">
                      {o.status.replace(/_/g, " ")}
                    </span>
                  </div>

                  <div className="space-y-1 text-xs">
                    <div className="text-text-muted">
                      <strong className="text-text-primary">Delivery Address:</strong> {o.delivery_address}
                    </div>
                    {o.special_instructions && (
                      <div className="text-[11px] text-text-muted/80 italic">
                        Note: {o.special_instructions}
                      </div>
                    )}
                  </div>

                  {/* Progressive Courier Actions */}
                  <div className="pt-2 border-t border-olive-sage/40">
                    {o.status === "ASSIGNED" && (
                      <button
                        onClick={() => handleUpdateStatus(o.id, "PICKED_UP")}
                        className="w-full py-2.5 bg-olive-dark hover:bg-olive-dark/95 text-white text-xs font-bold rounded-xl transition shadow"
                      >
                        Confirm Restaurant Pickup
                      </button>
                    )}

                    {o.status === "PICKED_UP" && (
                      <button
                        onClick={() => handleUpdateStatus(o.id, "OUT_FOR_DELIVERY")}
                        className="w-full py-2.5 bg-olive-dark hover:bg-olive-dark/95 text-white text-xs font-bold rounded-xl transition shadow"
                      >
                        Start Transit (Out for Delivery)
                      </button>
                    )}

                    {o.status === "OUT_FOR_DELIVERY" && (
                      <button
                        onClick={() => setOrderForCompletion(o)}
                        className="w-full py-2.5 bg-feedback-success hover:bg-feedback-success/90 text-white text-xs font-bold rounded-xl transition shadow flex items-center justify-center gap-1.5"
                      >
                        <Camera className="w-4 h-4" /> Take Doorstep Photo & Deliver
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* TAB 3: DELIVERED HISTORY */}
        {activeTab === "history" && (
          <div className="space-y-3 lg:grid lg:grid-cols-2 lg:gap-3 lg:space-y-0 lg:items-start">
            {completedOrders.length === 0 ? (
              <div className="lg:col-span-2 bg-cream-ivory border border-olive-sage/60 rounded-xl p-8 text-center text-xs text-text-muted">
                No completed deliveries yet.
              </div>
            ) : (
              completedOrders.map((o) => (
                <div
                  key={o.id}
                  className="bg-cream-ivory border border-olive-sage/70 rounded-xl p-3.5 text-xs flex items-center justify-between"
                >
                  <div>
                    <div className="font-bold text-text-primary">{o.order_number}</div>
                    <div className="text-[11px] text-text-muted">{o.restaurant_name} • Delivered</div>
                  </div>
                  <div className="flex items-center gap-1.5 text-feedback-success font-semibold">
                    <CheckCircle2 className="w-4 h-4" /> Delivered
                  </div>
                </div>
              ))
            )}
          </div>
        )}
      </main>
    </div>
  );
}
