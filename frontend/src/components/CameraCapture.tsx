"use client";

import React, { useRef, useState, useEffect } from "react";
import { Camera, RefreshCw, CheckCircle2, AlertTriangle } from "lucide-react";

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
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [photoDataUrl, setPhotoDataUrl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [isCameraActive, setIsCameraActive] = useState(false);

  const startCamera = async () => {
    setErrorMsg(null);
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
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
      setStream(mediaStream);
      if (videoRef.current) {
        videoRef.current.srcObject = mediaStream;
      }
      setIsCameraActive(true);
    } catch (err: any) {
      console.warn("Camera access failed:", err);
      setErrorMsg(
        err.name === "NotAllowedError"
          ? "Camera permission denied. Please allow camera access in browser."
          : err.message || "Unable to access camera hardware."
      );
      setIsCameraActive(false);
    }
  };

  const stopCamera = () => {
    if (stream) {
      stream.getTracks().forEach((track) => track.stop());
      setStream(null);
    }
    setIsCameraActive(false);
  };

  useEffect(() => {
    return () => {
      stopCamera();
    };
  }, []);

  const capturePhoto = () => {
    if (!videoRef.current || !canvasRef.current) return;
    const video = videoRef.current;
    const canvas = canvasRef.current;

    canvas.width = video.videoWidth || 640;
    canvas.height = video.videoHeight || 480;

    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
      setPhotoDataUrl(dataUrl);

      // Convert to File
      canvas.toBlob(
        (blob) => {
          if (blob) {
            const file = new File(
              [blob],
              `live_camera_${Date.now()}.jpg`,
              { type: "image/jpeg" }
            );
            onCapture(file);
          }
        },
        "image/jpeg",
        0.9
      );
    }
    stopCamera();
  };

  const retakePhoto = () => {
    setPhotoDataUrl(null);
    startCamera();
  };

  // Fallback camera-only capture for devices where getUserMedia is blocked
  const handleFallbackFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      const reader = new FileReader();
      reader.onload = () => {
        setPhotoDataUrl(reader.result as string);
        onCapture(file);
      };
      reader.readAsDataURL(file);
    }
  };

  return (
    <div className="bg-cream-ivory border border-olive-sage/60 rounded-xl p-4 my-3 text-text-primary">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <Camera className="w-5 h-5 text-olive-dark" />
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
          <div className="relative rounded-lg overflow-hidden border border-olive-dark/30 aspect-video bg-black flex items-center justify-center">
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className="w-full h-full object-cover"
            />
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={capturePhoto}
              className="flex-1 py-2.5 bg-olive-dark text-white text-xs font-semibold rounded-lg hover:bg-olive-dark/90 transition shadow flex items-center justify-center gap-1.5"
            >
              <Camera className="w-4 h-4" /> Snap Photograph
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
        <div className="text-center py-6 border-2 border-dashed border-olive-sage rounded-lg bg-cream-white/50 space-y-3">
          <div className="w-12 h-12 mx-auto rounded-full bg-olive-light/20 flex items-center justify-center text-olive-dark">
            <Camera className="w-6 h-6" />
          </div>
          <div>
            <p className="text-xs text-text-muted mb-1">
              Live camera capture is required before dispatch or delivery completion.
            </p>
            <p className="text-[11px] text-text-muted/70 italic">
              Browser enforcement captures live stream; all timestamps & hashes are verified server-side.
            </p>
          </div>
          <button
            type="button"
            onClick={startCamera}
            className="px-4 py-2 bg-olive-dark text-white text-xs font-medium rounded-lg hover:bg-olive-dark/90 transition shadow inline-flex items-center gap-2"
          >
            <Camera className="w-4 h-4" /> Open Live Camera
          </button>

          {/* Camera-only fallback for environments where WebRTC is restricted */}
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
