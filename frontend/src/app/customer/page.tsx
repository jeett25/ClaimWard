"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  AlertTriangle,
  Camera,
  Loader2,
  LogOut,
  Search,
  ShieldCheck,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import ComplaintChat from "@/components/ComplaintChat";
import VerdictReasoning from "@/components/VerdictReasoning";
import Logo from "@/components/Logo";
import MenuBrowser from "@/components/customer/MenuBrowser";
import type { CartLine, MenuItem, Restaurant } from "@/components/customer/MenuBrowser";
import CartPanel from "@/components/customer/CartPanel";

interface OrderItem {
  id: string;
  menu_item_id: string;
  item_name: string;
  item_price: string;
  quantity: number;
  subtotal: string;
  excluded_ingredients?: string[];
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
  complaint_block_reason?: string | null;
  refundable_remaining?: string;
  // Set only when a complaint on this order was rejected once and still has
  // its second photo attempt, with a live conversation to return to.
  resume_conversation_id?: string | null;
  resume_complaint_number?: string | null;
}

interface PastComplaint {
  id: string;
  complaint_number: string;
  order_number: string;
  category: string;
  description: string;
  status: string;
  created_at: string;
  refund_amount: string;
  latest_decision?: { decision: string; explanation: string };
  // Decided on stake and standing when the complaint was rejected and frozen
  // on the record, so the promise cannot evaporate if their standing moves.
  // The server enforces it regardless of what is drawn here.
  human_review_eligible?: boolean;
  human_review_requested?: boolean;
  // Present only where the ladder has genuinely ended and an address is
  // configured. Absent means there is nothing honest to offer.
  grievance_note?: string | null;
}

const TABS = [
  { key: "restaurants", label: "Order food" },
  { key: "orders", label: "My orders" },
  { key: "history", label: "Complaints" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

/** The order's progress, in the states the server actually uses. */
const ORDER_STAGES = [
  "PLACED",
  "RESTAURANT_ACCEPTED",
  "PREPARING",
  "READY_FOR_DISPATCH",
  "ASSIGNED",
  "PICKED_UP",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

function prettyStatus(status: string): string {
  const words = status.replace(/_/g, " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export default function CustomerPortal() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<TabKey>("restaurants");
  const [history, setHistory] = useState<PastComplaint[]>([]);
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [selectedRestaurant, setSelectedRestaurant] = useState<Restaurant | null>(null);
  const [cart, setCart] = useState<Record<string, CartLine>>({});
  const [orders, setOrders] = useState<Order[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedCuisine, setSelectedCuisine] = useState("All");
  const [loading, setLoading] = useState(true);

  // The complaint assistant replaces the old form: the customer answers a
  // short dialogue and takes one timed photograph, and the models do the rest.
  const [chatOrder, setChatOrder] = useState<Order | null>(null);

  // Asking for a person to look at a rejected complaint. Keyed by complaint id
  // so one card's refusal cannot appear under another.
  const [reviewBusyId, setReviewBusyId] = useState<string | null>(null);
  const [reviewErrors, setReviewErrors] = useState<Record<string, string>>({});

  const [deliveryAddress, setDeliveryAddress] = useState(
    "Flat 402, Sunshine Heights, Bandra West, Mumbai"
  );
  const [placingOrder, setPlacingOrder] = useState(false);
  const [orderError, setOrderError] = useState<string | null>(null);

  // Switching restaurant mid-cart. Confirmed in the page rather than with
  // window.confirm, which blocks the tab, cannot be styled, and is the pattern
  // being removed across the portals.
  const [pendingSwitch, setPendingSwitch] = useState<{
    item: MenuItem;
    restaurant: Restaurant;
    excluded: string[];
  } | null>(null);

  useEffect(() => {
    (async () => {
      await Promise.all([loadRestaurants(), loadOrders(), loadHistory()]);
      setLoading(false);
    })();
  }, []);

  const loadRestaurants = async () => {
    try {
      setRestaurants(await apiFetch<Restaurant[]>("/customer/restaurants"));
    } catch (err) {
      console.error(err);
    }
  };

  const loadRestaurantDetail = async (id: string) => {
    try {
      setSelectedRestaurant(await apiFetch<Restaurant>(`/customer/restaurants/${id}`));
    } catch (err) {
      console.error(err);
    }
  };

  const loadOrders = async () => {
    try {
      setOrders(await apiFetch<Order[]>("/customer/orders"));
    } catch (err) {
      console.error(err);
    }
  };

  const loadHistory = async () => {
    try {
      setHistory(await apiFetch<PastComplaint[]>("/customer/complaints"));
    } catch (err) {
      console.error(err);
    }
  };

  /** Ask for a person to look at a rejected complaint.
   *
   * Eligibility was frozen on the complaint when it was rejected and is
   * enforced server-side. This button is a convenience, not the rule. A
   * refusal arrives as a sentence fit to show the customer ("You can request
   * another in 5 days"), so it is displayed as it comes back rather than
   * replaced with a generic failure.
   */
  const requestHumanReview = async (complaintId: string) => {
    if (reviewBusyId) return;
    setReviewBusyId(complaintId);
    setReviewErrors(({ [complaintId]: _removed, ...rest }) => rest);
    try {
      await apiFetch(`/customer/complaints/${complaintId}/request-review`, {
        method: "POST",
      });
      // The complaint is now ESCALATED and the order's eligibility changed
      // with it, so both views are refreshed.
      await Promise.all([loadHistory(), loadOrders()]);
    } catch (err) {
      setReviewErrors((prev) => ({
        ...prev,
        [complaintId]:
          err instanceof Error
            ? err.message
            : "That could not be sent. Please try again.",
      }));
    } finally {
      setReviewBusyId(null);
    }
  };

  const handleLogout = async () => {
    await apiFetch("/auth/logout", { method: "POST" });
    if (typeof window !== "undefined") localStorage.clear();
    router.push("/login");
  };

  const commitAdd = (item: MenuItem, restaurant: Restaurant, excluded: string[]) => {
    setSelectedRestaurant(restaurant);
    setCart((prev) => {
      const existing = prev[item.id];
      return {
        ...prev,
        [item.id]: {
          item,
          quantity: (existing?.quantity ?? 0) + 1,
          // "No tomato" has to be structured data on the order, not prose in
          // an instructions box: it is what lets a later complaint about an
          // unwanted ingredient be checked against the photograph.
          excluded: existing?.excluded?.length ? existing.excluded : excluded,
        },
      };
    });
  };

  const addToCart = (item: MenuItem, excluded: string[]) => {
    const restaurant = selectedRestaurant;
    if (!restaurant) return;
    const cartRestaurantDiffers =
      Object.keys(cart).length > 0 &&
      Object.values(cart).some((line) =>
        (restaurant.menu_items ?? []).every((m) => m.id !== line.item.id)
      );
    if (cartRestaurantDiffers) {
      setPendingSwitch({ item, restaurant, excluded });
      return;
    }
    commitAdd(item, restaurant, excluded);
  };

  const updateCartQty = (itemId: string, delta: number) => {
    setCart((prev) => {
      const current = prev[itemId];
      if (!current) return prev;
      const next = current.quantity + delta;
      if (next <= 0) {
        const copy = { ...prev };
        delete copy[itemId];
        return copy;
      }
      return { ...prev, [itemId]: { ...current, quantity: next } };
    });
  };

  const handlePlaceOrder = async () => {
    if (!selectedRestaurant || Object.keys(cart).length === 0) return;
    setPlacingOrder(true);
    setOrderError(null);
    try {
      const itemsPayload = Object.entries(cart).map(([menu_item_id, entry]) => ({
        menu_item_id,
        quantity: entry.quantity,
        excluded_ingredients: entry.excluded,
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
      setSelectedRestaurant(null);
      await loadOrders();
      setActiveTab("orders");
    } catch (err: any) {
      // Shown in the cart sheet rather than in an alert(), which cannot be
      // styled and vanishes the moment it is dismissed.
      setOrderError(err?.message || "The order could not be placed.");
    } finally {
      setPlacingOrder(false);
    }
  };

  const cuisines = [
    "All",
    ...Array.from(new Set(restaurants.map((r) => r.cuisine_type))),
  ];

  const filteredRestaurants = restaurants.filter((r) => {
    const q = searchQuery.toLowerCase();
    const matchesSearch =
      r.name.toLowerCase().includes(q) || r.cuisine_type.toLowerCase().includes(q);
    const matchesCuisine =
      selectedCuisine === "All" || r.cuisine_type.includes(selectedCuisine);
    return matchesSearch && matchesCuisine;
  });

  const cartRestaurantName = selectedRestaurant?.name;

  return (
    <div className="min-h-dvh bg-paper pb-2xl">
      <header className="bg-forest text-paper">
        <div className="mx-auto max-w-shell px-s sm:px-l py-s flex items-center justify-between gap-s">
          <span className="inline-flex items-center gap-2xs min-w-0">
            <Logo className="w-8 h-8 shrink-0" />
            <span className="font-display text-xl truncate">ClaimWard</span>
          </span>
          <div className="flex items-center gap-2xs shrink-0">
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
              Sign out
            </button>
          </div>
        </div>

        <nav
          aria-label="Customer sections"
          className="mx-auto max-w-shell px-s sm:px-l flex gap-3xs overflow-x-auto"
        >
          {TABS.map((tab) => (
            <button
              key={tab.key}
              onClick={() => {
                setActiveTab(tab.key);
                if (tab.key !== "restaurants") setSelectedRestaurant(null);
              }}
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

      <main className="mx-auto max-w-shell px-s sm:px-l py-l">
        {loading && (
          <p className="flex items-center justify-center gap-2xs py-3xl text-ink-muted">
            <Loader2 aria-hidden={true} className="w-5 h-5 motion-safe:animate-spin" />
            Loading
          </p>
        )}

        {/* Browsing restaurants */}
        {!loading && activeTab === "restaurants" && !selectedRestaurant && (
          <div>
            <h1 className="font-display text-3xl sm:text-4xl text-ink">
              Order something.
            </h1>

            <div className="mt-m flex flex-col sm:flex-row gap-s">
              <div className="relative flex-1 min-w-0">
                <Search
                  aria-hidden={true}
                  className="w-5 h-5 text-ink-muted absolute left-3 top-1/2 -translate-y-1/2"
                />
                <input
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  aria-label="Search restaurants"
                  placeholder="Search a restaurant or a cuisine"
                  className="w-full h-12 pl-10 pr-s bg-paper-raised border border-ink-faint rounded-m
                             text-ink placeholder:text-ink-faint
                             focus:outline-none focus-visible:outline-none"
                />
              </div>
            </div>

            <div className="mt-s flex gap-2xs overflow-x-auto pb-2xs">
              {cuisines.map((cuisine) => (
                <button
                  key={cuisine}
                  onClick={() => setSelectedCuisine(cuisine)}
                  aria-pressed={selectedCuisine === cuisine}
                  className={`whitespace-nowrap px-s py-2xs rounded-m border
                              transition-colors duration-150 ease-out ${
                                selectedCuisine === cuisine
                                  ? "border-forest bg-forest text-paper"
                                  : "border-rule bg-paper-raised text-ink hover:border-forest"
                              }`}
                >
                  {cuisine}
                </button>
              ))}
            </div>

            {filteredRestaurants.length === 0 ? (
              <p className="mt-xl rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                Nothing matches that. Try a different search.
              </p>
            ) : (
              <ul className="mt-m grid gap-m sm:grid-cols-2 lg:grid-cols-3">
                {filteredRestaurants.map((r) => (
                  <li key={r.id}>
                    <button
                      onClick={() => loadRestaurantDetail(r.id)}
                      className="w-full text-left rounded-l border border-rule bg-paper-raised
                                 overflow-hidden transition-colors duration-150 ease-out
                                 hover:border-forest active:bg-paper-sunken"
                    >
                      {r.image_url && (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={r.image_url}
                          alt={r.name}
                          className="w-full h-44 object-cover"
                        />
                      )}
                      <span className="block p-s">
                        <span className="block font-display text-2xl text-ink">
                          {r.name}
                        </span>
                        <span className="block text-ink-muted">
                          {r.cuisine_type}
                        </span>
                        <span className="block mt-2xs figure-mono text-sm text-ink">
                          {parseFloat(r.rating).toFixed(1)} rating
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* One restaurant's menu */}
        {!loading && activeTab === "restaurants" && selectedRestaurant && (
          <MenuBrowser
            restaurant={selectedRestaurant}
            cart={cart}
            onBack={() => setSelectedRestaurant(null)}
            onAdd={addToCart}
            onChangeQuantity={updateCartQty}
          />
        )}

        {/* Orders */}
        {!loading && activeTab === "orders" && (
          <div>
            <h1 className="font-display text-3xl sm:text-4xl text-ink">
              My orders
            </h1>

            {orders.length === 0 ? (
              <p className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                Nothing ordered yet. Anything you order shows up here, with its
                progress and the option to report a problem once it arrives.
              </p>
            ) : (
              <ul className="mt-m space-y-m">
                {orders.map((o) => {
                  const stageIndex = ORDER_STAGES.indexOf(o.status);
                  return (
                    <li
                      key={o.id}
                      className="rounded-l border border-rule bg-paper-raised p-m"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-s">
                        <div className="min-w-0">
                          <p className="figure-mono text-ink">{o.order_number}</p>
                          <p className="font-display text-2xl text-ink">
                            {o.restaurant_name}
                          </p>
                          <p className="text-sm text-ink-muted">
                            {new Date(o.placed_at).toLocaleString()}
                          </p>
                        </div>
                        <div className="text-right">
                          <p className="figure-mono text-xl text-ink">
                            ₹{parseFloat(o.total_amount).toFixed(2)}
                          </p>
                          <p className="text-ink-muted">{prettyStatus(o.status)}</p>
                        </div>
                      </div>

                      {/* Progress, in the order's real states. */}
                      {stageIndex >= 0 && (
                        <ol
                          aria-label="Order progress"
                          className="mt-s flex gap-3xs"
                        >
                          {ORDER_STAGES.map((stage, i) => (
                            <li
                              key={stage}
                              className="flex-1"
                              aria-current={i === stageIndex ? "step" : undefined}
                            >
                              <span
                                aria-hidden="true"
                                className={`block h-1.5 rounded-s ${
                                  i <= stageIndex ? "bg-forest" : "bg-paper-sunken"
                                }`}
                              />
                              <span className="sr-only">
                                {prettyStatus(stage)}
                                {i <= stageIndex ? ", done" : ", not yet"}
                              </span>
                            </li>
                          ))}
                        </ol>
                      )}

                      <ul className="mt-s divide-y divide-rule">
                        {o.items.map((it) => (
                          <li key={it.id} className="py-2xs flex justify-between gap-s">
                            <span className="min-w-0">
                              <span className="block text-ink">
                                {it.item_name}
                              </span>
                              {(it.excluded_ingredients?.length ?? 0) > 0 && (
                                <span className="block text-sm text-outcome-warn">
                                  No {it.excluded_ingredients!.join(", ")}
                                </span>
                              )}
                            </span>
                            <span className="shrink-0 figure-mono text-sm text-ink-muted">
                              {it.quantity} × ₹{parseFloat(it.item_price).toFixed(2)}
                            </span>
                          </li>
                        ))}
                      </ul>

                      <p className="mt-s text-sm text-ink-muted break-words">
                        {o.delivery_address}
                      </p>

                      {/* An attempt still owed to the customer takes priority
                          over the block reason, which would otherwise say the
                          complaint is "still being checked" when in fact the
                          system is waiting on them. */}
                      {o.resume_conversation_id ? (
                        <div className="mt-s rounded-m border-2 border-decision bg-decision-soft p-s">
                          <p className="inline-flex items-start gap-2xs text-ink">
                            <Camera aria-hidden={true} className="w-5 h-5 shrink-0" />
                            <span>
                              One photograph attempt is still open on{" "}
                              <span className="figure-mono">
                                {o.resume_complaint_number}
                              </span>
                              . Until you take it, this order has no decision.
                            </span>
                          </p>
                          <button
                            onClick={() => setChatOrder(o)}
                            className="mt-s h-12 px-m rounded-m bg-decision text-decision-ink
                                       font-medium whitespace-nowrap
                                       transition-opacity duration-150 ease-out
                                       hover:opacity-90 active:opacity-80"
                          >
                            Finish the complaint
                          </button>
                        </div>
                      ) : o.can_complain ? (
                        <button
                          onClick={() => setChatOrder(o)}
                          className="mt-s h-12 px-m rounded-m border border-forest text-forest
                                     font-medium whitespace-nowrap inline-flex items-center gap-2xs
                                     transition-colors duration-150 ease-out
                                     hover:bg-paper-sunken active:bg-paper-sunken"
                        >
                          <AlertTriangle aria-hidden={true} className="w-4 h-4" />
                          Report a problem
                        </button>
                      ) : (
                        <p className="mt-s text-sm text-ink-muted">
                          {o.complaint_block_reason ||
                            "You can report a problem once this order is delivered."}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}

        {/* Complaints */}
        {!loading && activeTab === "history" && (
          <div>
            <h1 className="font-display text-3xl sm:text-4xl text-ink">
              Complaints
            </h1>
            <p className="mt-2xs text-ink-muted">
              What you reported, and what the checks found.
            </p>

            {history.length === 0 ? (
              <p className="mt-m rounded-l border border-rule bg-paper-raised p-xl text-center text-ink-muted">
                You have not reported a problem with any order.
              </p>
            ) : (
              <ul className="mt-m space-y-m">
                {history.map((c) => {
                  const refund = parseFloat(c.refund_amount || "0");
                  // Exactly the statuses
                  // `escalation_service.request_human_review` accepts.
                  // Matching it here keeps a CLOSED complaint, which the
                  // server would refuse, from showing a button that cannot
                  // work, and keeps the route offered on GOODWILL_RESOLVED.
                  const reviewable = ["REJECTED", "GOODWILL_RESOLVED"].includes(
                    c.status
                  );
                  return (
                    <li
                      key={c.id}
                      className="rounded-l border border-rule bg-paper-raised p-m"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-s">
                        <div className="min-w-0">
                          <p className="figure-mono text-ink">
                            {c.complaint_number}
                          </p>
                          <p className="font-display text-2xl text-ink">
                            {prettyStatus(c.status)}
                          </p>
                          <p className="text-sm text-ink-muted">
                            Order {c.order_number},{" "}
                            {new Date(c.created_at).toLocaleDateString()},{" "}
                            {c.category.replace(/_/g, " ").toLowerCase()}
                          </p>
                        </div>
                        {refund > 0 && (
                          <p className="figure-mono text-2xl text-ink">
                            ₹{refund.toFixed(2)}
                          </p>
                        )}
                      </div>

                      <p className="mt-s text-ink">
                        <span className="text-ink-muted">You said: </span>
                        {c.description}
                      </p>

                      {c.latest_decision && (
                        <div className="mt-s rounded-m border border-rule bg-paper p-s">
                          <h2 className="font-medium text-forest">
                            What the checks found
                          </h2>
                          <p className="mt-3xs text-ink-muted">
                            {c.latest_decision.explanation}
                          </p>
                          <VerdictReasoning complaintId={c.id} />
                        </div>
                      )}

                      {/* The end of the ladder, in section 7's order: the
                          reasoning above comes first, because most
                          dissatisfaction is "I do not understand why", which
                          an explanation answers and a review queue does not. */}
                      {c.human_review_requested ? (
                        <p className="mt-s rounded-m border border-forest p-s inline-flex items-start gap-2xs text-ink">
                          <ShieldCheck aria-hidden={true} className="w-5 h-5 shrink-0 text-forest" />
                          <span>
                            Someone is reviewing this complaint. They will reply
                            on it rather than on a second request.
                          </span>
                        </p>
                      ) : c.human_review_eligible && reviewable ? (
                        <div className="mt-s rounded-m border border-rule bg-paper p-s">
                          <p className="text-ink-muted">
                            If you believe this is wrong, someone can look at it
                            themselves.
                          </p>
                          <button
                            onClick={() => requestHumanReview(c.id)}
                            disabled={reviewBusyId !== null}
                            className="mt-2xs h-12 px-m rounded-m bg-forest text-paper font-medium
                                       whitespace-nowrap inline-flex items-center gap-2xs
                                       transition-colors duration-150 ease-out
                                       hover:bg-forest-soft active:bg-forest-deep
                                       disabled:opacity-50 disabled:cursor-not-allowed"
                          >
                            {reviewBusyId === c.id && (
                              <Loader2
                                aria-hidden={true}
                                className="w-4 h-4 motion-safe:animate-spin"
                              />
                            )}
                            {reviewBusyId === c.id
                              ? "Sending"
                              : "Ask someone to review this"}
                          </button>
                          {reviewErrors[c.id] && (
                            <p
                              role="alert"
                              className="mt-2xs rounded-m border border-outcome-danger p-s
                                         text-outcome-danger flex items-start gap-2xs"
                            >
                              <AlertTriangle
                                aria-hidden={true}
                                className="w-5 h-5 shrink-0"
                              />
                              <span className="break-words">
                                {reviewErrors[c.id]}
                              </span>
                            </p>
                          )}
                        </div>
                      ) : c.grievance_note ? (
                        // Only ever present when an address is configured: an
                        // unmonitored address is a promise that will be broken,
                        // so the server omits the route rather than invent one.
                        <p className="mt-s border-t border-rule pt-s text-ink-muted">
                          {c.grievance_note}
                        </p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </main>

      {activeTab === "restaurants" && (
        <CartPanel
          lines={cart}
          restaurantName={cartRestaurantName}
          address={deliveryAddress}
          onAddressChange={setDeliveryAddress}
          onChangeQuantity={updateCartQty}
          onPlace={handlePlaceOrder}
          placing={placingOrder}
          error={orderError}
        />
      )}

      {/* Switching restaurant with something already in the cart. */}
      {pendingSwitch && (
        <div
          className="fixed inset-0 z-50 bg-forest-deep/70 flex items-end sm:items-center justify-center p-s"
          role="dialog"
          aria-modal="true"
          aria-labelledby="switch-title"
        >
          <div className="w-full max-w-md bg-paper rounded-l border border-rule p-m">
            <h2 id="switch-title" className="font-display text-2xl text-ink">
              Start a new order?
            </h2>
            <p className="mt-2xs text-ink-muted">
              Your order already has items from somewhere else. One order comes
              from one kitchen, so adding this will clear what is in it.
            </p>
            <div className="mt-m flex flex-col sm:flex-row gap-2xs">
              <button
                onClick={() => {
                  setCart({});
                  commitAdd(
                    pendingSwitch.item,
                    pendingSwitch.restaurant,
                    pendingSwitch.excluded
                  );
                  setPendingSwitch(null);
                }}
                className="flex-1 h-12 rounded-m bg-forest text-paper font-medium whitespace-nowrap
                           transition-colors duration-150 ease-out
                           hover:bg-forest-soft active:bg-forest-deep"
              >
                Clear it and add this
              </button>
              <button
                onClick={() => setPendingSwitch(null)}
                className="h-12 px-m rounded-m border border-rule text-ink-muted whitespace-nowrap
                           transition-colors duration-150 ease-out
                           hover:border-forest active:bg-paper-sunken"
              >
                Keep what I have
              </button>
            </div>
          </div>
        </div>
      )}

      {/* The assistant, opened from an order */}
      {chatOrder && (
        <ComplaintChat
          orderId={chatOrder.id}
          orderNumber={chatOrder.order_number}
          resumeConversationId={chatOrder.resume_conversation_id}
          onClose={() => setChatOrder(null)}
          onFinished={() => {
            loadOrders();
            loadHistory();
          }}
        />
      )}
    </div>
  );
}
