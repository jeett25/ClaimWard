"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Bot, User as UserIcon, Send, CheckCircle2, XCircle, AlertTriangle,
  Loader2, Heart, Clock, ShieldAlert, X, Info,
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
  /**
   * An existing conversation to rejoin instead of opening a new one.
   *
   * Required for a retry: the complaint sits in `AWAITING_RETRY`, which is an
   * *open* status, so `/chat/start` would be refused by
   * `complaint_eligibility` ("still being checked"). The customer was promised
   * a second attempt, so the way back is to load the live conversation rather
   * than try to begin another.
   */
  resumeConversationId?: string | null;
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
  // Nothing was ever opened on this path, so "Complaint closed" would be
  // wrong -- and it must not read as a rejection either, because no claim was
  // judged. See `_decline_out_of_scope`.
  OUT_OF_SCOPE: { icon: <Info className="w-5 h-5" />, className: "bg-olive-sage/25 border-olive-sage text-text-primary", title: "Not something I can check" },
};

/** Sentinel for "it affects the whole order", which sends no order_item_id. */
const WHOLE_ORDER = "__WHOLE_ORDER__";

/** Anything the bot offers sits on the bot's side, under its avatar. */
function BotSlot({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <div className="w-7 h-7 shrink-0" aria-hidden />
      <div className="w-full max-w-[85%] sm:max-w-[70%]">{children}</div>
    </div>
  );
}

export default function ComplaintChat({
  orderId, orderNumber, resumeConversationId, onClose, onFinished,
}: ComplaintChatProps) {
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [devUpload, setDevUpload] = useState(false);
  const [confirmingClose, setConfirmingClose] = useState(false);
  // Which line the complaint is about, held until the description is written so
  // both can be submitted in one reply. `WHOLE_ORDER` is a distinct choice, not
  // the absence of one -- "nothing chosen yet" must keep the button disabled.
  const [itemChoice, setItemChoice] = useState<string | null>(null);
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
        setConversation(
          resumeConversationId
            ? await apiFetch<Conversation>(`/customer/chat/${resumeConversationId}`)
            : await apiFetch<Conversation>("/customer/chat/start", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ order_id: orderId }),
              })
        );
      } catch (err: any) {
        setError(err.message || "The assistant could not be started.");
      }
    })();
  }, [orderId, resumeConversationId]);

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
  // The item step has its own textarea, so the bottom composer is only for the
  // follow-up answer. `AWAITING_DESCRIPTION` is kept for a conversation left
  // mid-flight by the older three-step flow, which the server still accepts.
  const awaitingText =
    step === "AWAITING_FOLLOWUP" || step === "AWAITING_DESCRIPTION";

  const canSubmitItem = itemChoice !== null && draft.trim().length > 0 && !busy;

  // An attempt the customer still has, which closing the assistant would walk
  // away from. They can return to it from the order, but only if they know it
  // is there -- so say so rather than letting it disappear silently.
  const retryPending =
    !ended && conversation?.complaint?.status === "AWAITING_RETRY";

  // Confirmed in-app rather than with `window.confirm`: a native dialog blocks
  // the page, cannot be styled to match, and is the pattern being removed
  // elsewhere in the portals.
  const requestClose = () => {
    if (retryPending) {
      setConfirmingClose(true);
      return;
    }
    onClose();
  };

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
            onClick={requestClose}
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
              // An out-of-scope decline is styled by its closure reason: it is
              // neither a verdict nor a closed complaint, since no complaint
              // was created.
              const key =
                m.payload?.closure_reason === "OUT_OF_SCOPE"
                  ? "OUT_OF_SCOPE"
                  : m.payload?.status || m.payload?.decision || "CLOSED";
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

              {/* The dish and the description on one screen, submitted
                  together. Selecting an item no longer sends on its own --
                  the description is required, so sending early would strand
                  the customer on a step with nothing to do. */}
              {step === "AWAITING_ITEM" && (
                <BotSlot>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!canSubmitItem) return;
                      const text = draft.trim();
                      setDraft("");
                      setItemChoice(null);
                      send(
                        itemChoice === WHOLE_ORDER
                          ? { text }
                          : { order_item_id: itemChoice, text }
                      );
                    }}
                    className="space-y-2"
                  >
                    {(lastBot?.payload?.options ?? []).map((o: any) => {
                      const chosen = itemChoice === o.value;
                      return (
                        <button
                          key={o.value}
                          type="button"
                          onClick={() => setItemChoice(o.value)}
                          aria-pressed={chosen}
                          className={`w-full text-left px-3.5 py-2.5 text-[13px] rounded-2xl border transition ${
                            chosen
                              ? "border-olive-dark bg-olive-sage/30 ring-1 ring-olive-dark/20"
                              : "border-olive-sage bg-cream-ivory hover:border-olive-dark hover:bg-olive-sage/20"
                          }`}
                        >
                          <span className="font-semibold">{o.label}</span>
                          {o.excluded?.length > 0 && (
                            <span className="block text-[11px] text-feedback-error mt-0.5">
                              ordered without {o.excluded.join(", ")}
                            </span>
                          )}
                        </button>
                      );
                    })}
                    <button
                      type="button"
                      onClick={() => setItemChoice(WHOLE_ORDER)}
                      aria-pressed={itemChoice === WHOLE_ORDER}
                      className={`w-full px-3.5 py-2 text-[12px] rounded-2xl border border-dashed transition ${
                        itemChoice === WHOLE_ORDER
                          ? "border-olive-dark bg-olive-sage/30 text-text-primary"
                          : "border-olive-sage text-text-muted hover:border-olive-dark"
                      }`}
                    >
                      It affects the whole order
                    </button>

                    <div className="pt-1.5">
                      <label
                        htmlFor="complaint-description"
                        className="block text-[12px] font-semibold text-text-primary mb-1"
                      >
                        What went wrong?
                      </label>
                      <textarea
                        id="complaint-description"
                        rows={3}
                        value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        maxLength={2000}
                        disabled={busy}
                        placeholder="Tell us in your own words — for example, one of the three burgers never arrived."
                        className="w-full p-3 text-[13px] bg-cream-white border border-olive-sage rounded-2xl resize-y focus:outline-none focus:ring-2 focus:ring-olive-light disabled:opacity-50"
                      />
                      <button
                        type="submit"
                        disabled={!canSubmitItem}
                        className="mt-2 w-full py-2.5 bg-olive-dark text-white text-xs font-bold rounded-2xl shadow hover:bg-olive-dark/90 transition disabled:opacity-40"
                      >
                        {itemChoice === null
                          ? "Choose what was affected"
                          : !draft.trim()
                          ? "Add a short description"
                          : "Continue"}
                      </button>
                    </div>
                  </form>
                </BotSlot>
              )}

              {/* §7: a retry "may correct its description".
                  `process_retry_photo` has always applied one; until now no
                  step offered the customer a way to give it. Optional, because
                  the description already exists from the first attempt — the
                  photo is what the retry is really for. */}
              {step === "AWAITING_PHOTO" && retryPending && (
                <BotSlot>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const text = draft.trim();
                      if (!text || busy) return;
                      setDraft("");
                      send({ text });
                    }}
                    className="mb-2"
                  >
                    <label
                      htmlFor="retry-description"
                      className="block text-[12px] font-semibold text-text-primary mb-1"
                    >
                      Anything to add before you retake it?{" "}
                      <span className="font-normal text-text-muted">(optional)</span>
                    </label>
                    <textarea
                      id="retry-description"
                      rows={2}
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      maxLength={2000}
                      disabled={busy}
                      placeholder="If your first description was unclear, you can add to it here."
                      className="w-full p-3 text-[13px] bg-cream-white border border-olive-sage rounded-2xl resize-y focus:outline-none focus:ring-2 focus:ring-olive-light disabled:opacity-50"
                    />
                    <button
                      type="submit"
                      disabled={busy || !draft.trim()}
                      className="mt-1.5 px-4 py-2 text-[11px] font-bold rounded-xl border border-olive-sage bg-cream-ivory hover:border-olive-dark transition disabled:opacity-40"
                    >
                      Add this detail
                    </button>
                  </form>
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

      {/* Leaving an attempt behind */}
      {confirmingClose && (
        <div
          className="absolute inset-0 z-10 bg-text-primary/50 flex items-end sm:items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="leave-complaint-title"
        >
          <div className="w-full max-w-sm bg-cream-white rounded-2xl shadow-xl p-5 space-y-3">
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="w-5 h-5 text-amber-700 shrink-0 mt-0.5" />
              <div>
                <h2
                  id="leave-complaint-title"
                  className="text-sm font-bold text-text-primary"
                >
                  You have one attempt left
                </h2>
                <p className="text-[12px] text-text-muted mt-1 leading-relaxed">
                  This complaint will not be decided until you take the second
                  photo. You can come back to it from the order at any time.
                </p>
              </div>
            </div>
            <div className="flex flex-col sm:flex-row gap-2 pt-1">
              <button
                onClick={() => setConfirmingClose(false)}
                className="flex-1 py-2.5 bg-olive-dark text-white text-xs font-bold rounded-xl hover:bg-olive-dark/90 transition"
              >
                Stay and finish it
              </button>
              <button
                onClick={() => {
                  setConfirmingClose(false);
                  onClose();
                }}
                className="px-4 py-2.5 text-xs font-semibold text-text-muted rounded-xl border border-olive-sage hover:border-olive-dark transition"
              >
                Leave for now
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
