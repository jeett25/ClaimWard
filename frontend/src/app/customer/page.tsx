"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  ShoppingBag, Utensils, Clock, CheckCircle2, AlertCircle, FileText,
  Search, Plus, Minus, ArrowRight, ShieldCheck, LogOut, Camera, Upload, AlertTriangle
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

interface Restaurant {
  id: string;
  name: string;
  description?: string;
  cuisine_type: string;
  address: string;
  rating: string;
  image_url?: string;
  menu_items?: MenuItem[];
}

interface OrderItem {
  id: string;
  menu_item_id: string;
  item_name: string;
  item_price: string;
  quantity: number;
  subtotal: string;
}

interface Order {
  id: string;
  order_number: string;
  restaurant_id: string;
  restaurant_name: string;
  status: string;
  subtotal: string;
  delivery_fee: string;
  total_amount: string;
  delivery_address: string;
  placed_at: string;
  items: OrderItem[];
  can_complain: boolean;
}

interface Complaint {
  id: string;
  complaint_number: string;
  order_id: string;
  order_number: string;
  category: string;
  affected_item_name?: string;
  description: string;
  status: string;
  created_at: string;
  refund_amount: string;
  latest_decision?: {
    decision: string;
    explanation: string;
  };
}

const COMPLAINT_CATEGORIES = [
  { value: "MISSING_FOOD_ITEM", label: "Missing food item", hint: "Take a clear overhead photo of the unpacked meal." },
  { value: "INCORRECT_FOOD_ITEM", label: "Incorrect food item or ingredient", hint: "Photograph the dish showing the unexpected item or topping." },
  { value: "QUANTITY_SHORTAGE", label: "Quantity shortage", hint: "Capture the entire meal container showing the deficit." },
  { value: "FOOD_SPILLAGE", label: "Food spillage or leakage", hint: "Photograph the spilled food, container, and packaging bag." },
  { value: "FOREIGN_OBJECT", label: "Foreign object or insect", hint: "Take a close-up photo clearly focusing on the foreign object." },
  { value: "DAMAGED_PACKAGING", label: "Damaged or tampered packaging", hint: "Photograph outer seals, torn packaging, or package tampering." },
];

export default function CustomerPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<"restaurants" | "orders" | "complaints">("restaurants");
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [selectedRestaurant, setSelectedRestaurant] = useState<Restaurant | null>(null);
  const [cart, setCart] = useState<{ [itemId: string]: { item: MenuItem; quantity: number } }>({});
  const [orders, setOrders] = useState<Order[]>([]);
  const [complaints, setComplaints] = useState<Complaint[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedCuisine, setSelectedCuisine] = useState<string>("All");

  // Complaint Form State
  const [selectedOrderForComplaint, setSelectedOrderForComplaint] = useState<Order | null>(null);
  const [complaintCategory, setComplaintCategory] = useState(COMPLAINT_CATEGORIES[0].value);
  const [affectedItemId, setAffectedItemId] = useState<string>("");
  const [complaintDesc, setComplaintDesc] = useState("");
  const [complaintPhotoFile, setComplaintPhotoFile] = useState<File | null>(null);
  const [submittingComplaint, setSubmittingComplaint] = useState(false);
  const [complaintSuccessMsg, setComplaintSuccessMsg] = useState<string | null>(null);
  const [complaintErrorMsg, setComplaintErrorMsg] = useState<string | null>(null);

  // Address & Checkout
  const [deliveryAddress, setDeliveryAddress] = useState("Flat 402, Sunshine Heights, Bandra West, Mumbai");
  const [placingOrder, setPlacingOrder] = useState(false);

  useEffect(() => {
    loadRestaurants();
    loadOrders();
    loadComplaints();
  }, []);

  const loadRestaurants = async () => {
    try {
      const data = await apiFetch<Restaurant[]>("/customer/restaurants");
      setRestaurants(data);
    } catch (err) {
      console.error(err);
    }
  };

  const loadRestaurantDetail = async (id: string) => {
    try {
      const data = await apiFetch<Restaurant>(`/customer/restaurants/${id}`);
      setSelectedRestaurant(data);
    } catch (err) {
      console.error(err);
    }
  };

  const loadOrders = async () => {
    try {
      const data = await apiFetch<Order[]>("/customer/orders");
      setOrders(data);
    } catch (err) {
      console.error(err);
    }
  };

  const loadComplaints = async () => {
    try {
      const data = await apiFetch<Complaint[]>("/customer/complaints");
      setComplaints(data);
    } catch (err) {
      console.error(err);
    }
  };

  const handleLogout = async () => {
    await apiFetch("/auth/logout", { method: "POST" });
    if (typeof window !== "undefined") {
      localStorage.clear();
    }
    router.push("/");
  };

  const addToCart = (item: MenuItem, rest: Restaurant) => {
    if (selectedRestaurant && selectedRestaurant.id !== rest.id && Object.keys(cart).length > 0) {
      if (!confirm("Your cart contains items from another restaurant. Discard previous cart?")) {
        return;
      }
      setCart({});
    }
    setSelectedRestaurant(rest);
    setCart((prev) => {
      const currentQty = prev[item.id]?.quantity || 0;
      return {
        ...prev,
        [item.id]: { item, quantity: currentQty + 1 },
      };
    });
  };

  const updateCartQty = (itemId: string, delta: number) => {
    setCart((prev) => {
      const current = prev[itemId];
      if (!current) return prev;
      const newQty = current.quantity + delta;
      if (newQty <= 0) {
        const copy = { ...prev };
        delete copy[itemId];
        return copy;
      }
      return { ...prev, [itemId]: { ...current, quantity: newQty } };
    });
  };

  const cartSubtotal = Object.values(cart).reduce(
    (sum, line) => sum + parseFloat(line.item.price) * line.quantity,
    0
  );
  const cartDeliveryFee = cartSubtotal > 0 ? (cartSubtotal < 300 ? 30 : 0) : 0;
  const cartTotal = cartSubtotal + cartDeliveryFee;

  const handlePlaceOrder = async () => {
    if (!selectedRestaurant || Object.keys(cart).length === 0) return;
    setPlacingOrder(true);
    try {
      const itemsPayload = Object.entries(cart).map(([menu_item_id, entry]) => ({
        menu_item_id,
        quantity: entry.quantity,
      }));

      await apiFetch("/customer/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          restaurant_id: selectedRestaurant.id,
          items: itemsPayload,
          delivery_address: deliveryAddress,
          special_instructions: "Please ring the bell twice.",
        }),
      });

      setCart({});
      await loadOrders();
      setActiveTab("orders");
    } catch (err: any) {
      alert(err.message || "Could not place order.");
    } finally {
      setPlacingOrder(false);
    }
  };

  const handleSubmitComplaint = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOrderForComplaint) return;
    if (!complaintPhotoFile) {
      setComplaintErrorMsg("Photograph evidence is mandatory for complaint submission.");
      return;
    }

    setSubmittingComplaint(true);
    setComplaintErrorMsg(null);
    setComplaintSuccessMsg(null);

    try {
      const formData = new FormData();
      formData.append("order_id", selectedOrderForComplaint.id);
      formData.append("category", complaintCategory);
      formData.append("description", complaintDesc);
      if (affectedItemId) {
        formData.append("affected_order_item_id", affectedItemId);
      }
      formData.append("photo", complaintPhotoFile);

      await apiFetch("/customer/complaints", {
        method: "POST",
        body: formData,
      });

      setComplaintSuccessMsg("Complaint filed successfully. AI verification has completed.");
      setComplaintDesc("");
      setComplaintPhotoFile(null);
      await loadComplaints();
      await loadOrders();
      setTimeout(() => {
        setActiveTab("complaints");
        setSelectedOrderForComplaint(null);
      }, 1500);
    } catch (err: any) {
      setComplaintErrorMsg(err.message || "Failed to submit complaint.");
    } finally {
      setSubmittingComplaint(false);
    }
  };

  const filteredRestaurants = restaurants.filter((r) => {
    const matchesSearch =
      r.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      r.cuisine_type.toLowerCase().includes(searchQuery.toLowerCase());
    const matchesCuisine =
      selectedCuisine === "All" || r.cuisine_type.includes(selectedCuisine);
    return matchesSearch && matchesCuisine;
  });

  return (
    <div className="min-h-screen bg-cream-white flex flex-col">
      {/* Navbar */}
      <header className="bg-olive-dark text-cream-white sticky top-0 z-40 shadow-sm">
        <div className="max-w-6xl mx-auto px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-2 cursor-pointer" onClick={() => { setActiveTab("restaurants"); setSelectedRestaurant(null); }}>
            <div className="w-8 h-8 rounded-lg bg-olive-light flex items-center justify-center text-olive-dark font-bold">
              FG
            </div>
            <div>
              <span className="font-extrabold text-base tracking-tight">LY FoodGuard</span>
              <span className="text-[10px] block opacity-75 font-normal">Customer Portal</span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => setActiveTab("restaurants")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "restaurants" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Restaurants
            </button>
            <button
              onClick={() => setActiveTab("orders")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "orders" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              My Orders
            </button>
            <button
              onClick={() => setActiveTab("complaints")}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                activeTab === "complaints" ? "bg-olive-light text-olive-dark" : "hover:bg-olive-dark/80"
              }`}
            >
              Complaints & AI Status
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

      {/* Main Content Area */}
      <main className="max-w-6xl mx-auto px-4 py-6 flex-1 w-full">
        {/* TAB 1: RESTAURANTS */}
        {activeTab === "restaurants" && !selectedRestaurant && (
          <div>
            {/* Search & Cuisines */}
            <div className="mb-6 flex flex-col sm:flex-row gap-3 items-center justify-between">
              <div className="relative w-full sm:w-80">
                <Search className="w-4 h-4 text-text-muted absolute left-3 top-3" />
                <input
                  type="text"
                  placeholder="Search restaurants, cuisines..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full pl-9 pr-3 py-2 text-xs bg-cream-ivory border border-olive-sage rounded-xl focus:outline-none focus:ring-2 focus:ring-olive-light"
                />
              </div>

              <div className="flex gap-1.5 overflow-x-auto w-full sm:w-auto pb-1">
                {["All", "North Indian", "South Indian", "Mughlai", "Fast Food"].map((c) => (
                  <button
                    key={c}
                    onClick={() => setSelectedCuisine(c)}
                    className={`px-3 py-1.5 text-xs rounded-full whitespace-nowrap transition ${
                      selectedCuisine === c
                        ? "bg-olive-dark text-white font-semibold"
                        : "bg-olive-sage/30 hover:bg-olive-sage/60 text-text-primary"
                    }`}
                  >
                    {c}
                  </button>
                ))}
              </div>
            </div>

            {/* Restaurant Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-6">
              {filteredRestaurants.map((r) => (
                <div
                  key={r.id}
                  onClick={() => loadRestaurantDetail(r.id)}
                  className="bg-cream-ivory border border-olive-sage/70 rounded-2xl overflow-hidden hover:shadow-md transition cursor-pointer group flex flex-col"
                >
                  <div className="h-40 bg-olive-sage/40 relative overflow-hidden">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={r.image_url || "/placeholder-food.jpg"}
                      alt={r.name}
                      className="w-full h-full object-cover group-hover:scale-105 transition duration-300"
                    />
                    <div className="absolute top-3 right-3 bg-cream-white/90 backdrop-blur px-2 py-0.5 rounded-full text-xs font-bold text-olive-dark shadow">
                      ★ {r.rating}
                    </div>
                  </div>
                  <div className="p-4 flex-1 flex flex-col justify-between">
                    <div>
                      <h3 className="font-bold text-base text-text-primary group-hover:text-olive-dark transition">
                        {r.name}
                      </h3>
                      <p className="text-xs text-olive-dark font-medium mt-0.5">
                        {r.cuisine_type}
                      </p>
                      <p className="text-xs text-text-muted mt-1 line-clamp-2">
                        {r.description}
                      </p>
                    </div>
                    <div className="mt-3 pt-3 border-t border-olive-sage/40 flex items-center justify-between text-xs text-text-muted">
                      <span>{r.address.split(",")[0]}</span>
                      <span className="font-semibold text-olive-dark flex items-center gap-1">
                        View Menu <ArrowRight className="w-3.5 h-3.5" />
                      </span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* RESTAURANT DETAILS & MENU */}
        {activeTab === "restaurants" && selectedRestaurant && (
          <div>
            <button
              onClick={() => setSelectedRestaurant(null)}
              className="text-xs font-semibold text-olive-dark hover:underline mb-4 flex items-center gap-1"
            >
              ← Back to All Restaurants
            </button>

            <div className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-6 mb-8 flex flex-col md:flex-row gap-6 items-start">
              <div className="w-full md:w-56 h-36 rounded-xl overflow-hidden bg-olive-sage/30 shrink-0">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={selectedRestaurant.image_url || "/placeholder-food.jpg"}
                  alt={selectedRestaurant.name}
                  className="w-full h-full object-cover"
                />
              </div>
              <div className="flex-1">
                <div className="flex items-center gap-2">
                  <h2 className="text-2xl font-black text-text-primary">
                    {selectedRestaurant.name}
                  </h2>
                  <span className="bg-olive-light/30 text-olive-dark text-xs font-bold px-2 py-0.5 rounded-full">
                    ★ {selectedRestaurant.rating}
                  </span>
                </div>
                <p className="text-sm font-semibold text-olive-dark mt-0.5">
                  {selectedRestaurant.cuisine_type}
                </p>
                <p className="text-xs text-text-muted mt-2">
                  {selectedRestaurant.description}
                </p>
                <p className="text-xs text-text-muted/80 mt-1">
                  📍 {selectedRestaurant.address}
                </p>
              </div>
            </div>

            {/* Menu Sections */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
              <div className="lg:col-span-2 space-y-4">
                <h3 className="text-lg font-bold text-text-primary mb-2">
                  Menu Items
                </h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {selectedRestaurant.menu_items?.map((item) => (
                    <div
                      key={item.id}
                      className="bg-cream-ivory border border-olive-sage/60 rounded-xl p-3 flex gap-3 items-center justify-between"
                    >
                      <div className="w-20 h-20 rounded-lg overflow-hidden bg-olive-sage/30 shrink-0">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={item.image_url || "/placeholder-food.jpg"}
                          alt={item.name}
                          className="w-full h-full object-cover"
                        />
                      </div>
                      <div className="flex-1 min-w-0 pr-2">
                        <h4 className="font-bold text-xs text-text-primary truncate">
                          {item.name}
                        </h4>
                        <p className="text-[11px] text-text-muted line-clamp-2 mt-0.5">
                          {item.description}
                        </p>
                        <p className="text-xs font-black text-olive-dark mt-1">
                          ₹{parseFloat(item.price).toFixed(2)}
                        </p>
                      </div>
                      <div>
                        {cart[item.id] ? (
                          <div className="flex items-center gap-1.5 bg-olive-dark text-white rounded-lg p-1 text-xs">
                            <button
                              onClick={() => updateCartQty(item.id, -1)}
                              className="p-1 hover:bg-olive-light/30 rounded"
                            >
                              <Minus className="w-3 h-3" />
                            </button>
                            <span className="font-bold text-xs px-1">
                              {cart[item.id].quantity}
                            </span>
                            <button
                              onClick={() => updateCartQty(item.id, 1)}
                              className="p-1 hover:bg-olive-light/30 rounded"
                            >
                              <Plus className="w-3 h-3" />
                            </button>
                          </div>
                        ) : (
                          <button
                            onClick={() => addToCart(item, selectedRestaurant)}
                            className="px-3 py-1.5 bg-olive-dark text-white text-xs font-semibold rounded-lg hover:bg-olive-dark/90 transition shadow-sm"
                          >
                            Add
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Order Cart Drawer */}
              <div className="bg-cream-ivory border border-olive-sage rounded-2xl p-5 h-fit sticky top-20 shadow-sm">
                <div className="flex items-center gap-2 mb-4 pb-3 border-b border-olive-sage/60">
                  <ShoppingBag className="w-5 h-5 text-olive-dark" />
                  <h3 className="font-bold text-sm text-text-primary">Your Order Cart</h3>
                </div>

                {Object.keys(cart).length === 0 ? (
                  <div className="text-center py-8 text-xs text-text-muted">
                    Your cart is currently empty. Add dishes to get started!
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                      {Object.entries(cart).map(([itemId, line]) => (
                        <div key={itemId} className="flex items-center justify-between text-xs py-1">
                          <div className="flex-1 truncate pr-2">
                            <div className="font-semibold text-text-primary">{line.item.name}</div>
                            <div className="text-[11px] text-text-muted">
                              ₹{parseFloat(line.item.price).toFixed(2)} × {line.quantity}
                            </div>
                          </div>
                          <div className="font-bold text-text-primary">
                            ₹{(parseFloat(line.item.price) * line.quantity).toFixed(2)}
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="pt-3 border-t border-olive-sage/60 space-y-1.5 text-xs">
                      <div className="flex justify-between text-text-muted">
                        <span>Subtotal</span>
                        <span>₹{cartSubtotal.toFixed(2)}</span>
                      </div>
                      <div className="flex justify-between text-text-muted">
                        <span>Delivery Fee</span>
                        <span>{cartDeliveryFee === 0 ? "FREE" : `₹${cartDeliveryFee.toFixed(2)}`}</span>
                      </div>
                      <div className="flex justify-between text-sm font-bold text-text-primary pt-1 border-t border-olive-sage/40">
                        <span>Total Pay</span>
                        <span className="text-olive-dark">₹{cartTotal.toFixed(2)}</span>
                      </div>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-text-muted mb-1">
                        Delivery Address
                      </label>
                      <input
                        type="text"
                        value={deliveryAddress}
                        onChange={(e) => setDeliveryAddress(e.target.value)}
                        className="w-full p-2 text-xs bg-cream-white border border-olive-sage rounded-lg"
                      />
                    </div>

                    <button
                      onClick={handlePlaceOrder}
                      disabled={placingOrder}
                      className="w-full py-2.5 bg-olive-dark hover:bg-olive-dark/95 text-white text-xs font-bold rounded-xl transition shadow flex items-center justify-center gap-1.5"
                    >
                      {placingOrder ? "Placing Order..." : "Checkout & Place Order"}
                    </button>
                    <p className="text-[10px] text-center text-text-muted/70">
                      Simulated Instant Payment (MVP Demo Mode)
                    </p>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* TAB 2: MY ORDERS */}
        {activeTab === "orders" && (
          <div>
            <h2 className="text-xl font-bold text-text-primary mb-4">
              My Orders & Fulfillment History
            </h2>

            {orders.length === 0 ? (
              <div className="bg-cream-ivory border border-olive-sage/60 rounded-2xl p-12 text-center text-text-muted text-sm">
                No orders placed yet. Head over to restaurants to place your first order!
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
                          <span className="font-extrabold text-sm text-text-primary">
                            {o.order_number}
                          </span>
                          <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-olive-light/20 text-olive-dark">
                            {o.restaurant_name}
                          </span>
                        </div>
                        <span className="text-[11px] text-text-muted">
                          Placed on {new Date(o.placed_at).toLocaleString()}
                        </span>
                      </div>

                      <div className="flex items-center gap-3">
                        <span className={`text-xs font-bold px-3 py-1 rounded-full ${
                          o.status === "DELIVERED"
                            ? "bg-feedback-success/15 text-feedback-success"
                            : "bg-olive-dark/15 text-olive-dark"
                        }`}>
                          {o.status.replace(/_/g, " ")}
                        </span>
                        <span className="text-sm font-extrabold text-olive-dark">
                          ₹{parseFloat(o.total_amount).toFixed(2)}
                        </span>
                      </div>
                    </div>

                    {/* Items Breakdown */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                      {o.items.map((it) => (
                        <div key={it.id} className="bg-cream-white p-2 rounded-lg text-xs border border-olive-sage/40">
                          <div className="font-semibold text-text-primary truncate">{it.item_name}</div>
                          <div className="text-[11px] text-text-muted">
                            Qty: {it.quantity} • ₹{parseFloat(it.item_price).toFixed(2)} each
                          </div>
                        </div>
                      ))}
                    </div>

                    {/* Complaint Action */}
                    <div className="pt-2 flex items-center justify-between text-xs">
                      <div className="text-[11px] text-text-muted">
                        Delivery Address: {o.delivery_address}
                      </div>
                      {o.can_complain ? (
                        <button
                          onClick={() => {
                            setSelectedOrderForComplaint(o);
                            setActiveTab("complaints");
                          }}
                          className="px-3 py-1.5 bg-feedback-error/15 hover:bg-feedback-error/25 text-feedback-error font-semibold rounded-lg transition flex items-center gap-1.5"
                        >
                          <AlertTriangle className="w-3.5 h-3.5" /> File Complaint / AI Verification
                        </button>
                      ) : (
                        <span className="text-[11px] text-text-muted/70 italic">
                          Complaint eligible upon final delivery
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 3: COMPLAINTS & AI VERIFICATION */}
        {activeTab === "complaints" && (
          <div className="space-y-6">
            {/* Complaint Form Modal / Card if order selected */}
            {selectedOrderForComplaint && (
              <div className="bg-cream-ivory border-2 border-olive-dark/40 rounded-2xl p-6 shadow-md space-y-4">
                <div className="flex items-center justify-between pb-3 border-b border-olive-sage">
                  <div>
                    <h3 className="font-bold text-base text-text-primary">
                      Register AI Verification Complaint
                    </h3>
                    <p className="text-xs text-text-muted">
                      Order: {selectedOrderForComplaint.order_number} ({selectedOrderForComplaint.restaurant_name})
                    </p>
                  </div>
                  <button
                    onClick={() => setSelectedOrderForComplaint(null)}
                    className="text-xs text-text-muted hover:text-text-primary"
                  >
                    Cancel
                  </button>
                </div>

                {complaintSuccessMsg && (
                  <div className="p-3 bg-green-50 border border-feedback-success/30 text-feedback-success rounded-xl text-xs font-medium flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <span>{complaintSuccessMsg}</span>
                  </div>
                )}

                {complaintErrorMsg && (
                  <div className="p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-xs font-medium flex items-center gap-2">
                    <AlertCircle className="w-4 h-4 shrink-0" />
                    <span>{complaintErrorMsg}</span>
                  </div>
                )}

                <form onSubmit={handleSubmitComplaint} className="space-y-4">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-xs font-medium text-text-primary mb-1">
                        Complaint Category (Determines AI Model Routing)
                      </label>
                      <select
                        value={complaintCategory}
                        onChange={(e) => setComplaintCategory(e.target.value)}
                        className="w-full p-2.5 text-xs bg-cream-white border border-olive-sage rounded-xl focus:outline-none"
                      >
                        {COMPLAINT_CATEGORIES.map((c) => (
                          <option key={c.value} value={c.value}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                      <p className="text-[11px] text-olive-dark font-medium mt-1">
                        💡 {COMPLAINT_CATEGORIES.find((c) => c.value === complaintCategory)?.hint}
                      </p>
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-text-primary mb-1">
                        Specific Affected Dish (Optional)
                      </label>
                      <select
                        value={affectedItemId}
                        onChange={(e) => setAffectedItemId(e.target.value)}
                        className="w-full p-2.5 text-xs bg-cream-white border border-olive-sage rounded-xl focus:outline-none"
                      >
                        <option value="">-- All / Entire Order --</option>
                        {selectedOrderForComplaint.items.map((it) => (
                          <option key={it.id} value={it.id}>
                            {it.item_name} (₹{parseFloat(it.item_price).toFixed(2)})
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-text-primary mb-1">
                      Detailed Description
                    </label>
                    <textarea
                      rows={2}
                      value={complaintDesc}
                      onChange={(e) => setComplaintDesc(e.target.value)}
                      placeholder="Describe what was missing, spoiled, contaminated, or damaged..."
                      required
                      className="w-full p-2.5 text-xs bg-cream-white border border-olive-sage rounded-xl focus:outline-none"
                    />
                  </div>

                  {/* Photo Capture or Upload */}
                  <div>
                    <label className="block text-xs font-medium text-text-primary mb-1">
                      Mandatory Photo Evidence (Camera Capture or File Selection)
                    </label>
                    <CameraCapture
                      onCapture={(file) => setComplaintPhotoFile(file)}
                      label="Take Photo of Food or Packaging"
                      roleHint="Customer Evidence Capture"
                    />
                    <div className="mt-2 text-xs">
                      <span className="text-text-muted">Or pick existing file: </span>
                      <input
                        type="file"
                        accept="image/*"
                        onChange={(e) => {
                          if (e.target.files?.[0]) setComplaintPhotoFile(e.target.files[0]);
                        }}
                        className="text-xs"
                      />
                    </div>
                  </div>

                  <button
                    type="submit"
                    disabled={submittingComplaint}
                    className="w-full py-3 bg-olive-dark text-white font-bold rounded-xl text-xs hover:bg-olive-dark/95 transition shadow disabled:opacity-50"
                  >
                    {submittingComplaint ? "Processing Multimodal AI Inference..." : "Submit Complaint for AI Verification"}
                  </button>
                </form>
              </div>
            )}

            {/* Complaint List */}
            <h2 className="text-xl font-bold text-text-primary mb-3">
              Your Complaint History & AI Findings
            </h2>

            {complaints.length === 0 ? (
              <div className="bg-cream-ivory border border-olive-sage/60 rounded-2xl p-12 text-center text-text-muted text-sm">
                No active complaints filed. All orders fulfilled cleanly!
              </div>
            ) : (
              <div className="space-y-4">
                {complaints.map((c) => (
                  <div
                    key={c.id}
                    className="bg-cream-ivory border border-olive-sage/70 rounded-2xl p-5 shadow-sm space-y-3"
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-2 border-b border-olive-sage/50 gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-extrabold text-sm text-text-primary">
                            {c.complaint_number}
                          </span>
                          <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-olive-sage/40 text-olive-dark">
                            Order {c.order_number}
                          </span>
                        </div>
                        <span className="text-[11px] text-text-muted">
                          Filed on {new Date(c.created_at).toLocaleString()} • {c.category.replace(/_/g, " ")}
                        </span>
                      </div>

                      <div className="flex items-center gap-2">
                        <span className={`text-xs font-bold px-3 py-1 rounded-full ${
                          c.status === "APPROVED" || c.status === "RESOLVED"
                            ? "bg-feedback-success/15 text-feedback-success"
                            : c.status === "REJECTED"
                            ? "bg-feedback-error/15 text-feedback-error"
                            : "bg-amber-100 text-amber-800"
                        }`}>
                          {c.status}
                        </span>
                        {parseFloat(c.refund_amount) > 0 && (
                          <span className="text-xs font-extrabold text-feedback-success bg-green-50 px-2 py-1 rounded-lg border border-feedback-success/20">
                            Refund: ₹{parseFloat(c.refund_amount).toFixed(2)}
                          </span>
                        )}
                      </div>
                    </div>

                    <p className="text-xs text-text-primary">
                      <strong className="font-semibold">Description:</strong> {c.description}
                    </p>

                    {c.latest_decision && (
                      <div className="bg-cream-white p-3 rounded-xl border border-olive-sage/40 text-xs">
                        <div className="font-bold text-olive-dark mb-0.5">
                          AI Verification Finding:
                        </div>
                        <p className="text-text-muted text-[11px]">
                          {c.latest_decision.explanation}
                        </p>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
