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
    <div className="rounded-l border border-rule bg-paper-raised p-m">
      <div className="flex flex-wrap items-baseline justify-between gap-s">
        <h3 className="font-display text-2xl text-ink inline-flex items-center gap-2xs">
          <Camera aria-hidden={true} className="w-5 h-5 text-forest" />
          {label}
        </h3>
        <p className="text-ink-muted">{roleHint}</p>
      </div>

      {photoDataUrl ? (
        <div className="mt-s">
          <figure className="relative">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={photoDataUrl}
              alt="The photograph you just took"
              className="w-full rounded-m border border-rule bg-forest-deep object-contain max-h-96"
            />
            <figcaption className="mt-2xs inline-flex items-center gap-2xs text-outcome-ok">
              <CheckCircle2 aria-hidden={true} className="w-4 h-4" />
              Captured
            </figcaption>
          </figure>
          <button
            type="button"
            onClick={retakePhoto}
            className="mt-s w-full h-12 rounded-m border border-forest text-forest font-medium
                       whitespace-nowrap inline-flex items-center justify-center gap-2xs
                       transition-colors duration-150 ease-out
                       hover:bg-paper-sunken active:bg-paper-sunken"
          >
            <RefreshCw aria-hidden={true} className="w-4 h-4" />
            Take it again
          </button>
        </div>
      ) : isCameraActive ? (
        <div className="mt-s">
          <div className="relative aspect-video rounded-m overflow-hidden bg-forest-deep">
            {/* No poster: this is a live getUserMedia stream, not a clip, so
                there is no first frame to show before it starts. */}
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
            <p
              role="alert"
              className="mt-s rounded-m border border-outcome-danger p-s
                         flex items-start gap-2xs text-outcome-danger"
            >
              <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
              <span className="break-words">{errorMsg}</span>
            </p>
          )}

          <div className="mt-s flex flex-col sm:flex-row gap-2xs">
            <button
              type="button"
              onClick={capturePhoto}
              disabled={!isReady}
              className="flex-1 h-14 rounded-m bg-forest text-paper font-medium whitespace-nowrap
                         inline-flex items-center justify-center gap-2xs
                         transition-colors duration-150 ease-out
                         hover:bg-forest-soft active:bg-forest-deep
                         disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Camera aria-hidden={true} className="w-5 h-5" />
              {isReady ? "Take the photograph" : "Preparing"}
            </button>
            <button
              type="button"
              onClick={stopCamera}
              className="h-14 px-m rounded-m border border-rule text-ink-muted whitespace-nowrap
                         transition-colors duration-150 ease-out
                         hover:border-forest active:bg-paper-sunken"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="mt-s rounded-m border border-dashed border-rule-strong p-l text-center">
          <Camera aria-hidden={true} className="w-8 h-8 mx-auto text-forest" />
          <p className="mt-s text-ink">
            The photograph has to be taken now, not chosen from a gallery.
          </p>
          <p className="mt-2xs text-ink-muted">
            Every photograph is timestamped and hashed on the server, which is
            how a reused image is spotted later.
          </p>
          <button
            type="button"
            onClick={startCamera}
            className="mt-m w-full sm:w-auto h-12 px-m rounded-m bg-forest text-paper font-medium
                       whitespace-nowrap inline-flex items-center justify-center gap-2xs
                       transition-colors duration-150 ease-out
                       hover:bg-forest-soft active:bg-forest-deep"
          >
            <Camera aria-hidden={true} className="w-5 h-5" />
            Open the camera
          </button>

          <div className="mt-m pt-s border-t border-rule">
            <label className="inline-flex items-center gap-2xs text-ink-muted cursor-pointer">
              Use the device camera app instead
              <input
                type="file"
                accept="image/*"
                capture="environment"
                onChange={handleFallbackFile}
                className="sr-only"
              />
            </label>
          </div>

          {errorMsg && (
            <p
              role="alert"
              className="mt-s rounded-m border border-outcome-danger p-s
                         flex items-start gap-2xs text-left text-outcome-danger"
            >
              <AlertTriangle aria-hidden={true} className="w-5 h-5 shrink-0" />
              <span className="break-words">{errorMsg}</span>
            </p>
          )}
        </div>
      )}
      <canvas ref={canvasRef} className="hidden" aria-hidden="true" />
    </div>
  );
}
