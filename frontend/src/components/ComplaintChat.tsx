"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Bot, User as UserIcon, Send, CheckCircle2, XCircle, AlertTriangle,
  Loader2, Heart, Clock, ShieldAlert, X,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import TimedCamera from "./TimedCamera";
import VerdictReasoning from "./VerdictReasoning";

interface Message {
  id: string;
  role: "BOT" | "CUSTOMER" | "SYSTEM";
  message_type: string;
  content: string;
  payload?: any;
  created_at: string;
}

interface Conversation {
  conversation_id: string;
  order_id: string;
  status: string;
  step: string;
  capture_window_seconds: number;
  messages: Message[];
  complaint?: { id: string; complaint_number: string; status: string; closure_reason?: string };
}

interface ComplaintChatProps {
  orderId: string;
  orderNumber: string;
  onClose: () => void;
  onFinished: () => void;
}

const VERDICT_STYLES: Record<string, { icon: React.ReactNode; className: string; title: string }> = {
  APPROVED: { icon: <CheckCircle2 className="w-5 h-5" />, className: "bg-green-50 border-feedback-success/40 text-feedback-success", title: "Complaint upheld" },
  RESOLVED: { icon: <CheckCircle2 className="w-5 h-5" />, className: "bg-green-50 border-feedback-success/40 text-feedback-success", title: "Refund processed" },
  GOODWILL_RESOLVED: { icon: <Heart className="w-5 h-5" />, className: "bg-amber-50 border-amber-400/50 text-amber-800", title: "Raised with the restaurant" },
  REJECTED: { icon: <XCircle className="w-5 h-5" />, className: "bg-red-50 border-feedback-error/40 text-feedback-error", title: "Complaint not upheld" },
  ESCALATED: { icon: <ShieldAlert className="w-5 h-5" />, className: "bg-blue-50 border-blue-400/40 text-blue-800", title: "Sent to a specialist" },
  MANUAL_REVIEW: { icon: <ShieldAlert className="w-5 h-5" />, className: "bg-blue-50 border-blue-400/40 text-blue-800", title: "Under review" },
  CLOSED: { icon: <Clock className="w-5 h-5" />, className: "bg-olive-sage/25 border-olive-sage text-text-primary", title: "Complaint closed" },
};

/** Anything the bot offers sits on the bot's side, under its avatar. */
function BotSlot({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <div className="w-7 h-7 shrink-0" aria-hidden />
      <div className="w-full max-w-[85%] sm:max-w-[70%]">{children}</div>
    </div>
  );
}

export default function ComplaintChat({ orderId, orderNumber, onClose, onFinished }: ComplaintChatProps) {
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [devUpload, setDevUpload] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    (async () => {
      try {
        const cfg = await apiFetch<{ dev_upload_enabled: boolean }>("/system/client-config");
        setDevUpload(cfg.dev_upload_enabled);
      } catch {
        setDevUpload(false);
      }
      try {
        setConversation(await apiFetch<Conversation>("/customer/chat/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ order_id: orderId }),
        }));
      } catch (err: any) {
        setError(err.message || "The assistant could not be started.");
      }
    })();
  }, [orderId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [conversation?.messages.length, conversation?.step]);

  // A full-screen overlay should not leave the page behind it scrolling.
  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  const send = async (body: Record<string, unknown>) => {
    if (!conversation) return;
    setBusy(true);
    setError(null);
    try {
      setConversation(await apiFetch<Conversation>(
        `/customer/chat/${conversation.conversation_id}/reply`,
        { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      ));
    } catch (err: any) {
      setError(err.message || "That could not be sent.");
    } finally {
      setBusy(false);
    }
  };

  const requestToken = async (): Promise<string> => {
    const res = await apiFetch<{ capture_token: string }>(
      `/customer/chat/${conversation!.conversation_id}/capture-token`, { method: "POST" }
    );
    return res.capture_token;
  };

  const submitPhoto = async (file: File, token: string, source: "CAMERA" | "DEV_UPLOAD") => {
    if (!conversation) return;
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("photo", file);
      form.append("capture_token", token);
      form.append("capture_source", source);
      setConversation(await apiFetch<Conversation>(
        `/customer/chat/${conversation.conversation_id}/photo`, { method: "POST", body: form }
      ));
      onFinished();
    } catch (err: any) {
      setError(err.message || "The photo could not be submitted.");
      try {
        setConversation(await apiFetch<Conversation>(`/customer/chat/${conversation.conversation_id}`));
      } catch { /* keep what we have */ }
    } finally {
      // A refused photo comes back as a normal bot message with the reason, so
      // the conversation simply continues at the camera step.
      setBusy(false);
    }
  };

  const handleExpiry = async () => {
    if (!conversation) return;
    try {
      const form = new FormData();
      form.append("photo", new File([new Blob()], "expired.jpg", { type: "image/jpeg" }));
      form.append("capture_token", "expired");
      await apiFetch(`/customer/chat/${conversation.conversation_id}/photo`, { method: "POST", body: form });
    } catch { /* expected: the server returns 410 */ }
    try {
      setConversation(await apiFetch<Conversation>(`/customer/chat/${conversation.conversation_id}`));
    } catch { /* keep what we have */ }
    onFinished();
  };

  const lastBot = [...(conversation?.messages ?? [])].reverse().find((m) => m.role === "BOT");
  // Remounts the camera after a refused photo so it returns to its warning
  // screen rather than sitting on the spent attempt.
  const retakeCount = (conversation?.messages ?? []).filter(
    (m) => m.message_type === "QUALITY_RETAKE"
  ).length;
  const step = conversation?.step;
  const ended = conversation != null && conversation.status !== "ACTIVE";
  const awaitingText = step === "AWAITING_DESCRIPTION" || step === "AWAITING_FOLLOWUP";

  return (
    <div className="fixed inset-0 z-50 bg-cream-white flex flex-col">
      {/* Header */}
      <header className="bg-olive-dark text-cream-white shadow-sm shrink-0">
        <div className="max-w-3xl mx-auto w-full px-4 py-3 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-olive-light/30 flex items-center justify-center shrink-0">
              <Bot className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <div className="text-sm font-bold truncate">Complaint Assistant</div>
              <div className="text-[11px] opacity-75 truncate">Order {orderNumber}</div>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-lg hover:bg-white/10 transition shrink-0"
            aria-label="Close"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
      </header>

      {/* Conversation */}
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-3xl mx-auto w-full px-4 py-5 space-y-3">
          {!conversation && !error && (
            <div className="flex items-center justify-center gap-2 py-16 text-xs text-text-muted">
              <Loader2 className="w-4 h-4 animate-spin" /> Starting…
            </div>
          )}

          {conversation?.messages.map((m) => {
            const mine = m.role === "CUSTOMER";

            if (m.message_type === "VERDICT" || m.message_type === "CLOSURE") {
              const key = m.payload?.status || m.payload?.decision || "CLOSED";
              const style = VERDICT_STYLES[key] ?? VERDICT_STYLES.CLOSED;
              const refund = parseFloat(m.payload?.refund_amount ?? "0");
              return (
                <BotSlot key={m.id}>
                  <div className={`rounded-2xl border p-4 ${style.className}`}>
                    <div className="flex items-center gap-2 font-bold text-sm">
                      {style.icon} {style.title}
                    </div>
                    <p className="text-[13px] mt-2 leading-relaxed opacity-90">{m.content}</p>
                    {refund > 0 && (
                      <div className="mt-2.5 text-base font-extrabold">₹{refund.toFixed(2)} refunded</div>
                    )}
                    {m.payload?.complaint_number && (
                      <div className="mt-2 text-[11px] opacity-70">
                        Reference {m.payload.complaint_number}
                      </div>
                    )}
                    {m.payload?.complaint_id && (
                      <VerdictReasoning complaintId={m.payload.complaint_id} />
                    )}
                  </div>
                </BotSlot>
              );
            }

            return (
              <div key={m.id} className={`flex gap-2 ${mine ? "flex-row-reverse" : ""}`}>
                <div className={`w-7 h-7 rounded-full flex items-center justify-center shrink-0 ${
                  mine ? "bg-olive-light/40 text-olive-dark" : "bg-olive-dark text-cream-white"
                }`}>
                  {mine ? <UserIcon className="w-3.5 h-3.5" /> : <Bot className="w-3.5 h-3.5" />}
                </div>
                <div className={`max-w-[85%] sm:max-w-[70%] rounded-2xl px-3.5 py-2.5 text-[13px] leading-relaxed ${
                  mine
                    ? "bg-olive-dark text-cream-white rounded-tr-sm"
                    : "bg-cream-ivory border border-olive-sage/60 text-text-primary rounded-tl-sm"
                }`}>
                  {m.content}
                </div>
              </div>
            );
          })}

          {/* Whatever the bot is asking for, on the bot's side */}
          {conversation && !ended && !busy && (
            <>
              {step === "AWAITING_CATEGORY" && (
                <BotSlot>
                  <div className="space-y-2">
                    {(lastBot?.payload?.options ?? []).map((o: any) => (
                      <button
                        key={o.value}
                        onClick={() => send({ category: o.value })}
                        className="w-full text-left px-3.5 py-2.5 text-[13px] font-semibold rounded-2xl border border-olive-sage bg-cream-ivory hover:border-olive-dark hover:bg-olive-sage/20 transition"
                      >
                        {o.label}
                      </button>
                    ))}
                  </div>
                </BotSlot>
              )}

              {step === "AWAITING_ITEM" && (
                <BotSlot>
                  <div className="space-y-2">
                    {(lastBot?.payload?.options ?? []).map((o: any) => (
                      <button
                        key={o.value}
                        onClick={() => send({ order_item_id: o.value })}
                        className="w-full text-left px-3.5 py-2.5 text-[13px] rounded-2xl border border-olive-sage bg-cream-ivory hover:border-olive-dark hover:bg-olive-sage/20 transition"
                      >
                        <span className="font-semibold">{o.label}</span>
                        {o.excluded?.length > 0 && (
                          <span className="block text-[11px] text-feedback-error mt-0.5">
                            ordered without {o.excluded.join(", ")}
                          </span>
                        )}
                      </button>
                    ))}
                    <button
                      onClick={() => send({})}
                      className="w-full px-3.5 py-2 text-[12px] text-text-muted rounded-2xl border border-dashed border-olive-sage hover:border-olive-dark transition"
                    >
                      It affects the whole order
                    </button>
                  </div>
                </BotSlot>
              )}

              {step === "AWAITING_PHOTO" && (
                <BotSlot>
                  <TimedCamera
                    key={retakeCount}
                    windowSeconds={conversation.capture_window_seconds}
                    onRequestToken={requestToken}
                    onCapture={submitPhoto}
                    onExpire={handleExpiry}
                    devUploadEnabled={devUpload}
                    busy={busy}
                  />
                </BotSlot>
              )}
            </>
          )}

          {busy && (
            <BotSlot>
              <div className="flex items-center gap-2 text-[12px] text-text-muted py-1">
                <Loader2 className="w-3.5 h-3.5 animate-spin" /> Checking…
              </div>
            </BotSlot>
          )}

          {error && (
            <BotSlot>
              <div className="rounded-2xl bg-red-50 border border-feedback-error/30 p-3 text-[12px] text-feedback-error flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            </BotSlot>
          )}

          <div ref={endRef} className="h-2" />
        </div>
      </div>

      {/* Composer */}
      {conversation && !ended && awaitingText && (
        <div className="border-t border-olive-sage/60 bg-cream-ivory shrink-0">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!draft.trim() || busy) return;
              const text = draft.trim();
              setDraft("");
              send({ text });
            }}
            className="max-w-3xl mx-auto w-full px-4 py-3 flex items-end gap-2"
          >
            <textarea
              rows={1}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  if (draft.trim() && !busy) {
                    const text = draft.trim();
                    setDraft("");
                    send({ text });
                  }
                }
              }}
              placeholder="Tell us what happened…"
              disabled={busy}
              className="flex-1 p-3 text-[13px] bg-cream-white border border-olive-sage rounded-2xl resize-none focus:outline-none focus:ring-2 focus:ring-olive-light disabled:opacity-50"
            />
            <button
              type="submit"
              disabled={busy || !draft.trim()}
              className="p-3 bg-olive-dark text-white rounded-2xl shadow hover:bg-olive-dark/90 transition disabled:opacity-40 shrink-0"
              aria-label="Send"
            >
              <Send className="w-4 h-4" />
            </button>
          </form>
        </div>
      )}

      {conversation && ended && (
        <div className="border-t border-olive-sage/60 bg-cream-ivory shrink-0">
          <div className="max-w-3xl mx-auto w-full px-4 py-3">
            <button
              onClick={onClose}
              className="w-full py-3 bg-olive-dark text-white text-sm font-bold rounded-2xl hover:bg-olive-dark/90 transition"
            >
              Done
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
