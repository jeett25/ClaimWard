"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Camera, AlertTriangle, Loader2, Timer, Upload } from "lucide-react";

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

  return (
    <div className="rounded-xl border border-olive-sage/60 bg-cream-white overflow-hidden">
      {phase === "warning" && (
        <div className="p-4 space-y-3 text-center">
          <div className="w-11 h-11 mx-auto rounded-full bg-olive-light/25 flex items-center justify-center text-olive-dark">
            <Timer className="w-5 h-5" />
          </div>
          <div>
            <p className="text-sm font-semibold text-text-primary">
              You will have {windowSeconds} seconds to take the photo
            </p>
            <p className="text-[11px] text-text-muted mt-1 leading-relaxed">
              The timer starts the moment the camera opens. If it runs out, this
              complaint is cancelled and you would need to start again. Have the
              food or package in front of you before you begin.
            </p>
          </div>
          <button
            type="button"
            onClick={open}
            className="px-5 py-2.5 bg-olive-dark text-white text-xs font-bold rounded-xl shadow hover:bg-olive-dark/90 transition inline-flex items-center gap-2"
          >
            <Camera className="w-4 h-4" /> I&apos;m ready — open the camera
          </button>

          {devUploadEnabled && (
            <div className="pt-2 mt-1 border-t border-olive-sage/40">
              <label className="inline-flex items-center gap-1.5 text-[11px] text-text-muted cursor-pointer hover:text-text-primary">
                <Upload className="w-3 h-3" />
                Development only: choose an image from this device
                <input type="file" accept="image/*" onChange={devUpload} className="hidden" />
              </label>
            </div>
          )}

          {errorMsg && (
            <div className="text-[11px] text-feedback-error bg-red-50 p-2 rounded-lg flex items-center gap-1.5 justify-center">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}
        </div>
      )}

      {phase === "opening" && (
        <div className="p-8 flex flex-col items-center gap-2 text-text-muted text-xs">
          <Loader2 className="w-6 h-6 animate-spin" />
          Opening the camera…
        </div>
      )}

      {phase === "live" && (
        <div>
          <div
            className={`flex items-center justify-between px-3 py-2 text-xs font-bold ${
              urgent ? "bg-feedback-error text-white" : "bg-olive-dark text-cream-white"
            }`}
          >
            <span className="flex items-center gap-1.5">
              <Timer className="w-3.5 h-3.5" /> Time remaining
            </span>
            <span className="tabular-nums text-sm">{remaining}s</span>
          </div>

          <div className="relative aspect-video bg-black">
            <video ref={videoRef} autoPlay playsInline muted className="w-full h-full object-cover" />
            {!isReady && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-cream-white/80 text-xs">
                <Loader2 className="w-6 h-6 animate-spin" />
                Starting camera…
              </div>
            )}
          </div>

          {errorMsg && (
            <div className="px-3 py-2 text-[11px] text-feedback-error bg-red-50 flex items-center gap-1.5">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="p-3">
            <button
              type="button"
              onClick={snap}
              disabled={!isReady || busy}
              className="w-full py-3 bg-feedback-success text-white text-sm font-bold rounded-xl shadow hover:bg-feedback-success/90 transition disabled:opacity-50 inline-flex items-center justify-center gap-2"
            >
              <Camera className="w-4 h-4" />
              {busy ? "Checking your photo…" : isReady ? "Take the photo" : "Preparing…"}
            </button>
          </div>
        </div>
      )}

      {phase === "expired" && (
        <div className="p-5 text-center space-y-2">
          <AlertTriangle className="w-7 h-7 mx-auto text-feedback-error" />
          <p className="text-sm font-semibold text-text-primary">Time ran out</p>
          <p className="text-[11px] text-text-muted">
            This complaint has been cancelled. You can raise a new one whenever
            you are ready.
          </p>
        </div>
      )}

      <canvas ref={canvasRef} className="hidden" />
    </div>
  );
}
