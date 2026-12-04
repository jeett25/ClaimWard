"use client";

import React, { useState } from "react";
import { Loader2, Minus, Plus, ShoppingBag, X } from "lucide-react";
import type { CartLine } from "./MenuBrowser";

// The order being built.
//
// A bar pinned to the bottom that opens into a sheet, rather than a column
// that is empty most of the time. On a phone the bar is the only thing on
// screen; on a laptop it still sits at the foot, because the menu above it is
// what the customer is actually reading.

interface Props {
  lines: Record<string, CartLine>;
  restaurantName?: string;
  address: string;
  onAddressChange: (next: string) => void;
  onChangeQuantity: (itemId: string, delta: number) => void;
  onPlace: () => void;
  placing: boolean;
  error: string | null;
}

export default function CartPanel({
  lines,
  restaurantName,
  address,
  onAddressChange,
  onChangeQuantity,
  onPlace,
  placing,
  error,
}: Props) {
  const [open, setOpen] = useState(false);
  const entries = Object.entries(lines);
  if (entries.length === 0) return null;

  const count = entries.reduce((n, [, line]) => n + line.quantity, 0);
  const subtotal = entries.reduce(
    (sum, [, line]) => sum + parseFloat(line.item.price) * line.quantity,
    0
  );
  // Free over ₹300, which is the rule the server applies when it prices the
  // order. Shown here so the total on screen is the total that is charged.
  const deliveryFee = subtotal > 0 && subtotal < 300 ? 30 : 0;
  const total = subtotal + deliveryFee;

  return (
    <>
      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-rule bg-forest text-paper">
        <div className="mx-auto max-w-shell px-s sm:px-l py-2xs flex items-center justify-between gap-s">
          <div className="min-w-0">
            <p className="inline-flex items-center gap-2xs">
              <ShoppingBag aria-hidden={true} className="w-5 h-5 shrink-0" />
              <span className="figure-mono">{count}</span>
              <span className="truncate">
                {count === 1 ? "item" : "items"}
                {restaurantName ? ` from ${restaurantName}` : ""}
              </span>
            </p>
            <p className="figure-mono text-sm text-paper/75">
              ₹{total.toFixed(2)}
            </p>
          </div>
          <button
            onClick={() => setOpen(true)}
            className="shrink-0 h-12 px-m rounded-m bg-paper text-forest font-medium whitespace-nowrap
                       transition-opacity duration-150 ease-out hover:opacity-90 active:opacity-80"
          >
            Review order
          </button>
        </div>
      </div>

      {open && (
        <div
          className="fixed inset-0 z-50 bg-forest-deep/70 flex items-end sm:items-center justify-center p-0 sm:p-s"
          role="dialog"
          aria-modal="true"
          aria-labelledby="cart-title"
        >
          <div className="w-full sm:max-w-lg bg-paper rounded-t-l sm:rounded-l border border-rule flex flex-col max-h-[88dvh]">
            <div className="flex items-start justify-between gap-s p-m border-b border-rule">
              <h2 id="cart-title" className="font-display text-2xl text-ink">
                Your order
              </h2>
              <button
                onClick={() => setOpen(false)}
                className="shrink-0 p-2xs rounded-m border border-rule
                           transition-colors duration-150 ease-out
                           hover:border-forest active:bg-paper-sunken"
              >
                <X aria-hidden={true} className="w-5 h-5" />
                <span className="sr-only">Close</span>
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-m space-y-m">
              <ul className="divide-y divide-rule">
                {entries.map(([id, line]) => (
                  <li key={id} className="py-s flex items-start justify-between gap-s">
                    <div className="min-w-0">
                      <p className="text-ink">{line.item.name}</p>
                      {line.excluded.length > 0 && (
                        <p className="text-sm text-outcome-warn">
                          No {line.excluded.join(", ")}
                        </p>
                      )}
                      <p className="figure-mono text-sm text-ink-muted">
                        ₹{parseFloat(line.item.price).toFixed(2)} each
                      </p>
                    </div>
                    <div className="shrink-0 flex items-center gap-2xs rounded-m border border-rule">
                      <button
                        onClick={() => onChangeQuantity(id, -1)}
                        className="h-10 w-10 grid place-items-center text-forest
                                   transition-colors duration-150 ease-out
                                   hover:bg-paper-sunken active:bg-paper-sunken"
                      >
                        <Minus aria-hidden={true} className="w-4 h-4" />
                        <span className="sr-only">One fewer {line.item.name}</span>
                      </button>
                      <span className="figure-mono text-ink">{line.quantity}</span>
                      <button
                        onClick={() => onChangeQuantity(id, 1)}
                        className="h-10 w-10 grid place-items-center text-forest
                                   transition-colors duration-150 ease-out
                                   hover:bg-paper-sunken active:bg-paper-sunken"
                      >
                        <Plus aria-hidden={true} className="w-4 h-4" />
                        <span className="sr-only">One more {line.item.name}</span>
                      </button>
                    </div>
                  </li>
                ))}
              </ul>

              <div>
                <label htmlFor="delivery-address" className="block font-medium text-ink mb-2xs">
                  Delivery address
                </label>
                <textarea
                  id="delivery-address"
                  rows={2}
                  value={address}
                  onChange={(e) => onAddressChange(e.target.value)}
                  className="w-full p-s bg-paper-raised border border-ink-faint rounded-m resize-y
                             text-ink focus:outline-none focus-visible:outline-none"
                />
              </div>

              <dl className="space-y-2xs">
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Items</dt>
                  <dd className="figure-mono text-ink">₹{subtotal.toFixed(2)}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Delivery</dt>
                  <dd className="figure-mono text-ink">
                    {deliveryFee === 0 ? "free" : `₹${deliveryFee.toFixed(2)}`}
                  </dd>
                </div>
                <div className="flex justify-between border-t border-rule pt-2xs">
                  <dt className="text-ink">Total</dt>
                  <dd className="figure-mono text-xl text-ink">₹{total.toFixed(2)}</dd>
                </div>
              </dl>

              {error && (
                <p
                  role="alert"
                  className="rounded-m border border-outcome-danger p-s text-outcome-danger"
                >
                  {error}
                </p>
              )}
            </div>

            <div className="p-m border-t border-rule">
              <button
                onClick={onPlace}
                disabled={placing || !address.trim()}
                className="w-full h-12 rounded-m bg-forest text-paper font-medium whitespace-nowrap
                           inline-flex items-center justify-center gap-2xs
                           transition-colors duration-150 ease-out
                           hover:bg-forest-soft active:bg-forest-deep
                           disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {placing && (
                  <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
                )}
                {placing ? "Placing the order" : `Place order, ₹${total.toFixed(2)}`}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
