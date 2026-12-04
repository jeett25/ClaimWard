"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Lock, Mail, Loader2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import Logo from "@/components/Logo";

// Quick-fill for demonstrations.
//
// The ten seed passwords used to be hard-coded in this file, which meant they
// shipped inside the client bundle of every build and sat in committed source.
// They now come from an environment variable that is only set locally, so a
// hosted build simply has no quick-fill UI and no credentials to leak.
//
// To turn it on, put a line like this in frontend/.env.local, which is
// gitignored:
//
//   NEXT_PUBLIC_DEMO_LOGINS=[{"label":"Customer","email":"...","password":"..."}]
//
// Anything NEXT_PUBLIC_ is inlined at build time, so never set this in the
// environment you build production from.
type DemoLogin = { label: string; email: string; password: string };

function readDemoLogins(): DemoLogin[] {
  const raw = process.env.NEXT_PUBLIC_DEMO_LOGINS;
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (entry): entry is DemoLogin =>
        typeof entry?.label === "string" &&
        typeof entry?.email === "string" &&
        typeof entry?.password === "string"
    );
  } catch {
    // A malformed variable is a local configuration slip, not a reason to
    // break the sign-in page for everyone.
    return [];
  }
}

const DEMO_LOGINS = readDemoLogins();

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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
      <section className="bg-forest text-paper flex flex-col justify-between px-s py-l sm:px-xl lg:py-2xl">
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

        <p className="text-paper/70 text-sm max-w-prose">
          Credentials are hashed with Argon2id. The session is an HttpOnly
          cookie, so no script on the page can read it.
        </p>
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

          {DEMO_LOGINS.length > 0 && (
            <div className="mt-xl pt-m border-t border-rule">
              <h3 className="font-display text-lg text-ink">Seeded accounts</h3>
              <p className="mt-3xs text-ink-muted text-sm">
                Local demonstration only. This block is absent from a hosted
                build.
              </p>
              <div className="mt-s grid gap-2xs">
                {DEMO_LOGINS.map((demo) => (
                  <button
                    key={demo.email}
                    type="button"
                    onClick={() => {
                      setEmail(demo.email);
                      setPassword(demo.password);
                      setErrorMsg(null);
                    }}
                    className="text-left px-xs py-2xs rounded-m border border-rule
                               bg-paper-raised text-ink
                               transition-colors duration-150 ease-out
                               hover:border-forest active:bg-paper-sunken"
                  >
                    <span className="font-medium">{demo.label}</span>
                    <span className="block figure-mono text-sm text-ink-muted">
                      {demo.email}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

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
