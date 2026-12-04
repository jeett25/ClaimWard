"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Camera, Check, Loader2, Timer, Upload } from "lucide-react";

interface TimedCameraProps {
  windowSeconds: number;
  /** Asks the server to open the capture window. Returns the single-use token. */
  onRequestToken: () => Promise<string>;
  onCapture: (file: File, token: string, source: "CAMERA" | "DEV_UPLOAD") => void;
  /** The window closed without a photo: the complaint ends. */
  onExpire: () => void;
  devUploadEnabled?: boolean;
  busy?: boolean;
}

export default function TimedCamera({
  windowSeconds,
  onRequestToken,
  onCapture,
  onExpire,
  devUploadEnabled = false,
  busy = false,
}: TimedCameraProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const tokenRef = useRef<string | null>(null);
  const expiredRef = useRef(false);

  const [stream, setStream] = useState<MediaStream | null>(null);
  const [phase, setPhase] = useState<"warning" | "opening" | "live" | "expired">("warning");
  const [isReady, setIsReady] = useState(false);
  const [remaining, setRemaining] = useState(windowSeconds);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const release = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    setStream(null);
    setIsReady(false);
  }, []);

  useEffect(() => () => release(), [release]);

  // Attach the stream once the <video> is mounted. Assigning srcObject inside
  // the async open() would hit a null ref, because the element is not rendered
  // until the phase flips to "live".
  useEffect(() => {
    const video = videoRef.current;
    if (!video || !stream) return;

    video.srcObject = stream;
    const ready = () => {
      if (video.videoWidth > 0) setIsReady(true);
    };
    video.addEventListener("loadedmetadata", ready);
    video.addEventListener("playing", ready);
    video.play().catch(() => undefined);

    return () => {
      video.removeEventListener("loadedmetadata", ready);
      video.removeEventListener("playing", ready);
    };
  }, [stream, phase]);

  // The visible countdown. The server holds the authoritative clock; this is
  // only so the customer can see the time going.
  useEffect(() => {
    if (phase !== "live") return;
    const tick = setInterval(() => {
      setRemaining((value) => {
        if (value <= 1) {
          clearInterval(tick);
          if (!expiredRef.current) {
            expiredRef.current = true;
            release();
            setPhase("expired");
            onExpire();
          }
          return 0;
        }
        return value - 1;
      });
    }, 1000);
    return () => clearInterval(tick);
  }, [phase, onExpire, release]);

  const open = async () => {
    setErrorMsg(null);
    setPhase("opening");
    try {
      const token = await onRequestToken();
      tokenRef.current = token;

      const media = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      streamRef.current = media;
      setStream(media);
      setRemaining(windowSeconds);
      setPhase("live");
    } catch (err: any) {
      release();
      setPhase("warning");
      setErrorMsg(
        err?.name === "NotAllowedError"
          ? "Camera permission was denied. Please allow camera access and try again."
          : err?.name === "NotFoundError"
          ? "No camera was found on this device."
          : err?.message || "The camera could not be opened."
      );
    }
  };

  const snap = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    const token = tokenRef.current;
    if (!video || !canvas || !token) return;

    const width = video.videoWidth;
    const height = video.videoHeight;
    if (!width || !height) {
      setErrorMsg("The camera is still starting. Try again in a moment.");
      return;
    }

    canvas.width = width;
    canvas.height = height;
    canvas.getContext("2d")?.drawImage(video, 0, 0, width, height);

    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setErrorMsg("The photo could not be saved. Please try again.");
          return;
        }
        expiredRef.current = true; // stop the countdown firing after capture
        release();
        onCapture(new File([blob], `complaint_${Date.now()}.jpg`, { type: "image/jpeg" }), token, "CAMERA");
      },
      "image/jpeg",
      0.92
    );
  };

  const devUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const token = tokenRef.current ?? (await onRequestToken());
      tokenRef.current = token;
      onCapture(file, token, "DEV_UPLOAD");
    } catch {
      setErrorMsg("The capture window could not be opened.");
    }
  };

  const urgent = remaining <= 10;

  // The countdown is informative, not theatrical. A customer who panics takes
  // a worse photograph, and a worse photograph is the thing most likely to
  // cost them the attempt. So urgency changes one border and one figure, and
  // nothing pulses.
  return (
    <div className="rounded-l border border-rule bg-paper-raised overflow-hidden">
      {phase === "warning" && (
        <div className="p-m space-y-s">
          <h3 className="font-display text-2xl text-ink inline-flex items-center gap-2xs">
            <Timer aria-hidden={true} className="w-5 h-5 text-forest" />
            One photograph, {windowSeconds} seconds
          </h3>

          <p className="text-ink-muted">
            The clock starts when the camera opens, and it is held by the
            server rather than by this page. Have the food or the package in
            front of you before you begin.
          </p>

          <ul className="space-y-2xs text-ink-muted">
            <li className="flex gap-2xs">
              <Check aria-hidden={true} className="w-4 h-4 mt-1 shrink-0 text-forest" />
              Good light, and the whole item in the frame.
            </li>
            <li className="flex gap-2xs">
              <Check aria-hidden={true} className="w-4 h-4 mt-1 shrink-0 text-forest" />
              Hold still. A blurred photograph earns a retake, not a refusal.
            </li>
            <li className="flex gap-2xs">
              <Check aria-hidden={true} className="w-4 h-4 mt-1 shrink-0 text-forest" />
              Photograph what arrived, as it arrived.
            </li>
          </ul>

          <button
            type="button"
            onClick={open}
            className="w-full h-12 rounded-m bg-forest text-paper font-medium whitespace-nowrap
                       inline-flex items-center justify-center gap-2xs
                       transition-colors duration-150 ease-out
                       hover:bg-forest-soft active:bg-forest-deep"
          >
            <Camera aria-hidden={true} className="w-5 h-5" />
            I am ready
          </button>

          {devUploadEnabled && (
            <div className="pt-s border-t border-rule">
              <label className="inline-flex items-center gap-2xs text-ink-muted cursor-pointer">
                <Upload aria-hidden={true} className="w-4 h-4" />
                Development only: choose an image from this device
                <input
                  type="file"
                  accept="image/*"
                  onChange={devUpload}
                  className="sr-only"
                />
              </label>
            </div>
          )}

          {errorMsg && (
            <p
              role="alert"
              className="rounded-m border border-outcome-danger p-s text-outcome-danger
                         flex items-start gap-2xs"
            >
              <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
              <span>{errorMsg}</span>
            </p>
          )}
        </div>
      )}

      {phase === "opening" && (
        <p className="p-xl flex flex-col items-center gap-2xs text-ink-muted">
          <Loader2 aria-hidden={true} className="w-6 h-6 motion-safe:animate-spin" />
          Opening the camera
        </p>
      )}

      {phase === "live" && (
        <div>
          <div
            className={`flex items-center justify-between px-s py-2xs border-b-2 ${
              urgent ? "border-outcome-danger bg-paper" : "border-forest bg-paper"
            }`}
          >
            <span className="inline-flex items-center gap-2xs text-ink-muted">
              <Timer aria-hidden={true} className="w-4 h-4" />
              Time remaining
            </span>
            <span
              className={`figure-mono text-2xl ${
                urgent ? "text-outcome-danger" : "text-ink"
              }`}
              aria-live="polite"
            >
              {remaining}s
            </span>
          </div>

          <div className="relative aspect-video bg-forest-deep">
            {/* No poster. This is a live getUserMedia stream, not a clip:
                there is no first frame to show before it starts, and the
                "starting" state below covers the gap. */}
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              aria-label="The live camera view"
              className="w-full h-full object-cover"
            />
            {!isReady && (
              <p className="absolute inset-0 flex flex-col items-center justify-center gap-2xs text-paper/80">
                <Loader2 aria-hidden={true} className="w-6 h-6 motion-safe:animate-spin" />
                Starting the camera
              </p>
            )}
          </div>

          {errorMsg && (
            <p role="alert" className="px-s py-2xs text-outcome-danger flex items-center gap-2xs">
              <AlertTriangle aria-hidden={true} className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </p>
          )}

          <div className="p-s">
            <button
              type="button"
              onClick={snap}
              disabled={!isReady || busy}
              className="w-full h-14 rounded-m bg-decision text-decision-ink font-medium
                         whitespace-nowrap inline-flex items-center justify-center gap-2xs
                         transition-opacity duration-150 ease-out
                         hover:opacity-90 active:opacity-80
                         disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Camera aria-hidden={true} className="w-5 h-5" />
              {busy ? "Checking your photograph" : isReady ? "Take the photograph" : "Preparing"}
            </button>
          </div>
        </div>
      )}

      {phase === "expired" && (
        <div className="p-m space-y-2xs">
          <h3 className="font-display text-2xl text-ink inline-flex items-center gap-2xs">
            <AlertTriangle aria-hidden={true} className="w-5 h-5 text-outcome-danger" />
            Time ran out
          </h3>
          <p className="text-ink-muted">
            This complaint has been closed. Nothing was held against you, and
            you can raise a new one whenever you are ready.
          </p>
        </div>
      )}

      <canvas ref={canvasRef} className="hidden" aria-hidden="true" />
    </div>
  );
}
