"use client";

import React, { useRef, useState, useEffect, useCallback } from "react";
import { Camera, RefreshCw, CheckCircle2, AlertTriangle, Loader2 } from "lucide-react";

interface CameraCaptureProps {
  onCapture: (file: File) => void;
  label?: string;
  roleHint?: string;
}

export default function CameraCapture({
  onCapture,
  label = "Capture Live Photograph",
  roleHint = "Mandatory physical order verification",
}: CameraCaptureProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  // Held in a ref as well as state: the unmount cleanup below must not close
  // over a stale value, or the camera stays on after leaving the page.
  const streamRef = useRef<MediaStream | null>(null);

  const [stream, setStream] = useState<MediaStream | null>(null);
  const [isCameraActive, setIsCameraActive] = useState(false);
  const [isReady, setIsReady] = useState(false);
  const [photoDataUrl, setPhotoDataUrl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const stopCamera = useCallback(() => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setStream(null);
    setIsCameraActive(false);
    setIsReady(false);
  }, []);

  const startCamera = async () => {
    setErrorMsg(null);
    setIsReady(false);
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("Camera API (getUserMedia) not supported in this browser.");
      }
      const mediaStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "environment",
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });

      // Only flag the camera active here. The stream is attached to the
      // <video> by the effect below, once the element actually exists --
      // assigning srcObject at this point would hit a null ref, because the
      // element is not rendered until isCameraActive is true.
      streamRef.current = mediaStream;
      setStream(mediaStream);
      setIsCameraActive(true);
    } catch (err: any) {
      console.warn("Camera access failed:", err);
      setErrorMsg(
        err.name === "NotAllowedError"
          ? "Camera permission denied. Please allow camera access in your browser."
          : err.name === "NotFoundError"
          ? "No camera device was found on this machine."
          : err.name === "NotReadableError"
          ? "The camera is already in use by another application."
          : err.message || "Unable to access camera hardware."
      );
      setIsCameraActive(false);
    }
  };

  // Attach the stream once the <video> element is mounted, and wait for
  // metadata so videoWidth/videoHeight are known before a capture is allowed.
  useEffect(() => {
    const video = videoRef.current;
    if (!video || !stream) return;

    video.srcObject = stream;

    const handleReady = () => {
      if (video.videoWidth > 0 && video.videoHeight > 0) setIsReady(true);
    };

    video.addEventListener("loadedmetadata", handleReady);
    video.addEventListener("loadeddata", handleReady);
    video.addEventListener("playing", handleReady);

    // autoPlay is usually enough, but srcObject is set after mount here, so
    // kick playback explicitly. A rejection is harmless.
    video.play().catch(() => undefined);

    return () => {
      video.removeEventListener("loadedmetadata", handleReady);
      video.removeEventListener("loadeddata", handleReady);
      video.removeEventListener("playing", handleReady);
    };
  }, [stream, isCameraActive]);

  // Release the camera when the component goes away.
  useEffect(() => {
    return () => {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    };
  }, []);

  const capturePhoto = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;

    const width = video.videoWidth;
    const height = video.videoHeight;

    // Never store a frame from a video that has not started: it produces a
    // uniformly black image that looks like a real photograph on disk.
    if (!width || !height) {
      setErrorMsg("The camera is still starting. Wait a moment and try again.");
      return;
    }

    canvas.width = width;
    canvas.height = height;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.drawImage(video, 0, 0, width, height);
    setPhotoDataUrl(canvas.toDataURL("image/jpeg", 0.9));

    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setErrorMsg("Could not encode the photograph. Please try again.");
          return;
        }
        onCapture(new File([blob], `live_camera_${Date.now()}.jpg`, { type: "image/jpeg" }));
        stopCamera();
      },
      "image/jpeg",
      0.9
    );
  };

  const retakePhoto = () => {
    setPhotoDataUrl(null);
    startCamera();
  };

  const handleFallbackFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      setPhotoDataUrl(reader.result as string);
      onCapture(file);
    };
    reader.readAsDataURL(file);
  };

  return (
    <div className="bg-cream-ivory border border-olive-sage/60 rounded-xl p-3 sm:p-4 my-3 text-text-primary">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
        <div className="flex items-center gap-2">
          <Camera className="w-5 h-5 text-olive-dark shrink-0" />
          <span className="font-semibold text-sm">{label}</span>
        </div>
        <span className="text-xs text-text-muted bg-olive-sage/40 px-2 py-0.5 rounded-full">
          {roleHint}
        </span>
      </div>

      {photoDataUrl ? (
        <div className="space-y-3">
          <div className="relative rounded-lg overflow-hidden border border-olive-dark/20 aspect-video bg-black flex items-center justify-center">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={photoDataUrl}
              alt="Captured evidence"
              className="max-h-full max-w-full object-contain"
            />
            <div className="absolute top-2 right-2 bg-feedback-success text-white text-xs px-2.5 py-1 rounded-full flex items-center gap-1 shadow">
              <CheckCircle2 className="w-3.5 h-3.5" /> Photo Captured
            </div>
          </div>
          <button
            type="button"
            onClick={retakePhoto}
            className="w-full flex items-center justify-center gap-2 text-xs py-2 bg-olive-sage/30 hover:bg-olive-sage/50 text-olive-dark font-medium rounded-lg transition"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Retake Photo
          </button>
        </div>
      ) : isCameraActive ? (
        <div className="space-y-3">
          <div className="relative rounded-lg overflow-hidden border border-olive-dark/30 aspect-video bg-black">
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className="w-full h-full object-cover"
            />
            {!isReady && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-cream-white/80 text-xs">
                <Loader2 className="w-6 h-6 animate-spin" />
                <span>Starting camera…</span>
              </div>
            )}
          </div>

          {errorMsg && (
            <div className="text-xs text-feedback-error bg-red-50 p-2 rounded flex items-center gap-1.5">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="flex flex-col sm:flex-row gap-2">
            <button
              type="button"
              onClick={capturePhoto}
              disabled={!isReady}
              className="flex-1 py-2.5 bg-olive-dark text-white text-xs font-semibold rounded-lg hover:bg-olive-dark/90 transition shadow flex items-center justify-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Camera className="w-4 h-4" />
              {isReady ? "Snap Photograph" : "Preparing camera…"}
            </button>
            <button
              type="button"
              onClick={stopCamera}
              className="px-3 py-2 text-xs text-text-muted bg-olive-sage/40 rounded-lg hover:bg-olive-sage/60 transition"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="text-center py-6 px-3 border-2 border-dashed border-olive-sage rounded-lg bg-cream-white/50 space-y-3">
          <div className="w-12 h-12 mx-auto rounded-full bg-olive-light/20 flex items-center justify-center text-olive-dark">
            <Camera className="w-6 h-6" />
          </div>
          <div>
            <p className="text-xs text-text-muted mb-1">
              Live camera capture is required before dispatch or delivery completion.
            </p>
            <p className="text-[11px] text-text-muted/70 italic">
              Timestamps and hashes are recorded server-side for every photograph.
            </p>
          </div>
          <button
            type="button"
            onClick={startCamera}
            className="px-4 py-2 bg-olive-dark text-white text-xs font-medium rounded-lg hover:bg-olive-dark/90 transition shadow inline-flex items-center gap-2"
          >
            <Camera className="w-4 h-4" /> Open Live Camera
          </button>

          <div className="pt-2 border-t border-olive-sage/30 mt-2">
            <label className="text-[11px] text-text-muted cursor-pointer hover:underline block">
              Device camera hardware fallback
              <input
                type="file"
                accept="image/*"
                capture="environment"
                onChange={handleFallbackFile}
                className="hidden"
              />
            </label>
          </div>

          {errorMsg && (
            <div className="mt-2 text-xs text-feedback-error bg-red-50 p-2 rounded flex items-center gap-1.5 justify-center">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}
        </div>
      )}
      <canvas ref={canvasRef} className="hidden" />
    </div>
  );
}
