"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ShieldCheck, Lock, Mail, ArrowRight, Sparkles, CheckCircle2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

const DEMO_ACCOUNTS = [
  {
    role: "CUSTOMER",
    label: "Customer (Customer One)",
    email: "customer1@foodguard.local",
    password: "CustomerOnePass!2026",
    badge: "Food Ordering & Complaints",
  },
  {
    role: "RESTAURANT",
    label: "Restaurant (Olive Kitchen)",
    email: "olive@foodguard.local",
    password: "OliveKitchenPass!2026",
    badge: "Menu & Camera Dispatch",
  },
  {
    role: "DELIVERY_PARTNER",
    label: "Delivery Partner (Partner 1)",
    email: "delivery1@foodguard.local",
    password: "DeliveryPass!2026_1111",
    badge: "Pickup & Camera Delivery",
  },
  {
    role: "ADMIN",
    label: "Administrator",
    email: "admin@foodguard.local",
    password: "AdminSecurePass!2026",
    badge: "AI Audits & Overrides",
  },
];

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

      // The session token is NOT stored here. It arrives as an HttpOnly cookie
      // that the browser sends on every request, and a second copy in
      // localStorage would be readable by any injected script -- see lib/api.ts.
      // Only these two display values are kept, and neither grants access.
      if (typeof window !== "undefined") {
        localStorage.setItem("foodguard_role", data.role);
        localStorage.setItem("foodguard_name", data.full_name);
      }

      router.push(data.redirect_url);
    } catch (err: any) {
      setErrorMsg(err.message || "Invalid credentials.");
    } finally {
      setLoading(false);
    }
  };

  const fillDemo = (demo: typeof DEMO_ACCOUNTS[0]) => {
    setEmail(demo.email);
    setPassword(demo.password);
    setErrorMsg(null);
  };

  return (
    <div className="min-h-screen bg-cream-white flex flex-col justify-center items-center px-4 py-8">
      {/* Brand Header */}
      <div className="text-center max-w-md mb-8">
        <div className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-olive-dark text-cream-white mb-3 shadow-md">
          <ShieldCheck className="w-9 h-9" />
        </div>
        <h1 className="text-3xl font-extrabold text-olive-dark tracking-tight">
          LY FoodGuard
        </h1>
        <p className="text-sm text-text-muted mt-1">
          Next-Generation Food Delivery & Multimodal AI Verification Platform
        </p>
      </div>

      {/* Main Container */}
      <div className="w-full max-w-md bg-cream-ivory border border-olive-sage/70 rounded-2xl p-6 sm:p-8 shadow-sm">
        <h2 className="text-xl font-bold text-text-primary mb-1">
          Portal Sign In
        </h2>
        <p className="text-xs text-text-muted mb-6">
          Sign in to access your designated role interface
        </p>

        {errorMsg && (
          <div className="mb-4 p-3 bg-red-50 border border-feedback-error/30 text-feedback-error rounded-xl text-xs font-medium">
            {errorMsg}
          </div>
        )}

        <form onSubmit={handleLogin} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-text-primary mb-1">
              Email Address
            </label>
            <div className="relative">
              <Mail className="w-4 h-4 text-text-muted absolute left-3 top-3" />
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@foodguard.local"
                required
                className="w-full pl-9 pr-3 py-2.5 text-sm bg-cream-white border border-olive-sage rounded-xl focus:outline-none focus:ring-2 focus:ring-olive-light text-text-primary placeholder:text-text-muted/50"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-text-primary mb-1">
              Password
            </label>
            <div className="relative">
              <Lock className="w-4 h-4 text-text-muted absolute left-3 top-3" />
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                required
                className="w-full pl-9 pr-3 py-2.5 text-sm bg-cream-white border border-olive-sage rounded-xl focus:outline-none focus:ring-2 focus:ring-olive-light text-text-primary placeholder:text-text-muted/50"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 bg-olive-dark hover:bg-olive-dark/95 text-cream-white font-semibold rounded-xl transition duration-150 shadow flex items-center justify-center gap-2 text-sm disabled:opacity-50"
          >
            {loading ? (
              <span>Authenticating...</span>
            ) : (
              <>
                <span>Sign In to FoodGuard</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </form>

        {/* Quick-Fill Demo Credentials */}
        <div className="mt-8 pt-6 border-t border-olive-sage/60">
          <div className="flex items-center gap-1.5 mb-3 text-xs font-semibold text-olive-dark">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Quick-Fill Seed Accounts (All 4 Authorities)</span>
          </div>

          <div className="grid grid-cols-1 gap-2">
            {DEMO_ACCOUNTS.map((demo) => (
              <button
                key={demo.role}
                type="button"
                onClick={() => fillDemo(demo)}
                className="w-full text-left p-2.5 rounded-xl border border-olive-sage/50 bg-cream-white/70 hover:bg-cream-white hover:border-olive-light transition text-xs flex items-center justify-between group"
              >
                <div>
                  <div className="font-semibold text-text-primary group-hover:text-olive-dark">
                    {demo.label}
                  </div>
                  <div className="text-[11px] text-text-muted">
                    {demo.badge}
                  </div>
                </div>
                <div className="text-[11px] font-medium text-olive-dark bg-olive-sage/30 px-2 py-0.5 rounded-md">
                  Fill
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Footer Info */}
      <div className="mt-6 text-center text-xs text-text-muted">
        <p>LY FoodGuard Multi-Authority Platform • Protected by Argon2id & AI Guardrails</p>
      </div>
    </div>
  );
}
