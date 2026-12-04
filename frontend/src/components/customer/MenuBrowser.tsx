"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, Check, Minus, Plus, X } from "lucide-react";

// Browsing one restaurant's menu.
//
// The shape follows the delivery apps: a header carrying the restaurant, a
// sticky rail of categories with counts, and item rows with the photograph on
// the right. Adding a dish that has removable ingredients opens a sheet first,
// because "no onion" is not a note to the kitchen here. It is structured data
// on the order line, and it is the only thing that lets a later complaint
// about an unwanted ingredient be checked against the photograph.

export interface MenuItem {
  id: string;
  name: string;
  description?: string;
  price: string;
  category: string;
  image_url?: string;
  is_available: boolean;
  removable_ingredients?: { name: string }[];
  ingredients?: {
    name: string;
    measurement: string;
    expected_count: number;
    is_primary: boolean;
    is_removable: boolean;
  }[];
}

export interface Restaurant {
  id: string;
  name: string;
  description?: string;
  cuisine_type: string;
  address: string;
  rating: string;
  image_url?: string;
  menu_items?: MenuItem[];
}

export interface CartLine {
  item: MenuItem;
  quantity: number;
  excluded: string[];
}

interface Props {
  restaurant: Restaurant;
  cart: Record<string, CartLine>;
  onBack: () => void;
  onAdd: (item: MenuItem, excluded: string[]) => void;
  onChangeQuantity: (itemId: string, delta: number) => void;
}

function removableOf(item: MenuItem): string[] {
  if (item.removable_ingredients?.length) {
    return item.removable_ingredients.map((r) => r.name);
  }
  return (item.ingredients ?? [])
    .filter((i) => i.is_removable)
    .map((i) => i.name);
}

/** Choosing what to leave out, before the dish joins the order. */
function CustomiseSheet({
  item,
  onCancel,
  onConfirm,
}: {
  item: MenuItem;
  onCancel: () => void;
  onConfirm: (excluded: string[]) => void;
}) {
  const removable = removableOf(item);
  const [excluded, setExcluded] = useState<string[]>([]);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onCancel]);

  const toggle = (name: string) =>
    setExcluded((prev) =>
      prev.includes(name) ? prev.filter((n) => n !== name) : [...prev, name]
    );

  return (
    <div
      className="fixed inset-0 z-50 bg-forest-deep/70 flex items-end sm:items-center justify-center p-0 sm:p-s"
      role="dialog"
      aria-modal="true"
      aria-labelledby="customise-title"
    >
      <div className="w-full sm:max-w-lg bg-paper rounded-t-l sm:rounded-l border border-rule flex flex-col max-h-[88dvh]">
        <div className="flex items-start justify-between gap-s p-m border-b border-rule">
          <div className="min-w-0">
            <h2 id="customise-title" className="font-display text-2xl text-ink">
              {item.name}
            </h2>
            <p className="figure-mono text-ink-muted">
              ₹{parseFloat(item.price).toFixed(2)}
            </p>
          </div>
          <button
            ref={closeRef}
            onClick={onCancel}
            className="shrink-0 p-2xs rounded-m border border-rule
                       transition-colors duration-150 ease-out
                       hover:border-forest active:bg-paper-sunken"
          >
            <X aria-hidden={true} className="w-5 h-5" />
            <span className="sr-only">Close</span>
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-m">
          <h3 className="font-medium text-ink">Leave anything out?</h3>
          <p className="mt-3xs text-ink-muted">
            Whatever you switch off is recorded on the order. If it turns up in
            the food anyway, that is something the checks can prove.
          </p>

          <ul className="mt-s space-y-2xs">
            {removable.map((name) => {
              const off = excluded.includes(name);
              return (
                <li key={name}>
                  <button
                    type="button"
                    onClick={() => toggle(name)}
                    aria-pressed={off}
                    className={`w-full flex items-center gap-2xs px-s py-2xs rounded-m border text-left
                                transition-colors duration-150 ease-out ${
                                  off
                                    ? "border-forest bg-paper-sunken"
                                    : "border-rule bg-paper-raised hover:border-forest"
                                }`}
                  >
                    <span
                      aria-hidden="true"
                      className={`grid place-items-center w-5 h-5 shrink-0 rounded-s border ${
                        off ? "bg-forest border-forest text-paper" : "border-ink-faint"
                      }`}
                    >
                      {off && <Check className="w-3.5 h-3.5" />}
                    </span>
                    <span className="text-ink">
                      {off ? `No ${name}` : name}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="p-m border-t border-rule">
          <button
            type="button"
            onClick={() => onConfirm(excluded)}
            className="w-full h-12 rounded-m bg-forest text-paper font-medium whitespace-nowrap
                       transition-colors duration-150 ease-out
                       hover:bg-forest-soft active:bg-forest-deep"
          >
            Add to order, ₹{parseFloat(item.price).toFixed(2)}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function MenuBrowser({
  restaurant,
  cart,
  onBack,
  onAdd,
  onChangeQuantity,
}: Props) {
  const [customising, setCustomising] = useState<MenuItem | null>(null);
  const [activeCategory, setActiveCategory] = useState<string | null>(null);

  const grouped = useMemo(() => {
    const map = new Map<string, MenuItem[]>();
    for (const item of restaurant.menu_items ?? []) {
      const list = map.get(item.category) ?? [];
      list.push(item);
      map.set(item.category, list);
    }
    return Array.from(map.entries());
  }, [restaurant.menu_items]);

  useEffect(() => {
    if (!activeCategory && grouped.length) setActiveCategory(grouped[0][0]);
  }, [grouped, activeCategory]);

  const jump = (category: string) => {
    setActiveCategory(category);
    document
      .getElementById(`category-${category.replace(/\s+/g, "-")}`)
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div>
      <button
        onClick={onBack}
        className="inline-flex items-center gap-2xs text-forest font-medium whitespace-nowrap
                   transition-opacity duration-150 ease-out hover:opacity-80"
      >
        <ArrowLeft aria-hidden={true} className="w-4 h-4" />
        All restaurants
      </button>

      {/* No full-bleed cover.
          
          The dish photographs are 640px square at best, so stretching one
          across a desktop container upscaled it about threefold and it showed.
          A thumbnail at a size the file can actually support stays sharp, and
          it matches the reference anyway: the delivery apps lead a restaurant
          page with its name and details, not with a blown-up photograph. */}
      <header className="mt-s rounded-l border border-rule bg-paper-raised p-m">
        <div className="flex gap-m items-start">
          {restaurant.image_url && (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={restaurant.image_url}
              alt=""
              className="hidden sm:block w-32 h-32 shrink-0 object-cover rounded-m border border-rule"
            />
          )}
          <div className="min-w-0">
            <h1 className="font-display text-3xl sm:text-4xl text-ink">
              {restaurant.name}
            </h1>
            <p className="mt-3xs text-ink-muted">{restaurant.cuisine_type}</p>
            <p className="text-ink-muted">{restaurant.address}</p>
            <p className="mt-2xs figure-mono text-sm text-ink">
              {parseFloat(restaurant.rating).toFixed(1)} rating
            </p>
          </div>
        </div>
      </header>

      <div className="mt-m grid gap-m md:grid-cols-[14rem_1fr] items-start">
        {/* The category rail. A row of chips on a phone, a column on a laptop. */}
        <nav
          aria-label="Menu categories"
          className="md:sticky md:top-s rounded-l border border-rule bg-paper-raised p-2xs
                     flex md:flex-col gap-3xs overflow-x-auto"
        >
          {grouped.map(([category, items]: [string, MenuItem[]]) => (
            <button
              key={category}
              onClick={() => jump(category)}
              aria-current={activeCategory === category ? "true" : undefined}
              className={`whitespace-nowrap text-left px-s py-2xs rounded-m
                          transition-colors duration-150 ease-out ${
                            activeCategory === category
                              ? "bg-forest text-paper"
                              : "text-ink hover:bg-paper-sunken"
                          }`}
            >
              {category}{" "}
              <span className="figure-mono text-sm opacity-70">
                {items.length}
              </span>
            </button>
          ))}
        </nav>

        <div className="min-w-0 space-y-l">
          {grouped.map(([category, items]: [string, MenuItem[]]) => (
            <section
              key={category}
              id={`category-${category.replace(/\s+/g, "-")}`}
              className="scroll-mt-s"
            >
              <h2 className="font-display text-2xl text-ink">{category}</h2>

              <ul className="mt-s divide-y divide-rule">
                {items.map((item: MenuItem) => {
                  const line = cart[item.id];
                  const removable = removableOf(item);
                  return (
                    <li
                      key={item.id}
                      className="py-m flex gap-m items-start justify-between"
                    >
                      <div className="min-w-0 flex-1">
                        <h3 className="font-medium text-ink">{item.name}</h3>
                        <p className="figure-mono text-ink">
                          ₹{parseFloat(item.price).toFixed(2)}
                        </p>
                        {item.description && (
                          <p className="mt-2xs text-ink-muted">
                            {item.description}
                          </p>
                        )}
                        {removable.length > 0 && (
                          <p className="mt-2xs text-sm text-ink-muted">
                            Can be made without {removable.join(", ")}
                          </p>
                        )}
                        {line?.excluded.length > 0 && (
                          <p className="mt-2xs text-sm text-outcome-warn">
                            Ordering without {line.excluded.join(", ")}
                          </p>
                        )}
                      </div>

                      <div className="shrink-0 w-28 sm:w-36">
                        {item.image_url && (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img
                            src={item.image_url}
                            alt={item.name}
                            className="w-full aspect-square object-cover rounded-m border border-rule"
                          />
                        )}

                        {!item.is_available ? (
                          <p className="mt-2xs text-center text-sm text-ink-muted">
                            Unavailable
                          </p>
                        ) : line ? (
                          <div className="mt-2xs flex items-center justify-between gap-2xs rounded-m border border-forest">
                            <button
                              onClick={() => onChangeQuantity(item.id, -1)}
                              className="h-10 w-10 grid place-items-center text-forest
                                         transition-colors duration-150 ease-out
                                         hover:bg-paper-sunken active:bg-paper-sunken"
                            >
                              <Minus aria-hidden={true} className="w-4 h-4" />
                              <span className="sr-only">
                                One fewer {item.name}
                              </span>
                            </button>
                            <span className="figure-mono text-ink">
                              {line.quantity}
                            </span>
                            <button
                              onClick={() => onChangeQuantity(item.id, 1)}
                              className="h-10 w-10 grid place-items-center text-forest
                                         transition-colors duration-150 ease-out
                                         hover:bg-paper-sunken active:bg-paper-sunken"
                            >
                              <Plus aria-hidden={true} className="w-4 h-4" />
                              <span className="sr-only">
                                One more {item.name}
                              </span>
                            </button>
                          </div>
                        ) : (
                          <button
                            onClick={() =>
                              removable.length
                                ? setCustomising(item)
                                : onAdd(item, [])
                            }
                            className="mt-2xs w-full h-10 rounded-m border border-forest text-forest
                                       font-medium whitespace-nowrap
                                       transition-colors duration-150 ease-out
                                       hover:bg-paper-sunken active:bg-paper-sunken"
                          >
                            Add
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
      </div>

      {customising && (
        <CustomiseSheet
          item={customising}
          onCancel={() => setCustomising(null)}
          onConfirm={(excluded) => {
            onAdd(customising, excluded);
            setCustomising(null);
          }}
        />
      )}
    </div>
  );
}
