"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  ChefHat, AlertCircle, CheckCircle2, Plus, Pencil, Trash2,
  Camera, LogOut, Star, AlertTriangle, X,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import CameraCapture from "@/components/CameraCapture";
import IngredientPicker, { DetectionMapping, Measurement } from "@/components/IngredientPicker";

interface DetectionMappingOut extends DetectionMapping {
  id: string;
  measurement: Measurement;
}

interface MenuItem {
  id: string;
  name: string;
  description?: string;
  price: string;
  category: string;
  image_url?: string;
  is_available: boolean;
  detection_mappings: DetectionMappingOut[];
  is_detection_unsupported: boolean;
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

const CATEGORIES = ["Starters", "Mains", "Thalis", "Desserts", "Sides", "Fast Food", "Pizza", "Pasta", "South Indian", "Chinese", "Sweets"];

const EMPTY_FORM = {
  name: "",
  description: "",
  price: "",
  category: "Mains",
  is_available: true,
};

export default function RestaurantPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<"orders" | "menu">("orders");
  const [restaurantName, setRestaurantName] = useState("Restaurant Operations");
  const [orders, setOrders] = useState<RestaurantOrder[]>([]);
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);

  // Dispatch camera
  const [selectedOrderForDispatch, setSelectedOrderForDispatch] = useState<RestaurantOrder | null>(null);
  const [dispatchPhotoFile, setDispatchPhotoFile] = useState<File | null>(null);
  const [uploadingDispatch, setUploadingDispatch] = useState(false);
  const [dispatchErrorMsg, setDispatchErrorMsg] = useState<string | null>(null);
  // Bumped when the server refuses a photo, which remounts the camera so the
  // rejected shot is cleared and the same one cannot simply be resubmitted.
  const [captureAttempt, setCaptureAttempt] = useState(0);

  // Menu editor
  const [showMenuEditor, setShowMenuEditor] = useState(false);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [menuForm, setMenuForm] = useState(EMPTY_FORM);
  const [menuMappings, setMenuMappings] = useState<DetectionMapping[]>([]);
  const [savingMenu, setSavingMenu] = useState(false);
  const [menuError, setMenuError] = useState<string | null>(null);
  // Dish photograph. The file is held until the dish itself is saved, because
  // a new dish has no id to upload against until the server has created it.
  const [menuImageFile, setMenuImageFile] = useState<File | null>(null);
  const [menuImagePreview, setMenuImagePreview] = useState<string | null>(null);
  const [existingImageUrl, setExistingImageUrl] = useState<string | null>(null);

  // Revoke the object URL when the preview changes or the page unmounts,
  // otherwise every pick leaks a blob for the lifetime of the tab.
  useEffect(() => {
    if (!menuImagePreview) return;
    return () => URL.revokeObjectURL(menuImagePreview);
  }, [menuImagePreview]);

  const pickMenuImage = (file: File | null) => {
    setMenuImageFile(file);
    setMenuImagePreview(file ? URL.createObjectURL(file) : null);
  };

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
      setOrders(await apiFetch<RestaurantOrder[]>("/restaurant/orders"));
    } catch (err) {
      console.error(err);
    }
  };

  const loadMenu = async () => {
    try {
      setMenuItems(await apiFetch<MenuItem[]>("/restaurant/menu"));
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
      // The photo was refused, so force a fresh capture rather than letting
      // the same rejected image be sent again.
      setDispatchPhotoFile(null);
      setCaptureAttempt((n) => n + 1);
    } finally {
      setUploadingDispatch(false);
    }
  };

  // ---- Menu editor ----

  const openAddEditor = () => {
    setEditingItemId(null);
    setMenuForm(EMPTY_FORM);
    setMenuMappings([]);
    setMenuError(null);
    pickMenuImage(null);
    setExistingImageUrl(null);
    setShowMenuEditor(true);
  };

  const openEditEditor = (item: MenuItem) => {
    setEditingItemId(item.id);
    setMenuForm({
      name: item.name,
      description: item.description || "",
      price: String(parseFloat(item.price)),
      category: item.category,
      is_available: item.is_available,
    });
    setMenuMappings(
      item.detection_mappings.map((m) => ({
        expected_ingredient_or_class: m.expected_ingredient_or_class,
        min_expected_count: m.min_expected_count,
        measurement: m.measurement,
        is_primary: m.is_primary,
        is_removable: m.is_removable,
      }))
    );
    setMenuError(null);
    pickMenuImage(null);
    setExistingImageUrl(item.image_url || null);
    setShowMenuEditor(true);
  };

  const closeEditor = () => {
    setShowMenuEditor(false);
    setEditingItemId(null);
    setMenuError(null);
    pickMenuImage(null);
    setExistingImageUrl(null);
  };

  const handleSaveMenuItem = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingMenu(true);
    setMenuError(null);

    const payload = {
      name: menuForm.name,
      description: menuForm.description,
      price: parseFloat(menuForm.price),
      category: menuForm.category,
      is_available: menuForm.is_available,
      detection_mappings: menuMappings,
    };

    try {
      const saved = await apiFetch<MenuItem>(
        editingItemId ? `/restaurant/menu/${editingItemId}` : "/restaurant/menu",
        {
          method: editingItemId ? "PUT" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      );

      // The photograph goes up second: a new dish has no id until it exists.
      // A failure here must not look like the dish failed to save, so it is
      // reported separately and the dish is left in place.
      if (menuImageFile) {
        const imageData = new FormData();
        imageData.append("photo", menuImageFile);
        try {
          await apiFetch(`/restaurant/menu/${saved.id}/image`, {
            method: "POST",
            body: imageData,
          });
        } catch (imageErr: any) {
          await loadMenu();
          setMenuError(
            `The dish was saved, but its photo was not: ${imageErr.message || "upload failed"}`
          );
          pickMenuImage(null);
          return;
        }
      }

      closeEditor();
      await loadMenu();
    } catch (err: any) {
      setMenuError(err.message || "Could not save the dish.");
    } finally {
      setSavingMenu(false);
    }
  };

  const handleArchiveItem = async (item: MenuItem) => {
    if (!confirm(`Archive "${item.name}"? It will no longer be orderable.`)) return;
    try {
      await apiFetch(`/restaurant/menu/${item.id}`, { method: "DELETE" });
      await loadMenu();
    } catch (err: any) {
      alert(err.message || "Failed to archive item.");
    }
  };

  const unsupportedCount = menuItems.filter((i) => i.is_detection_unsupported).length;

  return (
    <div className="min-h-screen bg-cream-white flex flex-col">
      {/* Header */}
      <header className="bg-olive-dark text-cream-white sticky top-0 z-40 shadow-sm">
        <div className="max-w-6xl mx-auto px-3 sm:px-4 py-2.5 sm:py-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-olive-light flex items-center justify-center text-olive-dark shrink-0">
              <ChefHat className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <span className="font-extrabold text-sm sm:text-base tracking-tight block truncate">
                {restaurantName}
              </span>
              <span className="text-[10px] block opacity-75 font-normal truncate">
                Kitchen Operations Console
              </span>
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-3 shrink-0">
            <button
              onClick={() => setActiveTab("orders")}
              className={`px-2.5 sm:px-3 py-1.5 text-[11px] sm:text-xs font-semibold rounded-lg transition ${
                activeTab === "orders" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Orders
            </button>
            <button
              onClick={() => setActiveTab("menu")}
              className={`px-2.5 sm:px-3 py-1.5 text-[11px] sm:text-xs font-semibold rounded-lg transition ${
                activeTab === "menu" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Menu
            </button>
            {/* A kitchen can contest a fault attributed to it -- the API has
                always allowed this; until now there was no way to reach it. */}
            <button
              onClick={() => router.push("/appeals")}
              className="px-2.5 sm:px-3 py-1.5 text-[11px] sm:text-xs font-semibold rounded-lg hover:bg-olive-dark/80 transition"
            >
              Appeals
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

      <main className="max-w-6xl mx-auto px-3 sm:px-4 py-4 sm:py-6 flex-1 w-full">
        {/* ---------------- ORDERS ---------------- */}
        {activeTab === "orders" && (
          <div className="space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div>
                <h2 className="text-lg sm:text-xl font-bold text-text-primary">Kitchen Order Dispatch</h2>
                <p className="text-[11px] sm:text-xs text-text-muted">
                  Placed → Accepted → Preparing → Mandatory camera photo → Ready
                </p>
              </div>
              <button
                onClick={loadOrders}
                className="px-3 py-1.5 bg-olive-sage/30 hover:bg-olive-sage/50 text-olive-dark text-xs font-semibold rounded-lg transition self-start sm:self-auto"
              >
                Refresh Queue
              </button>
            </div>

            {selectedOrderForDispatch && (
              <div className="bg-cream-ivory border-2 border-olive-dark rounded-2xl p-4 sm:p-6 shadow-lg space-y-4">
                <div className="flex items-start justify-between gap-3 pb-3 border-b border-olive-sage">
                  <div className="flex items-start gap-2 min-w-0">
                    <Camera className="w-5 h-5 text-olive-dark shrink-0 mt-0.5" />
                    <div className="min-w-0">
                      <h3 className="font-bold text-sm sm:text-base text-text-primary break-words">
                        Dispatch Photograph: {selectedOrderForDispatch.order_number}
                      </h3>
                      <p className="text-[11px] text-text-muted">
                        Capture the sealed package before handing it to the courier
                      </p>
                    </div>
                  </div>
                  <button
                    onClick={() => {
                      setSelectedOrderForDispatch(null);
                      setDispatchPhotoFile(null);
                      setDispatchErrorMsg(null);
                    }}
                    className="text-xs text-text-muted hover:text-text-primary shrink-0"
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
                    key={captureAttempt}
                    onCapture={(file) => setDispatchPhotoFile(file)}
                    label="Snap Live Packed Order Photograph"
                    roleHint="Restaurant Packaging Verification"
                  />
                  <button
                    type="submit"
                    disabled={uploadingDispatch || !dispatchPhotoFile}
                    className="w-full py-3 bg-olive-dark hover:bg-olive-dark/95 text-white font-bold rounded-xl text-xs transition shadow disabled:opacity-50"
                  >
                    {uploadingDispatch ? "Saving Proof & Authorizing Dispatch…" : "Confirm Photo & Mark Ready for Dispatch"}
                  </button>
                </form>
              </div>
            )}

            {orders.length === 0 ? (
              <div className="bg-cream-ivory border border-olive-sage/60 rounded-2xl p-10 sm:p-12 text-center text-text-muted text-sm">
                No orders in the fulfillment queue.
              </div>
            ) : (
              <div className="space-y-4">
                {orders.map((o) => (
                  <div key={o.id} className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-4 sm:p-5 shadow-sm space-y-4">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3 border-b border-olive-sage/50 gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                          <span className="font-extrabold text-sm text-text-primary">{o.order_number}</span>
                          <span className="text-xs text-text-muted truncate">• {o.customer_name}</span>
                        </div>
                        <span className="text-[11px] text-text-muted">
                          Received at {new Date(o.placed_at).toLocaleTimeString()}
                        </span>
                      </div>
                      <div className="flex items-center gap-3 shrink-0">
                        <span className="text-[11px] sm:text-xs font-bold px-2.5 py-1 rounded-full bg-olive-dark/15 text-olive-dark">
                          {o.status.replace(/_/g, " ")}
                        </span>
                        <span className="text-sm font-extrabold text-olive-dark">
                          ₹{parseFloat(o.total_amount).toFixed(2)}
                        </span>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                      {o.items.map((it) => (
                        <div key={it.id} className="bg-cream-white p-2 rounded-lg text-xs border border-olive-sage/40">
                          <div className="font-bold text-text-primary truncate">{it.item_name}</div>
                          <div className="text-[11px] text-text-muted">
                            Quantity: <span className="font-bold text-olive-dark">{it.quantity}</span>
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="pt-2 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                      <div className="text-[11px] text-text-muted min-w-0 break-words">
                        {o.special_instructions ? `Note: "${o.special_instructions}"` : "No special instructions"}
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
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
                            <Camera className="w-3.5 h-3.5" /> Dispatch Photo & Ready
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

        {/* ---------------- MENU ---------------- */}
        {activeTab === "menu" && (
          <div className="space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-lg sm:text-xl font-bold text-text-primary">Menu & Ingredients</h2>
                <p className="text-[11px] sm:text-xs text-text-muted">
                  Pricing, availability, and the ingredients the AI expects to see in a photo
                </p>
              </div>
              <button
                onClick={openAddEditor}
                className="px-4 py-2 bg-olive-dark text-white text-xs font-bold rounded-xl transition shadow flex items-center gap-1.5 self-start sm:self-auto"
              >
                <Plus className="w-4 h-4" /> Add Dish
              </button>
            </div>

            {unsupportedCount > 0 && (
              <div className="p-3 bg-amber-50 border border-amber-300/60 text-amber-800 rounded-xl text-[11px] sm:text-xs flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>
                  <strong>{unsupportedCount}</strong>{" "}
                  {unsupportedCount === 1 ? "dish has" : "dishes have"} no ingredients
                  configured. Complaints about {unsupportedCount === 1 ? "it" : "them"} cannot
                  be checked against the customer&apos;s photo.
                </span>
              </div>
            )}

            {/* Editor */}
            {showMenuEditor && (
              <div className="bg-cream-ivory border-2 border-olive-dark/50 rounded-2xl p-4 sm:p-5 shadow-md space-y-4">
                <div className="flex justify-between items-center pb-2 border-b border-olive-sage/50">
                  <h3 className="font-bold text-sm text-text-primary">
                    {editingItemId ? "Edit Dish" : "Add New Dish"}
                  </h3>
                  <button onClick={closeEditor} className="p-1 text-text-muted hover:text-text-primary" aria-label="Close">
                    <X className="w-4 h-4" />
                  </button>
                </div>

                {menuError && (
                  <div className="p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-[11px] font-medium flex items-start gap-2">
                    <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                    <span>{menuError}</span>
                  </div>
                )}

                <form onSubmit={handleSaveMenuItem} className="space-y-4">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div className="sm:col-span-1">
                      <label className="block text-[11px] font-medium text-text-primary mb-1">Dish Name</label>
                      <input
                        type="text"
                        required
                        value={menuForm.name}
                        onChange={(e) => setMenuForm({ ...menuForm, name: e.target.value })}
                        className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg focus:outline-none focus:ring-2 focus:ring-olive-light"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-text-primary mb-1">Price (₹)</label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        required
                        value={menuForm.price}
                        onChange={(e) => setMenuForm({ ...menuForm, price: e.target.value })}
                        className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg focus:outline-none focus:ring-2 focus:ring-olive-light"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-text-primary mb-1">Category</label>
                      <select
                        value={menuForm.category}
                        onChange={(e) => setMenuForm({ ...menuForm, category: e.target.value })}
                        className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg focus:outline-none focus:ring-2 focus:ring-olive-light"
                      >
                        {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="block text-[11px] font-medium text-text-primary mb-1">Description</label>
                    <input
                      type="text"
                      value={menuForm.description}
                      onChange={(e) => setMenuForm({ ...menuForm, description: e.target.value })}
                      className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg focus:outline-none focus:ring-2 focus:ring-olive-light"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-medium text-text-primary mb-1">
                      Dish Photo
                    </label>
                    <div className="flex items-center gap-3">
                      <div className="w-16 h-16 rounded-lg overflow-hidden bg-olive-sage/30 shrink-0 border border-olive-sage/60">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={menuImagePreview || existingImageUrl || "/placeholder-food.jpg"}
                          alt="Dish preview"
                          className="w-full h-full object-cover"
                        />
                      </div>
                      <div className="flex-1 min-w-0">
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          onChange={(e) => pickMenuImage(e.target.files?.[0] || null)}
                          className="block w-full text-[11px] text-text-muted file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-[11px] file:font-semibold file:bg-olive-dark file:text-white hover:file:bg-olive-dark/90 file:cursor-pointer"
                        />
                        <p className="text-[10px] text-text-muted mt-1">
                          JPEG, PNG or WEBP, up to 5 MB.
                          {menuImageFile ? " Uploaded when you save the dish." : ""}
                        </p>
                      </div>
                      {menuImageFile && (
                        <button
                          type="button"
                          onClick={() => pickMenuImage(null)}
                          className="text-[11px] text-text-muted hover:text-feedback-error shrink-0"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                  </div>

                  <label className="flex items-center gap-2 text-[11px] text-text-primary cursor-pointer">
                    <input
                      type="checkbox"
                      checked={menuForm.is_available}
                      onChange={(e) => setMenuForm({ ...menuForm, is_available: e.target.checked })}
                      className="accent-olive-dark"
                    />
                    Available to order
                  </label>

                  <div className="pt-3 border-t border-olive-sage/50">
                    <IngredientPicker value={menuMappings} onChange={setMenuMappings} />
                  </div>

                  <div className="flex flex-col sm:flex-row gap-2 pt-1">
                    <button
                      type="submit"
                      disabled={savingMenu}
                      className="flex-1 py-2.5 px-4 bg-olive-dark text-white text-xs font-bold rounded-xl shadow hover:bg-olive-dark/95 transition disabled:opacity-50"
                    >
                      {savingMenu ? "Saving…" : editingItemId ? "Save Changes" : "Add Dish to Menu"}
                    </button>
                    <button
                      type="button"
                      onClick={closeEditor}
                      className="px-4 py-2.5 text-xs text-text-muted bg-olive-sage/30 hover:bg-olive-sage/50 rounded-xl transition"
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              </div>
            )}

            {/* Menu grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {menuItems.map((item) => (
                <div
                  key={item.id}
                  className="bg-cream-ivory border border-olive-sage/70 rounded-xl p-4 flex flex-col gap-3"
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
                      <h4 className="font-bold text-xs text-text-primary break-words">{item.name}</h4>
                      <div className="flex flex-wrap items-center gap-1 mt-1">
                        <span className="text-[10px] text-olive-dark font-semibold px-2 py-0.5 bg-olive-sage/30 rounded-full">
                          {item.category}
                        </span>
                        {!item.is_available && (
                          <span className="text-[10px] text-text-muted font-semibold px-2 py-0.5 bg-olive-sage/20 rounded-full">
                            Unavailable
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-text-muted mt-1 line-clamp-2">{item.description}</p>
                    </div>
                  </div>

                  {/* Ingredients */}
                  <div className="border-t border-olive-sage/40 pt-2.5">
                    {item.is_detection_unsupported ? (
                      <div className="flex items-start gap-1.5 text-[10px] text-amber-800 bg-amber-50 border border-amber-300/50 rounded-lg p-1.5">
                        <AlertTriangle className="w-3 h-3 shrink-0 mt-0.5" />
                        <span>No ingredients configured — complaints cannot be verified.</span>
                      </div>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {item.detection_mappings.map((m) => (
                          <span
                            key={m.id}
                            title={
                              [
                                m.is_primary ? "Main item of this dish" : null,
                                m.measurement === "PRESENCE"
                                  ? "Checked for presence only"
                                  : `Expects ${m.min_expected_count} per serving`,
                                m.is_removable ? "Customer may leave this out" : null,
                              ]
                                .filter(Boolean)
                                .join(" · ")
                            }
                            className={`inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded-md border ${
                              m.is_primary
                                ? "bg-olive-dark text-white border-olive-dark font-semibold"
                                : "bg-cream-white text-text-muted border-olive-sage/70"
                            }`}
                          >
                            {m.is_primary && <Star className="w-2.5 h-2.5 fill-current" />}
                            {m.expected_ingredient_or_class}
                            {m.measurement === "COUNTED" && m.min_expected_count > 1 && (
                              <span className="opacity-70">×{m.min_expected_count}</span>
                            )}
                            {m.measurement === "PRESENCE" && (
                              <span className="opacity-60 italic">present</span>
                            )}
                            {m.is_removable && (
                              <span className="opacity-70" title="Removable">⊘</span>
                            )}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="pt-2 border-t border-olive-sage/40 flex items-center justify-between gap-2">
                    <span className="font-extrabold text-olive-dark text-sm">
                      ₹{parseFloat(item.price).toFixed(2)}
                    </span>
                    <div className="flex items-center gap-1">
                      <button
                        onClick={() => openEditEditor(item)}
                        className="p-1.5 text-olive-dark hover:bg-olive-sage/30 rounded-lg transition"
                        title="Edit dish and ingredients"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                      <button
                        onClick={() => handleArchiveItem(item)}
                        className="p-1.5 text-feedback-error hover:bg-red-50 rounded-lg transition"
                        title="Archive dish"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            {menuItems.length === 0 && (
              <div className="bg-cream-ivory border border-olive-sage/60 rounded-2xl p-12 text-center text-text-muted text-sm">
                No dishes on the menu yet.
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
