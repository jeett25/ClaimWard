"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  ChefHat, UtensilsCrossed, PackageCheck, AlertCircle, CheckCircle2,
  Clock, Plus, Edit2, Trash2, Camera, LogOut, ArrowRight
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import CameraCapture from "@/components/CameraCapture";

interface MenuItem {
  id: string;
  name: string;
  description?: string;
  price: string;
  category: string;
  image_url?: string;
  is_available: boolean;
}

interface RestaurantOrder {
  id: string;
  order_number: string;
  status: string;
  subtotal: string;
  total_amount: string;
  delivery_address: string;
  special_instructions?: string;
  placed_at: string;
  customer_name: string;
  customer_phone?: string;
  has_dispatch_evidence: boolean;
  dispatch_evidence_url?: string;
  items: {
    id: string;
    item_name: string;
    item_price: string;
    quantity: number;
    subtotal: string;
  }[];
}

export default function RestaurantPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<"orders" | "menu">("orders");
  const [restaurantName, setRestaurantName] = useState("Restaurant Operations");
  const [orders, setOrders] = useState<RestaurantOrder[]>([]);
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);
  const [loading, setLoading] = useState(false);

  // Dispatch Camera State
  const [selectedOrderForDispatch, setSelectedOrderForDispatch] = useState<RestaurantOrder | null>(null);
  const [dispatchPhotoFile, setDispatchPhotoFile] = useState<File | null>(null);
  const [uploadingDispatch, setUploadingDispatch] = useState(false);
  const [dispatchErrorMsg, setDispatchErrorMsg] = useState<string | null>(null);

  // Menu Modal / Form
  const [showAddMenuModal, setShowAddMenuModal] = useState(false);
  const [menuForm, setMenuForm] = useState({
    name: "",
    description: "",
    price: "",
    category: "Mains",
    is_available: true,
  });

  useEffect(() => {
    loadInfo();
    loadOrders();
    loadMenu();
  }, []);

  const loadInfo = async () => {
    try {
      const rest = await apiFetch<{ name: string }>("/restaurant/me");
      setRestaurantName(rest.name);
    } catch (err) {
      console.error(err);
    }
  };

  const loadOrders = async () => {
    try {
      const data = await apiFetch<RestaurantOrder[]>("/restaurant/orders");
      setOrders(data);
    } catch (err) {
      console.error(err);
    }
  };

  const loadMenu = async () => {
    try {
      const data = await apiFetch<MenuItem[]>("/restaurant/menu");
      setMenuItems(data);
    } catch (err) {
      console.error(err);
    }
  };

  const handleLogout = async () => {
    await apiFetch("/auth/logout", { method: "POST" });
    if (typeof window !== "undefined") localStorage.clear();
    router.push("/");
  };

  const updateStatus = async (orderId: string, newStatus: string) => {
    try {
      await apiFetch(`/restaurant/orders/${orderId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      await loadOrders();
    } catch (err: any) {
      alert(err.message || "Failed to update status.");
    }
  };

  const handleUploadDispatch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOrderForDispatch || !dispatchPhotoFile) {
      setDispatchErrorMsg("Camera photograph is strictly required before dispatch.");
      return;
    }

    setUploadingDispatch(true);
    setDispatchErrorMsg(null);

    try {
      const formData = new FormData();
      formData.append("photo", dispatchPhotoFile);

      await apiFetch(`/restaurant/orders/${selectedOrderForDispatch.id}/dispatch-evidence`, {
        method: "POST",
        body: formData,
      });

      // Now mark READY_FOR_DISPATCH
      await apiFetch(`/restaurant/orders/${selectedOrderForDispatch.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "READY_FOR_DISPATCH" }),
      });

      setDispatchPhotoFile(null);
      setSelectedOrderForDispatch(null);
      await loadOrders();
    } catch (err: any) {
      setDispatchErrorMsg(err.message || "Dispatch upload failed.");
    } finally {
      setUploadingDispatch(false);
    }
  };

  const handleSaveMenuItem = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/restaurant/menu", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: menuForm.name,
          description: menuForm.description,
          price: parseFloat(menuForm.price),
          category: menuForm.category,
          is_available: menuForm.is_available,
        }),
      });
      setShowAddMenuModal(false);
      setMenuForm({ name: "", description: "", price: "", category: "Mains", is_available: true });
      await loadMenu();
    } catch (err: any) {
      alert(err.message || "Failed to add menu item.");
    }
  };

  const handleArchiveItem = async (itemId: string) => {
    if (!confirm("Are you sure you want to archive this menu item?")) return;
    try {
      await apiFetch(`/restaurant/menu/${itemId}`, { method: "DELETE" });
      await loadMenu();
    } catch (err: any) {
      alert(err.message || "Failed to archive item.");
    }
  };

  return (
    <div className="min-h-screen bg-cream-white flex flex-col">
      {/* Header */}
      <header className="bg-olive-dark text-cream-white sticky top-0 z-40 shadow-sm">
        <div className="max-w-6xl mx-auto px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-olive-light flex items-center justify-center text-olive-dark font-bold">
              <ChefHat className="w-5 h-5" />
            </div>
            <div>
              <span className="font-extrabold text-base tracking-tight">{restaurantName}</span>
              <span className="text-[10px] block opacity-75 font-normal">Kitchen Operations Console</span>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={() => setActiveTab("orders")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "orders" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Live Orders
            </button>
            <button
              onClick={() => setActiveTab("menu")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "menu" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Menu & Inventory
            </button>
            <button
              onClick={handleLogout}
              className="p-1.5 hover:bg-red-800/50 rounded-lg text-cream-white/80 hover:text-white transition"
              title="Sign Out"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      {/* Main Container */}
      <main className="max-w-6xl mx-auto px-4 py-6 flex-1 w-full">
        {/* TAB 1: LIVE ORDERS */}
        {activeTab === "orders" && (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-bold text-text-primary">Kitchen Order Dispatch</h2>
                <p className="text-xs text-text-muted">
                  Follow state lifecycle: Placed → Accepted → Preparing → Mandatory Camera Dispatch Photo → Ready
                </p>
              </div>
              <button
                onClick={loadOrders}
                className="px-3 py-1.5 bg-olive-sage/30 hover:bg-olive-sage/50 text-olive-dark text-xs font-semibold rounded-lg transition"
              >
                Refresh Queue
              </button>
            </div>

            {/* Mandatory Dispatch Modal / Card */}
            {selectedOrderForDispatch && (
              <div className="bg-cream-ivory border-2 border-olive-dark rounded-2xl p-6 shadow-lg space-y-4">
                <div className="flex items-center justify-between pb-3 border-b border-olive-sage">
                  <div className="flex items-center gap-2">
                    <Camera className="w-5 h-5 text-olive-dark" />
                    <div>
                      <h3 className="font-bold text-base text-text-primary">
                        Mandatory Dispatch Photograph: {selectedOrderForDispatch.order_number}
                      </h3>
                      <p className="text-[11px] text-text-muted">
                        Capture physical package seal before handing over to courier
                      </p>
                    </div>
                  </div>
                  <button
                    onClick={() => { setSelectedOrderForDispatch(null); setDispatchPhotoFile(null); }}
                    className="text-xs text-text-muted hover:text-text-primary"
                  >
                    Cancel
                  </button>
                </div>

                {dispatchErrorMsg && (
                  <div className="p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-xs font-medium flex items-center gap-2">
                    <AlertCircle className="w-4 h-4 shrink-0" />
                    <span>{dispatchErrorMsg}</span>
                  </div>
                )}

                <form onSubmit={handleUploadDispatch} className="space-y-4">
                  <CameraCapture
                    onCapture={(file) => setDispatchPhotoFile(file)}
                    label="Snap Live Packed Order Photograph"
                    roleHint="Restaurant Packaging Verification"
                  />

                  <button
                    type="submit"
                    disabled={uploadingDispatch || !dispatchPhotoFile}
                    className="w-full py-3 bg-olive-dark hover:bg-olive-dark/95 text-white font-bold rounded-xl text-xs transition shadow disabled:opacity-50 flex items-center justify-center gap-2"
                  >
                    {uploadingDispatch ? "Saving Proof & Authorizing Dispatch..." : "Confirm Photo & Mark Ready for Dispatch"}
                  </button>
                </form>
              </div>
            )}

            {/* Orders Feed */}
            {orders.length === 0 ? (
              <div className="bg-cream-ivory border border-olive-sage/60 rounded-2xl p-12 text-center text-text-muted text-sm">
                No orders in the fulfillment queue.
              </div>
            ) : (
              <div className="space-y-4">
                {orders.map((o) => (
                  <div
                    key={o.id}
                    className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-5 shadow-sm space-y-4"
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3 border-b border-olive-sage/50 gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-extrabold text-sm text-text-primary">{o.order_number}</span>
                          <span className="text-xs text-text-muted">• {o.customer_name}</span>
                        </div>
                        <span className="text-[11px] text-text-muted">
                          Received at {new Date(o.placed_at).toLocaleTimeString()}
                        </span>
                      </div>

                      <div className="flex items-center gap-3">
                        <span className="text-xs font-bold px-3 py-1 rounded-full bg-olive-dark/15 text-olive-dark">
                          {o.status.replace(/_/g, " ")}
                        </span>
                        <span className="text-sm font-extrabold text-olive-dark">
                          ₹{parseFloat(o.total_amount).toFixed(2)}
                        </span>
                      </div>
                    </div>

                    {/* Ordered Items */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                      {o.items.map((it) => (
                        <div key={it.id} className="bg-cream-white p-2 rounded-lg text-xs border border-olive-sage/40">
                          <div className="font-bold text-text-primary">{it.item_name}</div>
                          <div className="text-[11px] text-text-muted">
                            Quantity: <span className="font-bold text-olive-dark">{it.quantity}</span>
                          </div>
                        </div>
                      ))}
                    </div>

                    {/* Kitchen Controls */}
                    <div className="pt-2 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs">
                      <div className="text-[11px] text-text-muted">
                        {o.special_instructions ? `Note: "${o.special_instructions}"` : "No special instructions"}
                      </div>

                      <div className="flex items-center gap-2 w-full sm:w-auto">
                        {o.status === "PLACED" && (
                          <button
                            onClick={() => updateStatus(o.id, "RESTAURANT_ACCEPTED")}
                            className="px-4 py-2 bg-olive-dark text-white font-semibold rounded-lg text-xs hover:bg-olive-dark/90 transition shadow-sm w-full sm:w-auto"
                          >
                            Accept Order
                          </button>
                        )}

                        {o.status === "RESTAURANT_ACCEPTED" && (
                          <button
                            onClick={() => updateStatus(o.id, "PREPARING")}
                            className="px-4 py-2 bg-olive-dark text-white font-semibold rounded-lg text-xs hover:bg-olive-dark/90 transition shadow-sm w-full sm:w-auto"
                          >
                            Start Preparing
                          </button>
                        )}

                        {o.status === "PREPARING" && (
                          <button
                            onClick={() => setSelectedOrderForDispatch(o)}
                            className="px-4 py-2 bg-feedback-success text-white font-bold rounded-lg text-xs hover:bg-feedback-success/90 transition shadow-sm flex items-center gap-1.5 w-full sm:w-auto justify-center"
                          >
                            <Camera className="w-3.5 h-3.5" /> Mandatory Dispatch Photo & Ready
                          </button>
                        )}

                        {o.status === "READY_FOR_DISPATCH" && (
                          <span className="text-xs font-semibold text-olive-dark bg-olive-sage/30 px-3 py-1.5 rounded-lg flex items-center gap-1">
                            <CheckCircle2 className="w-3.5 h-3.5 text-feedback-success" /> Ready & Photo Verified
                          </span>
                        )}

                        {o.has_dispatch_evidence && o.dispatch_evidence_url && (
                          <a
                            href={o.dispatch_evidence_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-[11px] text-olive-dark hover:underline font-medium"
                          >
                            View Evidence
                          </a>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 2: MENU & INVENTORY MANAGEMENT */}
        {activeTab === "menu" && (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-bold text-text-primary">Menu Management</h2>
                <p className="text-xs text-text-muted">
                  Update dish pricing (INR), descriptions, availability, and ingredient mappings
                </p>
              </div>
              <button
                onClick={() => setShowAddMenuModal(true)}
                className="px-4 py-2 bg-olive-dark text-white text-xs font-bold rounded-xl transition shadow flex items-center gap-1.5"
              >
                <Plus className="w-4 h-4" /> Add Food Item
              </button>
            </div>

            {/* Add Item Modal */}
            {showAddMenuModal && (
              <div className="bg-cream-ivory border-2 border-olive-sage rounded-2xl p-5 shadow-sm space-y-3">
                <div className="flex justify-between items-center pb-2 border-b border-olive-sage/50">
                  <h3 className="font-bold text-sm text-text-primary">Add New Menu Dish</h3>
                  <button onClick={() => setShowAddMenuModal(false)} className="text-xs text-text-muted">
                    Cancel
                  </button>
                </div>
                <form onSubmit={handleSaveMenuItem} className="space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div>
                      <label className="block text-[11px] font-medium text-text-primary mb-1">Item Name</label>
                      <input
                        type="text"
                        required
                        value={menuForm.name}
                        onChange={(e) => setMenuForm({ ...menuForm, name: e.target.value })}
                        className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-text-primary mb-1">Price (₹ INR)</label>
                      <input
                        type="number"
                        step="0.01"
                        required
                        value={menuForm.price}
                        onChange={(e) => setMenuForm({ ...menuForm, price: e.target.value })}
                        className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-text-primary mb-1">Category</label>
                      <select
                        value={menuForm.category}
                        onChange={(e) => setMenuForm({ ...menuForm, category: e.target.value })}
                        className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg"
                      >
                        <option value="Starters">Starters</option>
                        <option value="Mains">Mains</option>
                        <option value="Thalis">Thalis</option>
                        <option value="Desserts">Desserts</option>
                        <option value="Sides">Sides</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-text-primary mb-1">Description</label>
                    <input
                      type="text"
                      value={menuForm.description}
                      onChange={(e) => setMenuForm({ ...menuForm, description: e.target.value })}
                      className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg"
                    />
                  </div>
                  <button
                    type="submit"
                    className="py-2 px-4 bg-olive-dark text-white text-xs font-bold rounded-lg shadow"
                  >
                    Save Dish to Menu
                  </button>
                </form>
              </div>
            )}

            {/* Menu Table / Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
              {menuItems.map((item) => (
                <div
                  key={item.id}
                  className="bg-cream-ivory border border-olive-sage/70 rounded-xl p-4 flex flex-col justify-between space-y-3"
                >
                  <div className="flex gap-3">
                    <div className="w-16 h-16 rounded-lg bg-olive-sage/30 overflow-hidden shrink-0">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={item.image_url || "/placeholder-food.jpg"}
                        alt={item.name}
                        className="w-full h-full object-cover"
                      />
                    </div>
                    <div className="flex-1 min-w-0">
                      <h4 className="font-bold text-xs text-text-primary truncate">{item.name}</h4>
                      <span className="text-[10px] text-olive-dark font-semibold px-2 py-0.5 bg-olive-sage/30 rounded-full inline-block mt-0.5">
                        {item.category}
                      </span>
                      <p className="text-[11px] text-text-muted mt-1 line-clamp-2">{item.description}</p>
                    </div>
                  </div>

                  <div className="pt-2 border-t border-olive-sage/40 flex items-center justify-between text-xs">
                    <span className="font-extrabold text-olive-dark">₹{parseFloat(item.price).toFixed(2)}</span>
                    <button
                      onClick={() => handleArchiveItem(item.id)}
                      className="p-1.5 text-feedback-error hover:bg-red-50 rounded-lg transition"
                      title="Archive Item"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
