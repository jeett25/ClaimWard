"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bug,
  Check,
  CheckCircle2,
  Clock,
  Droplet,
  HelpCircle,
  Heart,
  Info,
  Loader2,
  PackageX,
  Send,
  ShieldAlert,
  X,
  XCircle,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { apiFetch } from "@/lib/api";
import TimedCamera from "./TimedCamera";
import VerdictReasoning from "./VerdictReasoning";
import StepRail, { railIndex } from "./chat/StepRail";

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
  complaint?: {
    id: string;
    complaint_number: string;
    status: string;
    closure_reason?: string;
  };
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

/**
 * How each verdict is presented.
 *
 * `tone` decides the surface. Purple is used for exactly one of these, the
 * decision that moves money, because across this site purple means the system
 * has committed to something. Spending it on every outcome would make it mean
 * nothing.
 */
const VERDICT_STYLES: Record<
  string,
  { icon: LucideIcon; title: string; tone: "paid" | "good" | "refused" | "human" | "closed" }
> = {
  APPROVED: { icon: CheckCircle2, title: "Complaint upheld", tone: "paid" },
  RESOLVED: { icon: CheckCircle2, title: "Refund processed", tone: "paid" },
  GOODWILL_RESOLVED: { icon: Heart, title: "Raised with the restaurant", tone: "good" },
  REJECTED: { icon: XCircle, title: "Complaint not upheld", tone: "refused" },
  ESCALATED: { icon: ShieldAlert, title: "Sent to a specialist", tone: "human" },
  MANUAL_REVIEW: { icon: ShieldAlert, title: "Under review", tone: "human" },
  CLOSED: { icon: Clock, title: "Complaint closed", tone: "closed" },
  // Nothing was ever opened on this path, so "Complaint closed" would be
  // wrong, and it must not read as a rejection either, because no claim was
  // judged. See `_decline_out_of_scope`.
  OUT_OF_SCOPE: { icon: Info, title: "Not something I can check", tone: "closed" },
};

const VERDICT_TONES: Record<string, string> = {
  paid: "border-decision bg-decision-soft",
  good: "border-outcome-warn bg-paper-raised",
  refused: "border-outcome-danger bg-paper-raised",
  human: "border-forest bg-paper-raised",
  closed: "border-rule-strong bg-paper-raised",
};

/**
 * What each grievance means, in the customer's terms.
 *
 * Keyed by the server's own category values. The label shown is always the
 * server's, so the two cannot drift; only the icon and the plain-English
 * gloss live here.
 */
const CATEGORY_META: Record<string, { icon: LucideIcon; hint: string }> = {
  MISSING_FOOD_ITEM: {
    icon: PackageX,
    hint: "Something you ordered did not arrive, or less of it came than you paid for.",
  },
  FOOD_SPILLAGE: {
    icon: Droplet,
    hint: "It leaked, tipped over or came apart on the way to you.",
  },
  FOREIGN_OBJECT: {
    icon: Bug,
    hint: "An insect, or something else that has no business being in food.",
  },
  OTHER: {
    icon: HelpCircle,
    hint: "Describe it and I will work out which check applies, if one does.",
  },
};

/** Sentinel for "it affects the whole order", which sends no order_item_id. */
const WHOLE_ORDER = "__WHOLE_ORDER__";

/** Anything the bot offers sits on the bot's side, under its mark. */
function BotSlot({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex gap-s">
      <div className="w-8 shrink-0" aria-hidden="true" />
      <div className="w-full min-w-0">{children}</div>
    </div>
  );
}

/** The assistant's mark. A shield, the same one the product is named for. */
function BotMark({ className = "" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 64 64"
      aria-hidden="true"
      focusable="false"
      className={className}
      fill="none"
    >
      <path
        d="M12 11 H52 V34 C52 45.5 43.5 53.5 32 57.5 C20.5 53.5 12 45.5 12 34 Z"
        stroke="currentColor"
        strokeWidth="5"
        strokeLinejoin="round"
      />
      <circle cx="23" cy="31" r="4.4" fill="currentColor" />
      <circle cx="32" cy="31" r="4.4" fill="currentColor" />
      <circle cx="41" cy="31" r="4.4" fill="currentColor" />
    </svg>
  );
}

export default function ComplaintChat({
  orderId,
  orderNumber,
  resumeConversationId,
  onClose,
  onFinished,
}: ComplaintChatProps) {
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [devUpload, setDevUpload] = useState(false);
  const [confirmingClose, setConfirmingClose] = useState(false);
  // Which line the complaint is about, held until the description is written so
  // both can be submitted in one reply. `WHOLE_ORDER` is a distinct choice, not
  // the absence of one: "nothing chosen yet" must keep the button disabled.
  const [itemChoice, setItemChoice] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    (async () => {
      try {
        const cfg = await apiFetch<{ dev_upload_enabled: boolean }>(
          "/system/client-config"
        );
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
      setConversation(
        await apiFetch<Conversation>(
          `/customer/chat/${conversation.conversation_id}/reply`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        )
      );
    } catch (err: any) {
      setError(err.message || "That could not be sent.");
    } finally {
      setBusy(false);
    }
  };

  const requestToken = async (): Promise<string> => {
    const res = await apiFetch<{ capture_token: string }>(
      `/customer/chat/${conversation!.conversation_id}/capture-token`,
      { method: "POST" }
    );
    return res.capture_token;
  };

  const submitPhoto = async (
    file: File,
    token: string,
    source: "CAMERA" | "DEV_UPLOAD"
  ) => {
    if (!conversation) return;
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("photo", file);
      form.append("capture_token", token);
      form.append("capture_source", source);
      setConversation(
        await apiFetch<Conversation>(
          `/customer/chat/${conversation.conversation_id}/photo`,
          { method: "POST", body: form }
        )
      );
      onFinished();
    } catch (err: any) {
      setError(err.message || "The photo could not be submitted.");
      try {
        setConversation(
          await apiFetch<Conversation>(
            `/customer/chat/${conversation.conversation_id}`
          )
        );
      } catch {
        /* keep what we have */
      }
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
      form.append(
        "photo",
        new File([new Blob()], "expired.jpg", { type: "image/jpeg" })
      );
      form.append("capture_token", "expired");
      await apiFetch(`/customer/chat/${conversation.conversation_id}/photo`, {
        method: "POST",
        body: form,
      });
    } catch {
      /* expected: the server returns 410 */
    }
    try {
      setConversation(
        await apiFetch<Conversation>(
          `/customer/chat/${conversation.conversation_id}`
        )
      );
    } catch {
      /* keep what we have */
    }
    onFinished();
  };

  const lastBot = [...(conversation?.messages ?? [])]
    .reverse()
    .find((m) => m.role === "BOT");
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
  // is there, so say so rather than letting it disappear silently.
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

  const current = railIndex(step, ended);

  return (
    <div className="fixed inset-0 z-50 bg-paper flex flex-col">
      <header className="bg-forest text-paper shrink-0">
        <div className="max-w-3xl mx-auto w-full px-s sm:px-m py-s flex items-center justify-between gap-s">
          <div className="flex items-center gap-2xs min-w-0">
            <BotMark className="w-7 h-7 shrink-0 text-paper" />
            <div className="min-w-0">
              <p className="font-display text-lg leading-tight truncate">
                Complaint assistant
              </p>
              <p className="figure-mono text-sm text-paper/70 truncate">
                Order {orderNumber}
              </p>
            </div>
          </div>
          <button
            onClick={requestClose}
            className="shrink-0 p-2xs rounded-m transition-colors duration-150 ease-out
                       hover:bg-forest-deep active:bg-forest-deep"
          >
            <X aria-hidden={true} className="w-5 h-5" />
            <span className="sr-only">Close the assistant</span>
          </button>
        </div>
        <div className="max-w-3xl mx-auto w-full px-s sm:px-m pb-s overflow-x-auto">
          <StepRail current={current} />
        </div>
      </header>

      <div className="flex-1 overflow-y-auto">
        <div className="max-w-3xl mx-auto w-full px-s sm:px-m py-m space-y-s">
          {!conversation && !error && (
            <p className="flex items-center justify-center gap-2xs py-2xl text-ink-muted">
              <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
              Starting
            </p>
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
              const Icon = style.icon;
              const refund = parseFloat(m.payload?.refund_amount ?? "0");
              return (
                <BotSlot key={m.id}>
                  <section
                    className={`rounded-l border-2 p-m ${VERDICT_TONES[style.tone]}`}
                  >
                    <h2 className="font-display text-2xl text-ink inline-flex items-center gap-2xs">
                      <Icon aria-hidden={true} className="w-5 h-5" />
                      {style.title}
                    </h2>
                    <p className="mt-2xs text-ink-muted">{m.content}</p>

                    {refund > 0 && (
                      <p className="mt-s">
                        <span className="figure-mono text-3xl text-ink">
                          ₹{refund.toFixed(2)}
                        </span>{" "}
                        <span className="text-ink-muted">refunded</span>
                      </p>
                    )}

                    {m.payload?.complaint_number && (
                      <p className="mt-s figure-mono text-sm text-ink-muted">
                        {m.payload.complaint_number}
                      </p>
                    )}

                    {m.payload?.complaint_id && (
                      <VerdictReasoning complaintId={m.payload.complaint_id} />
                    )}
                  </section>
                </BotSlot>
              );
            }

            return (
              <div
                key={m.id}
                className={`flex gap-s ${mine ? "flex-row-reverse" : ""}`}
              >
                {mine ? (
                  <div className="w-8 shrink-0" aria-hidden="true" />
                ) : (
                  <BotMark className="w-8 h-8 shrink-0 text-forest" />
                )}
                <div
                  className={`max-w-[85%] sm:max-w-[72%] rounded-l px-s py-2xs ${
                    mine
                      ? "bg-forest text-paper"
                      : "bg-paper-raised border border-rule text-ink"
                  }`}
                >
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
                  <div className="grid gap-2xs sm:grid-cols-2">
                    {(lastBot?.payload?.options ?? []).map((o: any) => {
                      const meta = CATEGORY_META[o.value] ?? CATEGORY_META.OTHER;
                      const Icon = meta.icon;
                      return (
                        <button
                          key={o.value}
                          onClick={() => send({ category: o.value })}
                          className="text-left p-s rounded-l border border-rule bg-paper-raised
                                     transition-colors duration-150 ease-out
                                     hover:border-forest active:bg-paper-sunken"
                        >
                          <span className="inline-flex items-center gap-2xs font-medium text-ink">
                            <Icon aria-hidden={true} className="w-5 h-5 text-forest" />
                            {o.label}
                          </span>
                          <span className="block mt-3xs text-sm text-ink-muted">
                            {meta.hint}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </BotSlot>
              )}

              {/* The dish and the description on one screen, submitted
                  together. Selecting an item no longer sends on its own: the
                  description is required, so sending early would strand the
                  customer on a step with nothing to do. */}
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
                    className="rounded-l border border-rule bg-paper-raised p-s space-y-2xs"
                  >
                    <fieldset>
                      <legend className="font-medium text-ink mb-2xs">
                        Which part of the order?
                      </legend>

                      <div className="space-y-2xs">
                        {(lastBot?.payload?.options ?? []).map((o: any) => {
                          const chosen = itemChoice === o.value;
                          return (
                            <button
                              key={o.value}
                              type="button"
                              onClick={() => setItemChoice(o.value)}
                              aria-pressed={chosen}
                              className={`w-full text-left px-s py-2xs rounded-m border
                                          transition-colors duration-150 ease-out
                                          flex items-start gap-2xs ${
                                            chosen
                                              ? "border-forest bg-paper-sunken"
                                              : "border-rule bg-paper hover:border-forest"
                                          }`}
                            >
                              <span
                                aria-hidden="true"
                                className={`mt-1 grid place-items-center w-4 h-4 shrink-0 rounded-full border ${
                                  chosen
                                    ? "bg-forest border-forest text-paper"
                                    : "border-ink-faint"
                                }`}
                              >
                                {chosen && <Check className="w-3 h-3" />}
                              </span>
                              <span className="min-w-0">
                                <span className="block text-ink">{o.label}</span>
                                {o.excluded?.length > 0 && (
                                  <span className="block text-sm text-outcome-warn">
                                    ordered without {o.excluded.join(", ")}
                                  </span>
                                )}
                              </span>
                            </button>
                          );
                        })}

                        <button
                          type="button"
                          onClick={() => setItemChoice(WHOLE_ORDER)}
                          aria-pressed={itemChoice === WHOLE_ORDER}
                          className={`w-full text-left px-s py-2xs rounded-m border border-dashed
                                      whitespace-nowrap transition-colors duration-150 ease-out ${
                                        itemChoice === WHOLE_ORDER
                                          ? "border-forest bg-paper-sunken text-ink"
                                          : "border-rule-strong text-ink-muted hover:border-forest"
                                      }`}
                        >
                          The whole order
                        </button>
                      </div>
                    </fieldset>

                    <div className="pt-2xs">
                      <label
                        htmlFor="complaint-description"
                        className="block font-medium text-ink mb-2xs"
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
                        placeholder="In your own words. For example: only two of the three burgers arrived."
                        className="w-full p-s bg-paper border border-ink-faint rounded-m resize-y
                                   text-ink placeholder:text-ink-faint
                                   focus:outline-none focus-visible:outline-none
                                   disabled:opacity-50"
                      />
                      <button
                        type="submit"
                        disabled={!canSubmitItem}
                        className="mt-2xs w-full h-12 rounded-m bg-forest text-paper font-medium
                                   whitespace-nowrap transition-colors duration-150 ease-out
                                   hover:bg-forest-soft active:bg-forest-deep
                                   disabled:opacity-50 disabled:cursor-not-allowed"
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

              {/* Section 7: a retry "may correct its description".
                  `process_retry_photo` has always applied one; until recently
                  no step offered the customer a way to give it. Optional,
                  because the description already exists from the first
                  attempt. The photograph is what the retry is really for. */}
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
                    className="rounded-l border border-rule bg-paper-raised p-s"
                  >
                    <label
                      htmlFor="retry-description"
                      className="block font-medium text-ink"
                    >
                      Anything to add before you retake it?
                    </label>
                    <p className="text-sm text-ink-muted mb-2xs">
                      Optional. Your first description still stands.
                    </p>
                    <textarea
                      id="retry-description"
                      rows={2}
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      maxLength={2000}
                      disabled={busy}
                      placeholder="If the first description was unclear, you can add to it here."
                      className="w-full p-s bg-paper border border-ink-faint rounded-m resize-y
                                 text-ink placeholder:text-ink-faint
                                 focus:outline-none focus-visible:outline-none
                                 disabled:opacity-50"
                    />
                    <button
                      type="submit"
                      disabled={busy || !draft.trim()}
                      className="mt-2xs px-s h-11 rounded-m border border-forest text-forest font-medium
                                 whitespace-nowrap transition-colors duration-150 ease-out
                                 hover:bg-paper-sunken active:bg-paper-sunken
                                 disabled:opacity-50 disabled:cursor-not-allowed"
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
              <p className="inline-flex items-center gap-2xs text-ink-muted">
                <Loader2 aria-hidden={true} className="w-4 h-4 motion-safe:animate-spin" />
                Checking
              </p>
            </BotSlot>
          )}

          {error && (
            <BotSlot>
              <p
                role="alert"
                className="rounded-m border border-outcome-danger bg-paper-raised p-s
                           text-outcome-danger flex items-start gap-2xs"
              >
                <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
                <span>{error}</span>
              </p>
            </BotSlot>
          )}

          <div ref={endRef} className="h-2" />
        </div>
      </div>

      {conversation && !ended && awaitingText && (
        <div className="border-t border-rule bg-paper-raised shrink-0">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!draft.trim() || busy) return;
              const text = draft.trim();
              setDraft("");
              send({ text });
            }}
            className="max-w-3xl mx-auto w-full px-s sm:px-m py-s flex items-end gap-2xs"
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
              placeholder="Tell me what happened"
              disabled={busy}
              aria-label="Your reply"
              className="flex-1 min-w-0 p-s bg-paper border border-ink-faint rounded-m resize-none
                         text-ink placeholder:text-ink-faint
                         focus:outline-none focus-visible:outline-none disabled:opacity-50"
            />
            <button
              type="submit"
              disabled={busy || !draft.trim()}
              className="shrink-0 h-12 w-12 grid place-items-center rounded-m bg-forest text-paper
                         transition-colors duration-150 ease-out
                         hover:bg-forest-soft active:bg-forest-deep
                         disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Send aria-hidden={true} className="w-5 h-5" />
              <span className="sr-only">Send</span>
            </button>
          </form>
        </div>
      )}

      {conversation && ended && (
        <div className="border-t border-rule bg-paper-raised shrink-0">
          <div className="max-w-3xl mx-auto w-full px-s sm:px-m py-s">
            <button
              onClick={onClose}
              className="w-full h-12 rounded-m bg-forest text-paper font-medium whitespace-nowrap
                         transition-colors duration-150 ease-out
                         hover:bg-forest-soft active:bg-forest-deep"
            >
              Done
            </button>
          </div>
        </div>
      )}

      {confirmingClose && (
        <div
          className="absolute inset-0 z-10 bg-forest-deep/70 flex items-end sm:items-center justify-center p-s"
          role="dialog"
          aria-modal="true"
          aria-labelledby="leave-complaint-title"
        >
          <div className="w-full max-w-md bg-paper rounded-l border border-rule p-m">
            <h2
              id="leave-complaint-title"
              className="font-display text-2xl text-ink inline-flex items-center gap-2xs"
            >
              <AlertTriangle aria-hidden={true} className="w-5 h-5 text-outcome-warn" />
              You have one attempt left
            </h2>
            <p className="mt-2xs text-ink-muted">
              This complaint will not be decided until you take the second
              photograph. You can come back to it from the order at any time.
            </p>
            <div className="mt-m flex flex-col sm:flex-row gap-2xs">
              <button
                onClick={() => setConfirmingClose(false)}
                className="flex-1 h-12 rounded-m bg-forest text-paper font-medium whitespace-nowrap
                           transition-colors duration-150 ease-out
                           hover:bg-forest-soft active:bg-forest-deep"
              >
                Stay and finish it
              </button>
              <button
                onClick={() => {
                  setConfirmingClose(false);
                  onClose();
                }}
                className="h-12 px-m rounded-m border border-rule text-ink-muted whitespace-nowrap
                           transition-colors duration-150 ease-out
                           hover:border-forest active:bg-paper-sunken"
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
