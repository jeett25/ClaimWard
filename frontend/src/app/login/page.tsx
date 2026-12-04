"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Lock, Mail, Loader2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import Logo from "@/components/Logo";

// Entering the demonstration portals.
//
// There is no sign-up here, because there is nothing real to sign up to: this
// imitates a delivery platform rather than being one. So a first-time visitor
// needs some way in, and the obvious two were both bad. Hard-coding the seeded
// passwords put credentials in the client bundle; putting them in the README
// published exactly the same passwords with more friction attached.
//
// Instead the button sends a ROLE and the server resolves which seeded account
// that means. No password exists in this file, in the bundle, or in the
// repository, and a caller cannot name an account it wants.
const DEMO_ROLES = [
  { role: "CUSTOMER", label: "Customer", what: "Order, then raise a claim" },
  { role: "RESTAURANT", label: "Restaurant", what: "Menu and the dispatch photograph" },
  { role: "DELIVERY_PARTNER", label: "Courier", what: "Pickup and the doorstep photograph" },
  { role: "ADMIN", label: "Admin", what: "The queue, the overrides, the settings" },
];

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [enteringRole, setEnteringRole] = useState<string | null>(null);

  const enterAs = async (role: string) => {
    setErrorMsg(null);
    setEnteringRole(role);
    try {
      const data = await apiFetch<{ redirect_url: string }>("/auth/demo-login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role }),
      });
      router.push(data.redirect_url);
    } catch (err: any) {
      setErrorMsg(err.message || "Could not open that portal.");
      setEnteringRole(null);
    }
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setLoading(true);

    try {
      const data = await apiFetch<{
        access_token: string;
        role: string;
        redirect_url: string;
        full_name: string;
      }>("/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });

      // Nothing is written to localStorage. The session is an HttpOnly cookie
      // the browser sends on every request, and a second copy in reachable
      // storage would be readable by any injected script. See lib/api.ts.
      //
      // The previous version stored the role and display name here. Nothing in
      // the app ever read them back, so they were data sitting in the browser
      // for no purpose.
      router.push(data.redirect_url);
    } catch (err: any) {
      setErrorMsg(err.message || "Invalid credentials.");
    } finally {
      setLoading(false);
    }
  };

  const field =
    "w-full h-12 pl-10 pr-3 bg-paper-raised border border-ink-faint rounded-m " +
    "text-ink placeholder:text-ink-faint " +
    "focus:outline-none focus-visible:outline-none";

  return (
    <main className="min-h-dvh grid lg:grid-cols-[1.05fr_1fr]">
      {/* The forest panel. On a phone it becomes a short band above the form
          rather than a full screen the visitor has to scroll past. */}
      <section className="bg-forest text-paper flex flex-col justify-center gap-xl px-s py-l sm:px-xl lg:py-2xl">
        <Link
          href="/"
          className="inline-flex items-center gap-2xs text-paper w-fit rounded-s"
        >
          <Logo className="w-8 h-8" />
          <span className="font-display text-xl">ClaimWard</span>
        </Link>

        <div className="max-w-prose py-xl">
          <h1 className="font-display text-4xl sm:text-5xl text-paper">
            A complaint photograph is never judged on its own.
          </h1>
          <p className="mt-m text-paper/85 text-lg">
            Every claim is weighed against two photographs taken earlier, by two
            other people, that the customer never had access to.
          </p>
        </div>
      </section>

      {/* The form. */}
      <section className="flex items-center justify-center px-s py-xl sm:px-xl">
        <div className="w-full max-w-md">
          <h2 className="font-display text-3xl text-ink">Sign in</h2>
          <p className="mt-2xs text-ink-muted">
            You are taken to the portal for your role.
          </p>

          {errorMsg && (
            <p
              role="alert"
              className="mt-m p-xs bg-paper-raised border border-outcome-danger rounded-m text-outcome-danger"
            >
              {errorMsg}
            </p>
          )}

          <form onSubmit={handleLogin} className="mt-l space-y-m">
            <div>
              <label
                htmlFor="email"
                className="block mb-2xs font-medium text-ink"
              >
                Email address
              </label>
              <div className="relative">
                <Mail
                  aria-hidden="true"
                  className="w-4 h-4 text-ink-muted absolute left-3 top-4"
                />
                <input
                  id="email"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  className={field}
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="password"
                className="block mb-2xs font-medium text-ink"
              >
                Password
              </label>
              <div className="relative">
                <Lock
                  aria-hidden="true"
                  className="w-4 h-4 text-ink-muted absolute left-3 top-4"
                />
                <input
                  id="password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  className={field}
                />
              </div>
            </div>

            {/* Disabled is signalled three ways, not by opacity alone. */}
            <button
              type="submit"
              disabled={loading}
              className="w-full h-12 bg-forest text-paper font-medium rounded-m
                         whitespace-nowrap inline-flex items-center justify-center gap-2xs
                         transition-colors duration-150 ease-out
                         hover:bg-forest-soft active:bg-forest-deep
                         disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {loading && (
                <Loader2
                  aria-hidden="true"
                  className="w-4 h-4 motion-safe:animate-spin"
                />
              )}
              <span>{loading ? "Signing in" : "Sign in"}</span>
            </button>
          </form>

          <div className="mt-xl pt-m border-t border-rule">
            <h3 className="font-display text-lg text-ink">
              No account? Look around anyway.
            </h3>
            <p className="mt-3xs text-ink-muted text-sm">
              There is nothing to sign up to, so each role opens a prepared
              account. No password is involved.
            </p>

            <div className="mt-s grid gap-2xs sm:grid-cols-2">
              {DEMO_ROLES.map((demo) => (
                <button
                  key={demo.role}
                  type="button"
                  onClick={() => enterAs(demo.role)}
                  disabled={enteringRole !== null || loading}
                  className="text-left px-xs py-2xs rounded-m border border-rule
                             bg-paper-raised text-ink min-h-[3.25rem]
                             transition-colors duration-150 ease-out
                             hover:border-forest active:bg-paper-sunken
                             disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <span className="font-medium inline-flex items-center gap-2xs">
                    {enteringRole === demo.role && (
                      <Loader2
                        aria-hidden={true}
                        className="w-4 h-4 motion-safe:animate-spin"
                      />
                    )}
                    {demo.label}
                  </span>
                  <span className="block text-sm text-ink-muted">
                    {demo.what}
                  </span>
                </button>
              ))}
            </div>
          </div>

          <p className="mt-xl text-ink-muted">
            <Link href="/" className="underline rounded-s">
              Read what ClaimWard does
            </Link>
          </p>
        </div>
      </section>
    </main>
  );
}
