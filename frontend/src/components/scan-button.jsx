"use client";

import { ScanBarcode } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { Dialog } from "@/components/dialog";
import { cameraErrorMessage, cameraScanSupported, makeDetector } from "@/lib/camera-scan";
import { cn } from "cn";

const noSubscribe = () => () => {};

/**
 * A small scan icon. Pressing it opens the camera; when a barcode is read, `onScan(code)` is
 * called and the camera closes. Shown only where the browser can read barcodes from a camera.
 */
export function ScanButton({ onScan, label = "Scan a barcode with the camera", className }) {
  const [open, setOpen] = useState(false);
  // Known only in the browser (the page is built ahead of time): false while it is prepared.
  const supported = useSyncExternalStore(noSubscribe, cameraScanSupported, () => false);
  if (!supported) return null;
  return (
    <>
      <button
        type="button"
        aria-label={label}
        title="Scan with the camera"
        onClick={() => setOpen(true)}
        className={cn(
          "grid size-8 place-items-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none pointer-coarse:size-10",
          className,
        )}
      >
        <ScanBarcode aria-hidden="true" className="size-5" />
      </button>
      <ScanDialog
        open={open}
        onClose={() => setOpen(false)}
        onScan={(code) => {
          setOpen(false);
          onScan(code);
        }}
      />
    </>
  );
}

function ScanDialog({ open, onClose, onScan }) {
  return (
    <Dialog open={open} onClose={onClose} title="Scan a barcode" description="Hold the barcode inside the picture.">
      <Camera onScan={onScan} />
    </Dialog>
  );
}

/** The live picture; mounts only while the dialog is open, so the camera is off otherwise. */
function Camera({ onScan }) {
  const video = useRef(null);
  const found = useRef(onScan);
  const [error, setError] = useState("");
  useEffect(() => {
    found.current = onScan;
  }, [onScan]);

  useEffect(() => {
    let stopped = false;
    let stream;
    let timer;
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
        if (stopped) return;
        const element = video.current;
        element.srcObject = stream;
        await element.play();
        const detector = await makeDetector();
        const look = async () => {
          if (stopped) return;
          try {
            const codes = await detector.detect(element);
            const value = codes.find((c) => c.rawValue)?.rawValue;
            if (value) {
              stopped = true;
              navigator.vibrate?.(60);
              found.current(value);
              return;
            }
          } catch {
            // A frame that cannot be read yet: try the next one.
          }
          timer = setTimeout(look, 150);
        };
        look();
      } catch (err) {
        if (!stopped) setError(cameraErrorMessage(err));
      }
    })();
    return () => {
      stopped = true;
      clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  return (
    <div className="grid gap-2">
      {error ? (
        <p role="alert" className="rounded-lg border border-destructive/25 bg-destructive/8 px-3 py-2 text-destructive">
          {error}
        </p>
      ) : (
        <div className="relative overflow-hidden rounded-xl bg-black">
          <video ref={video} playsInline muted aria-label="Camera view" className="aspect-[4/3] w-full object-cover" />
          <div aria-hidden="true" className="pointer-events-none absolute inset-x-[10%] top-1/2 h-0.5 -translate-y-1/2 bg-highlight/80" />
        </div>
      )}
      <p className="text-xs text-muted-foreground">The picture stays on this device and is not saved.</p>
    </div>
  );
}
