"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Loader2,
  LogOut,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import CameraCapture from "@/components/CameraCapture";
import IngredientPicker, { DetectionMapping, Measurement } from "@/components/IngredientPicker";
import Logo from "@/components/Logo";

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
  const [statusBusyId, setStatusBusyId] = useState<string | null>(null);
  const [statusErrors, setStatusErrors] = useState<Record<string, string>>({});
  const [pendingArchive, setPendingArchive] = useState<MenuItem | null>(null);
  const [archiving, setArchiving] = useState(false);
  const [archiveError, setArchiveError] = useState<string | null>(null);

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
    router.push("/login");
  };

  // A refusal is shown on the order it belongs to. An alert() blocks the tab,
  // cannot be styled, and throws the message away the moment it is dismissed.
  const updateStatus = async (orderId: string, newStatus: string) => {
    setStatusErrors(({ [orderId]: _gone, ...rest }) => rest);
    setStatusBusyId(orderId);
    try {
      await apiFetch(`/restaurant/orders/${orderId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      await loadOrders();
    } catch (err: any) {
      setStatusErrors((prev) => ({
        ...prev,
        [orderId]: err?.message || "That status change was refused.",
      }));
    } finally {
      setStatusBusyId(null);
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

  const confirmArchive = async () => {
    if (!pendingArchive) return;
    setArchiving(true);
    setArchiveError(null);
    try {
      await apiFetch(`/restaurant/menu/${pendingArchive.id}`, { method: "DELETE" });
      setPendingArchive(null);
      await loadMenu();
    } catch (err: any) {
      setArchiveError(err?.message || "That dish could not be archived.");
    } finally {
      setArchiving(false);
    }
  };

  const unsupportedCount = menuItems.filter((i) => i.is_detection_unsupported).length;

  const STAGE_ACTION: Record<string, { next: string; label: string } | null> = {
    PLACED: { next: "RESTAURANT_ACCEPTED", label: "Accept the order" },
    RESTAURANT_ACCEPTED: { next: "PREPARING", label: "Start preparing" },
  };

  return (
    <div className="min-h-dvh bg-paper flex flex-col">
      <header className="bg-forest text-paper">
        <div className="mx-auto max-w-shell px-s sm:px-l py-s flex items-center justify-between gap-s">
          <span className="inline-flex items-center gap-2xs min-w-0">
            <Logo className="w-8 h-8 shrink-0" />
            <span className="min-w-0">
              <span className="block font-display text-xl truncate">
                {restaurantName}
              </span>
              <span className="block text-sm text-paper/70 truncate">
                Kitchen console
              </span>
            </span>
          </span>

          <div className="flex items-center gap-2xs shrink-0">
            {/* A kitchen can contest a fault attributed to it. The API always
                allowed it; for a long time there was no way to reach it. */}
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
          aria-label="Kitchen sections"
          className="mx-auto max-w-shell px-s sm:px-l flex gap-3xs"
        >
          {([
            { key: "orders", label: "Orders" },
            { key: "menu", label: "Menu" },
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
            </button>
          ))}
        </nav>
      </header>

      <main className="mx-auto max-w-shell w-full px-s sm:px-l py-l flex-1">
        {/* Orders */}
        {activeTab === "orders" && (
          <div>
            <div className="flex flex-wrap items-start justify-between gap-s">
              <div>
                <h1 className="font-display text-3xl text-ink">Orders</h1>
                <p className="mt-2xs text-ink-muted max-w-prose">
                  An order cannot leave until its packed photograph exists. That
                  photograph is the baseline every later claim on this order is
                  measured against.
                </p>
              </div>
              <button
                onClick={loadOrders}
                className="h-11 px-s rounded-m border border-forest text-forest font-medium
                           whitespace-nowrap transition-colors duration-150 ease-out
                           hover:bg-paper-sunken active:bg-paper-sunken"
              >
                Refresh
              </button>
            </div>

            {orders.length === 0 ? (
              <p className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                Nothing in the queue.
              </p>
            ) : (
              <ul className="mt-m space-y-m">
                {orders.map((o) => {
                  const action = STAGE_ACTION[o.status];
                  return (
                    <li
                      key={o.id}
                      className="rounded-l border border-rule bg-paper-raised p-m"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-s">
                        <div className="min-w-0">
                          <p className="figure-mono text-ink">{o.order_number}</p>
                          <p className="font-display text-2xl text-ink">
                            {o.status.replace(/_/g, " ").toLowerCase()}
                          </p>
                          <p className="text-sm text-ink-muted">
                            {o.customer_name},{" "}
                            {new Date(o.placed_at).toLocaleTimeString()}
                          </p>
                        </div>
                        <p className="figure-mono text-xl text-ink">
                          ₹{parseFloat(o.total_amount).toFixed(2)}
                        </p>
                      </div>

                      <ul className="mt-s flex flex-wrap gap-2xs">
                        {o.items.map((it) => (
                          <li
                            key={it.id}
                            className="px-2xs py-3xs rounded-s border border-rule text-ink-muted"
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

                      {statusErrors[o.id] && (
                        <p
                          role="alert"
                          className="mt-s rounded-m border border-outcome-danger p-s
                                     flex items-start gap-2xs text-outcome-danger"
                        >
                          <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                          <span className="break-words">{statusErrors[o.id]}</span>
                        </p>
                      )}

                      <div className="mt-m flex flex-wrap items-center gap-s">
                        {action && (
                          <button
                            onClick={() => updateStatus(o.id, action.next)}
                            disabled={statusBusyId === o.id}
                            className="h-12 px-m rounded-m bg-forest text-paper font-medium
                                       whitespace-nowrap inline-flex items-center gap-2xs
                                       transition-colors duration-150 ease-out
                                       hover:bg-forest-soft active:bg-forest-deep
                                       disabled:opacity-50 disabled:cursor-not-allowed"
                          >
                            {statusBusyId === o.id && (
                              <Loader2
                                aria-hidden={true}
                                className="w-4 h-4 motion-safe:animate-spin"
                              />
                            )}
                            {action.label}
                          </button>
                        )}

                        {o.status === "PREPARING" && (
                          <button
                            onClick={() => setSelectedOrderForDispatch(o)}
                            className="h-12 px-m rounded-m bg-decision text-decision-ink font-medium
                                       whitespace-nowrap inline-flex items-center gap-2xs
                                       transition-opacity duration-150 ease-out
                                       hover:opacity-90 active:opacity-80"
                          >
                            <Camera aria-hidden={true} className="w-5 h-5" />
                            Photograph it and send it out
                          </button>
                        )}

                        {o.status === "READY_FOR_DISPATCH" && (
                          <p className="inline-flex items-center gap-2xs text-ink-muted">
                            <CheckCircle2
                              aria-hidden={true}
                              className="w-5 h-5 text-outcome-ok"
                            />
                            Photographed and waiting for a courier
                          </p>
                        )}

                        {o.has_dispatch_evidence && o.dispatch_evidence_url && (
                          <a
                            href={o.dispatch_evidence_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-forest underline rounded-s whitespace-nowrap"
                          >
                            See the photograph
                          </a>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}

        {/* Menu */}
        {activeTab === "menu" && (
          <div>
            <div className="flex flex-wrap items-start justify-between gap-s">
              <div>
                <h1 className="font-display text-3xl text-ink">Menu</h1>
                <p className="mt-2xs text-ink-muted max-w-prose">
                  Price and availability, and the ingredients a detector should
                  expect to see in a photograph of each dish.
                </p>
              </div>
              <button
                onClick={openAddEditor}
                className="h-12 px-m rounded-m bg-forest text-paper font-medium
                           whitespace-nowrap inline-flex items-center gap-2xs
                           transition-colors duration-150 ease-out
                           hover:bg-forest-soft active:bg-forest-deep"
              >
                <Plus aria-hidden={true} className="w-5 h-5" />
                Add a dish
              </button>
            </div>

            {unsupportedCount > 0 && (
              <p className="mt-m rounded-m border border-outcome-warn p-s flex items-start gap-2xs text-ink">
                <AlertTriangle
                  aria-hidden={true}
                  className="w-5 h-5 shrink-0 text-outcome-warn"
                />
                <span>
                  <span className="figure-mono">{unsupportedCount}</span>{" "}
                  {unsupportedCount === 1 ? "dish has" : "dishes have"} no
                  ingredients configured, so a complaint about{" "}
                  {unsupportedCount === 1 ? "it" : "them"} has nothing to be
                  checked against.
                </span>
              </p>
            )}

            {showMenuEditor && (
              <section className="mt-m rounded-l border-2 border-forest bg-paper-raised p-m">
                <div className="flex items-start justify-between gap-s">
                  <h2 className="font-display text-2xl text-ink">
                    {editingItemId ? "Edit this dish" : "A new dish"}
                  </h2>
                  <button
                    onClick={closeEditor}
                    className="shrink-0 p-2xs rounded-m border border-rule
                               transition-colors duration-150 ease-out
                               hover:border-forest active:bg-paper-sunken"
                  >
                    <X aria-hidden={true} className="w-5 h-5" />
                    <span className="sr-only">Close the editor</span>
                  </button>
                </div>

                {menuError && (
                  <p
                    role="alert"
                    className="mt-s rounded-m border border-outcome-danger p-s
                               flex items-start gap-2xs text-outcome-danger"
                  >
                    <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                    <span className="break-words">{menuError}</span>
                  </p>
                )}

                <form onSubmit={handleSaveMenuItem} className="mt-m space-y-m">
                  <div className="grid gap-m sm:grid-cols-3">
                    <div>
                      <label htmlFor="dish-name" className="block font-medium text-ink mb-2xs">
                        Name
                      </label>
                      <input
                        id="dish-name"
                        type="text"
                        required
                        value={menuForm.name}
                        onChange={(e) => setMenuForm({ ...menuForm, name: e.target.value })}
                        className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m text-ink
                                   focus:outline-none focus-visible:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="dish-price" className="block font-medium text-ink mb-2xs">
                        Price
                      </label>
                      <input
                        id="dish-price"
                        type="number"
                        step="0.01"
                        min="0.01"
                        required
                        value={menuForm.price}
                        onChange={(e) => setMenuForm({ ...menuForm, price: e.target.value })}
                        className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m
                                   figure-mono text-ink
                                   focus:outline-none focus-visible:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="dish-category" className="block font-medium text-ink mb-2xs">
                        Category
                      </label>
                      <select
                        id="dish-category"
                        value={menuForm.category}
                        onChange={(e) => setMenuForm({ ...menuForm, category: e.target.value })}
                        className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m text-ink
                                   focus:outline-none focus-visible:outline-none"
                      >
                        {CATEGORIES.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div>
                    <label htmlFor="dish-description" className="block font-medium text-ink mb-2xs">
                      Description
                    </label>
                    <input
                      id="dish-description"
                      type="text"
                      value={menuForm.description}
                      onChange={(e) =>
                        setMenuForm({ ...menuForm, description: e.target.value })
                      }
                      className="w-full h-12 px-s bg-paper border border-ink-faint rounded-m text-ink
                                 focus:outline-none focus-visible:outline-none"
                    />
                  </div>

                  <div>
                    <span className="block font-medium text-ink mb-2xs">Photograph</span>
                    <div className="flex items-center gap-s">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={menuImagePreview || existingImageUrl || "/placeholder-food.jpg"}
                        alt=""
                        className="w-20 h-20 shrink-0 rounded-m border border-rule object-cover"
                      />
                      <div className="flex-1 min-w-0">
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          aria-label="Choose a photograph for this dish"
                          onChange={(e) => pickMenuImage(e.target.files?.[0] || null)}
                          className="block w-full text-ink-muted
                                     file:mr-s file:h-11 file:px-s file:rounded-m file:border-0
                                     file:bg-forest file:text-paper file:cursor-pointer"
                        />
                        <p className="mt-2xs text-sm text-ink-muted">
                          JPEG, PNG or WebP, up to 5MB.
                          {menuImageFile ? " Uploaded when you save." : ""}
                        </p>
                      </div>
                      {menuImageFile && (
                        <button
                          type="button"
                          onClick={() => pickMenuImage(null)}
                          className="shrink-0 h-11 px-s rounded-m border border-rule text-ink-muted
                                     whitespace-nowrap transition-colors duration-150 ease-out
                                     hover:border-forest active:bg-paper-sunken"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                  </div>

                  <label className="flex items-center gap-2xs text-ink cursor-pointer">
                    <input
                      type="checkbox"
                      checked={menuForm.is_available}
                      onChange={(e) =>
                        setMenuForm({ ...menuForm, is_available: e.target.checked })
                      }
                      className="w-5 h-5 accent-forest"
                    />
                    Available to order
                  </label>

                  <div className="pt-s border-t border-rule">
                    <IngredientPicker value={menuMappings} onChange={setMenuMappings} />
                  </div>

                  <div className="flex flex-col sm:flex-row gap-2xs">
                    <button
                      type="submit"
                      disabled={savingMenu}
                      className="flex-1 h-12 rounded-m bg-forest text-paper font-medium
                                 whitespace-nowrap inline-flex items-center justify-center gap-2xs
                                 transition-colors duration-150 ease-out
                                 hover:bg-forest-soft active:bg-forest-deep
                                 disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      {savingMenu && (
                        <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
                      )}
                      {savingMenu
                        ? "Saving"
                        : editingItemId
                        ? "Save the changes"
                        : "Add it to the menu"}
                    </button>
                    <button
                      type="button"
                      onClick={closeEditor}
                      className="h-12 px-m rounded-m border border-rule text-ink-muted whitespace-nowrap
                                 transition-colors duration-150 ease-out
                                 hover:border-forest active:bg-paper-sunken"
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              </section>
            )}

            {menuItems.length === 0 ? (
              <p className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                Nothing on the menu yet.
              </p>
            ) : (
              <ul className="mt-m grid gap-m md:grid-cols-2 xl:grid-cols-3">
                {menuItems.map((item) => (
                  <li
                    key={item.id}
                    className="rounded-l border border-rule bg-paper-raised p-m flex flex-col gap-s"
                  >
                    <div className="flex gap-s">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={item.image_url || "/placeholder-food.jpg"}
                        alt=""
                        className="w-20 h-20 shrink-0 rounded-m border border-rule object-cover"
                      />
                      <div className="min-w-0">
                        <h3 className="font-medium text-ink break-words">{item.name}</h3>
                        <p className="figure-mono text-ink">
                          ₹{parseFloat(item.price).toFixed(2)}
                        </p>
                        <p className="text-sm text-ink-muted">
                          {item.category}
                          {!item.is_available && ", unavailable"}
                        </p>
                      </div>
                    </div>

                    <div className="border-t border-rule pt-s flex-1">
                      {item.is_detection_unsupported ? (
                        <p className="flex items-start gap-2xs text-ink-muted">
                          <AlertTriangle
                            aria-hidden={true}
                            className="w-4 h-4 shrink-0 mt-1 text-outcome-warn"
                          />
                          <span>
                            No ingredients configured, so a complaint about this
                            dish cannot be checked.
                          </span>
                        </p>
                      ) : (
                        <ul className="flex flex-wrap gap-2xs">
                          {item.detection_mappings.map((m) => (
                            <li
                              key={m.id}
                              className={`px-2xs py-3xs rounded-s border text-sm ${
                                m.is_primary
                                  ? "border-forest bg-forest text-paper"
                                  : "border-rule text-ink-muted"
                              }`}
                            >
                              {m.expected_ingredient_or_class}
                              {m.measurement === "COUNTED" && m.min_expected_count > 1 && (
                                <span className="figure-mono"> ×{m.min_expected_count}</span>
                              )}
                              {m.measurement === "PRESENCE" && (
                                <span className="opacity-70"> present</span>
                              )}
                              {m.is_removable && (
                                <span className="opacity-70"> removable</span>
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>

                    <div className="border-t border-rule pt-s flex items-center gap-2xs">
                      <button
                        onClick={() => openEditEditor(item)}
                        className="h-11 px-s rounded-m border border-forest text-forest
                                   whitespace-nowrap inline-flex items-center gap-2xs
                                   transition-colors duration-150 ease-out
                                   hover:bg-paper-sunken active:bg-paper-sunken"
                      >
                        <Pencil aria-hidden={true} className="w-4 h-4" />
                        Edit
                      </button>
                      <button
                        onClick={() => {
                          setPendingArchive(item);
                          setArchiveError(null);
                        }}
                        className="h-11 px-s rounded-m border border-rule text-ink-muted
                                   whitespace-nowrap inline-flex items-center gap-2xs
                                   transition-colors duration-150 ease-out
                                   hover:border-outcome-danger active:bg-paper-sunken"
                      >
                        <Trash2 aria-hidden={true} className="w-4 h-4" />
                        Archive
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </main>

      {/* The packed photograph, before the order may leave. */}
      {selectedOrderForDispatch && (
        <div
          className="fixed inset-0 z-50 bg-paper flex flex-col"
          role="dialog"
          aria-modal="true"
          aria-labelledby="dispatch-title"
        >
          <header className="bg-forest text-paper shrink-0">
            <div className="mx-auto max-w-3xl w-full px-s sm:px-m py-s flex items-center justify-between gap-s">
              <div className="min-w-0">
                <h2 id="dispatch-title" className="font-display text-xl truncate">
                  Packed photograph
                </h2>
                <p className="figure-mono text-sm text-paper/70 truncate">
                  {selectedOrderForDispatch.order_number}
                </p>
              </div>
              <button
                onClick={() => {
                  setSelectedOrderForDispatch(null);
                  setDispatchPhotoFile(null);
                  setDispatchErrorMsg(null);
                }}
                className="shrink-0 p-2xs rounded-m transition-colors duration-150 ease-out
                           hover:bg-forest-deep active:bg-forest-deep"
              >
                <X aria-hidden={true} className="w-5 h-5" />
                <span className="sr-only">Cancel</span>
              </button>
            </div>
          </header>

          <form onSubmit={handleUploadDispatch} className="flex-1 overflow-y-auto">
            <div className="mx-auto max-w-3xl w-full px-s sm:px-m py-m space-y-s">
              <p className="text-ink-muted">
                Photograph the sealed package before it goes out. This is the
                first of the three photographs a later claim is weighed
                against, so it is what shows the condition it left you in.
              </p>

              {dispatchErrorMsg && (
                <p
                  role="alert"
                  className="rounded-m border border-outcome-danger p-s
                             flex items-start gap-2xs text-outcome-danger"
                >
                  <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                  <span className="break-words">{dispatchErrorMsg}</span>
                </p>
              )}

              <CameraCapture
                key={captureAttempt}
                onCapture={(file) => setDispatchPhotoFile(file)}
                label="Open the camera"
                roleHint="Packed order photograph"
              />
            </div>

            <div className="sticky bottom-0 border-t border-rule bg-paper-raised">
              <div className="mx-auto max-w-3xl w-full px-s sm:px-m py-s">
                <button
                  type="submit"
                  disabled={uploadingDispatch || !dispatchPhotoFile}
                  className="w-full h-14 rounded-m bg-decision text-decision-ink font-medium
                             whitespace-nowrap inline-flex items-center justify-center gap-2xs
                             transition-opacity duration-150 ease-out
                             hover:opacity-90 active:opacity-80
                             disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {uploadingDispatch && (
                    <Loader2 aria-hidden={true} className="w-5 h-5 motion-safe:animate-spin" />
                  )}
                  {uploadingDispatch
                    ? "Saving and releasing it"
                    : "Confirm and release for pickup"}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* Archiving a dish. */}
      {pendingArchive && (
        <div
          className="fixed inset-0 z-50 bg-forest-deep/70 flex items-end sm:items-center justify-center p-s"
          role="dialog"
          aria-modal="true"
          aria-labelledby="archive-title"
        >
          <div className="w-full max-w-md rounded-l border border-rule bg-paper p-m">
            <h2 id="archive-title" className="font-display text-2xl text-ink">
              Archive {pendingArchive.name}?
            </h2>
            <p className="mt-2xs text-ink-muted">
              It stops being orderable. Orders that already contain it keep
              their record, so nothing in the past changes.
            </p>

            {archiveError && (
              <p
                role="alert"
                className="mt-s rounded-m border border-outcome-danger p-s
                           flex items-start gap-2xs text-outcome-danger"
              >
                <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                <span className="break-words">{archiveError}</span>
              </p>
            )}

            <div className="mt-m flex flex-col sm:flex-row gap-2xs">
              <button
                onClick={confirmArchive}
                disabled={archiving}
                className="flex-1 h-12 rounded-m bg-forest text-paper font-medium
                           whitespace-nowrap inline-flex items-center justify-center gap-2xs
                           transition-colors duration-150 ease-out
                           hover:bg-forest-soft active:bg-forest-deep
                           disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {archiving && (
                  <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
                )}
                Archive it
              </button>
              <button
                onClick={() => setPendingArchive(null)}
                disabled={archiving}
                className="h-12 px-m rounded-m border border-rule text-ink-muted whitespace-nowrap
                           transition-colors duration-150 ease-out
                           hover:border-forest active:bg-paper-sunken
                           disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Keep it
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
