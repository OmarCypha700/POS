"use client";

import { useEffect, useId, useRef, useState } from "react";

import { Dialog } from "@/components/dialog";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { syncDisplayProfile } from "@/features/customer-display/display-sync";
import { errorMessage } from "@/lib/errors";
import { resizePicture, PICTURE_TYPES } from "@/lib/image-resize";
import { displayApi } from "@/services/api/display";

const ACCEPT = PICTURE_TYPES.join(",");
const MAX_SLIDES = 12;
const fileClass =
  "block w-full text-sm file:mr-3 file:h-9 file:rounded-lg file:border file:bg-card file:px-3 file:text-sm file:font-medium";

/**
 * Settings → Customer screen (doc 29 §4.5, step 29.4): the shop's logo and the promotions the
 * customer screen shows while no sale is going on. Each change is saved at once, then this
 * device's copy is refreshed so the preview (the real customer screen) updates.
 */
export function DisplayCard() {
  const [logo, setLogo] = useState(null); // null = loading
  const [slides, setSlides] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [preview, setPreview] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([displayApi.getLogo(), displayApi.listSlides()]).then(
      ([logoResult, list]) => {
        if (cancelled) return;
        setLogo(logoResult.logo);
        setSlides(list);
      },
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  if (logo === null || slides === null) return error ? <FormError>{error}</FormError> : null;

  /** Run a change; refresh this device's copy so the customer screen shows it now. */
  async function run(action) {
    setBusy(true);
    setError("");
    try {
      await action();
      await syncDisplayProfile(undefined, { force: true });
      return true;
    } catch (err) {
      setError(errorMessage(err));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function chooseLogo(file) {
    await run(async () => {
      const picture = await resizePicture(file, { maxWidth: 600, maxHeight: 300, keepTransparency: true });
      setLogo((await displayApi.setLogo(picture)).logo);
    });
  }

  const removeLogo = () => run(async () => setLogo((await displayApi.setLogo("")).logo));
  const toggle = (slide) =>
    run(async () => {
      const changed = await displayApi.changeSlide(slide.id, { is_active: !slide.is_active });
      setSlides((list) => list.map((s) => (s.id === slide.id ? changed : s)));
    });
  const remove = (slide) =>
    run(async () => {
      await displayApi.removeSlide(slide.id);
      setSlides((list) => list.filter((s) => s.id !== slide.id));
    });
  const add = (data) =>
    run(async () => {
      const made = await displayApi.addSlide(data);
      setSlides((list) => [...list, made]);
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Customer screen</CardTitle>
        <CardDescription>
          The logo and promotions shown on the customer&apos;s screen while no sale is going on. The shop name
          comes from your business details. Customers never see a customer&apos;s name here, only the sale.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid grid-cols-[minmax(0,1fr)] gap-5">
        <section className="grid grid-cols-[minmax(0,1fr)] gap-2" aria-labelledby="display-logo-title">
          <h3 id="display-logo-title" className="text-sm font-medium">
            Shop logo
          </h3>
          <div className="flex flex-wrap items-center gap-3">
            <div className="grid h-16 w-32 place-items-center rounded-lg border bg-muted/40">
              {logo ? (
                // A data address from this business's own settings: next/image has nothing to optimise.
                // eslint-disable-next-line @next/next/no-img-element
                <img src={logo} alt="Shop logo" className="max-h-14 max-w-28 object-contain" />
              ) : (
                <span className="text-xs text-muted-foreground">No logo</span>
              )}
            </div>
            <PictureButton label={logo ? "Change logo" : "Add logo"} disabled={busy} onPick={chooseLogo} />
            {logo && (
              <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={removeLogo}>
                Remove
              </Button>
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            PNG, JPEG, WebP or GIF. It is shrunk to fit, and also printed on receipts.
          </p>
        </section>

        <section className="grid grid-cols-[minmax(0,1fr)] gap-2" aria-labelledby="display-slides-title">
          <div className="flex items-center justify-between gap-2">
            <h3 id="display-slides-title" className="text-sm font-medium">
              Promotions
            </h3>
            <Button type="button" size="sm" disabled={busy || slides.length >= MAX_SLIDES} onClick={() => setAdding(true)}>
              Add promotion
            </Button>
          </div>
          {slides.length === 0 ? (
            <p className="rounded-lg border border-dashed px-3 py-4 text-sm text-muted-foreground">
              No promotions yet. The idle screen shows your logo and shop name. Add a picture or a headline to
              show offers while the till is quiet.
            </p>
          ) : (
            <ul className="divide-y rounded-lg border" data-testid="display-slides">
              {slides.map((slide) => (
                <SlideRow key={slide.id} slide={slide} busy={busy} onToggle={toggle} onRemove={remove} />
              ))}
            </ul>
          )}
          {slides.length >= MAX_SLIDES && (
            <p className="text-xs text-muted-foreground">That is the most a shop can have ({MAX_SLIDES}).</p>
          )}
        </section>

        <section className="grid grid-cols-[minmax(0,1fr)] gap-2" aria-labelledby="display-preview-title">
          <div className="flex items-center justify-between gap-2">
            <h3 id="display-preview-title" className="text-sm font-medium">
              Preview
            </h3>
            <Button type="button" size="sm" variant="outline" aria-pressed={preview} onClick={() => setPreview((v) => !v)}>
              {preview ? "Hide preview" : "Show preview"}
            </Button>
          </div>
          {preview && (
            <iframe
              title="Customer screen preview"
              src="/customer-display/"
              className="aspect-video w-full rounded-lg border bg-background"
              data-testid="display-preview"
            />
          )}
        </section>

        <FormError>{error}</FormError>
      </CardContent>
      <AddSlideDialog open={adding} onClose={() => setAdding(false)} onAdd={add} />
    </Card>
  );
}

function SlideRow({ slide, busy, onToggle, onRemove }) {
  const dates = [slide.starts_on && `from ${slide.starts_on}`, slide.ends_on && `until ${slide.ends_on}`]
    .filter(Boolean)
    .join(" ");
  return (
    <li className="flex items-center gap-3 p-3" data-slide={slide.id}>
      <div className="grid h-12 w-20 shrink-0 place-items-center overflow-hidden rounded-md border bg-muted/40">
        {slide.kind === "image" ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={slide.image} alt="" className="h-full w-full object-cover" />
        ) : (
          <span aria-hidden className="px-1 text-center text-[0.65rem] leading-tight">
            {slide.headline.slice(0, 24)}
          </span>
        )}
      </div>
      <div className="min-w-0 flex-1 text-sm">
        <p className="line-clamp-2 break-words font-medium">{slide.headline || "Picture"}</p>
        <p className="truncate text-xs text-muted-foreground">
          {slide.is_active ? "Showing" : "Hidden"}
          {dates && ` · ${dates}`}
        </p>
      </div>
      <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => onToggle(slide)}>
        {slide.is_active ? "Hide" : "Show"}
      </Button>
      <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => onRemove(slide)}>
        Remove
      </Button>
    </li>
  );
}

/** A button that opens the file picker; the chosen picture is handed to `onPick`. */
function PictureButton({ label, disabled, onPick }) {
  const input = useRef(null);
  return (
    <>
      <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => input.current?.click()}>
        {label}
      </Button>
      <input
        ref={input}
        type="file"
        accept={ACCEPT}
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = ""; // choosing the same file again still counts
          if (file) onPick(file);
        }}
      />
    </>
  );
}

function AddSlideDialog({ open, onClose, onAdd }) {
  return (
    <Dialog open={open} onClose={onClose} title="Add a promotion" description="Shown on the customer screen while the till is quiet.">
      {/* The dialog mounts its content only while open, so the form starts empty every time. */}
      <AddSlideForm onClose={onClose} onAdd={onAdd} />
    </Dialog>
  );
}

function AddSlideForm({ onClose, onAdd }) {
  const id = useId();
  const [kind, setKind] = useState("text");
  const [headline, setHeadline] = useState("");
  const [body, setBody] = useState("");
  const [image, setImage] = useState("");
  const [startsOn, setStartsOn] = useState("");
  const [endsOn, setEndsOn] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);

  async function pick(file) {
    setError("");
    setWorking(true);
    try {
      setImage(await resizePicture(file, { maxWidth: 1280, maxHeight: 720 }));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setWorking(false);
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (kind === "image" && !image) return setError("Choose the picture for this promotion.");
    if (kind === "text" && !headline.trim()) return setError("Write the headline for this promotion.");
    if (startsOn && endsOn && endsOn < startsOn) return setError("The end date is before the start date.");
    setError("");
    const saved = await onAdd({
      kind,
      headline: headline.trim(),
      body: kind === "text" ? body.trim() : "",
      image: kind === "image" ? image : "",
      starts_on: startsOn || null,
      ends_on: endsOn || null,
    });
    if (saved) onClose();
  }

  return (
      <form className="grid gap-3" onSubmit={submit} noValidate>
        <fieldset className="grid gap-1">
          <legend className="mb-1 text-sm font-medium">Type</legend>
          <div className="flex gap-2">
            {[
              ["text", "Headline and text"],
              ["image", "Picture"],
            ].map(([value, label]) => (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={kind === value ? "default" : "outline"}
                aria-pressed={kind === value}
                onClick={() => setKind(value)}
              >
                {label}
              </Button>
            ))}
          </div>
        </fieldset>
        {kind === "image" ? (
          <div className="grid gap-1">
            <Label htmlFor={`${id}-file`}>Picture</Label>
            <input
              id={`${id}-file`}
              type="file"
              accept={ACCEPT}
              className={fileClass}
              onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])}
            />
            {working && <p className="text-xs text-muted-foreground">Preparing the picture…</p>}
            {image && !working && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={image} alt="Chosen picture" className="mt-1 aspect-video w-full rounded-md border object-cover" />
            )}
          </div>
        ) : (
          <>
            <div className="grid gap-1">
              <Label htmlFor={`${id}-headline`}>Headline</Label>
              <Input
                id={`${id}-headline`}
                value={headline}
                maxLength={120}
                placeholder="Fresh bread every morning"
                onChange={(e) => setHeadline(e.target.value)}
              />
            </div>
            <div className="grid gap-1">
              <Label htmlFor={`${id}-body`}>Text (optional)</Label>
              <Input
                id={`${id}-body`}
                value={body}
                maxLength={200}
                placeholder="Baked at 6am, while it lasts"
                onChange={(e) => setBody(e.target.value)}
              />
            </div>
          </>
        )}
        <div className="grid grid-cols-2 gap-3">
          <div className="grid gap-1">
            <Label htmlFor={`${id}-from`}>From (optional)</Label>
            <Input id={`${id}-from`} type="date" value={startsOn} onChange={(e) => setStartsOn(e.target.value)} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor={`${id}-until`}>Until (optional)</Label>
            <Input id={`${id}-until`} type="date" value={endsOn} onChange={(e) => setEndsOn(e.target.value)} />
          </div>
        </div>
        <FormError>{error}</FormError>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={working}>
            Add promotion
          </Button>
        </div>
      </form>
  );
}
