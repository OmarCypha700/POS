"use client";

import { useEffect, useRef, useState } from "react";

import { QrCode } from "@/components/qr-code";
import { formatMoney } from "@/domain/money";

import { activeSlides, localDay, SLIDE_MS } from "./display-profile";

/**
 * What the customer sees (doc 29 §4.2). Pure drawing: the snapshot says what, the profile says
 * whose shop it is. Large type that scales with the window, high contrast, no controls. It is
 * also what the owner's settings page previews (step 29.4).
 */
export function DisplayScreen({ snapshot, profile }) {
  const { phase } = snapshot;
  return (
    <div
      className="flex h-dvh min-h-0 flex-col overflow-hidden bg-background text-foreground"
      data-phase={phase}
      aria-label="Customer screen"
    >
      {phase === "idle" && <Idle profile={profile} />}
      {phase === "thanks" && <Thanks snapshot={snapshot} profile={profile} />}
      {(phase === "selling" || phase === "paying" || phase === "paid") && <Sale snapshot={snapshot} profile={profile} />}
    </div>
  );
}

const big = "text-[clamp(1.25rem,3.2vmin,2.5rem)]";

function ShopHeader({ profile, compact = false }) {
  if (!profile.name && !profile.logo) return null;
  return (
    <div className={`flex items-center gap-[2vmin] ${compact ? "" : "flex-col text-center"}`}>
      {profile.logo && (
        // A data address from the business's own settings, so next/image has nothing to optimise.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={profile.logo}
          alt=""
          className={compact ? "max-h-[9vmin] max-w-[24vmin] object-contain" : "max-h-[28vmin] max-w-[60vmin] object-contain"}
        />
      )}
      {profile.name && (
        <p
          className={`font-heading font-semibold tracking-tight ${
            compact ? "text-[clamp(1.25rem,3.4vmin,2.5rem)]" : "text-[clamp(2rem,8vmin,6rem)] leading-none"
          }`}
        >
          {profile.name}
        </p>
      )}
    </div>
  );
}

/** Rotates through the slides that apply today, with a fade (none if the person prefers less motion). */
function useSlide(slides) {
  const [index, setIndex] = useState(0);
  const [shown, setShown] = useState(true);
  const count = slides.length;
  useEffect(() => {
    if (count < 2) return undefined;
    let swap;
    const timer = setInterval(() => {
      setShown(false);
      swap = setTimeout(() => {
        setIndex((i) => (i + 1) % count);
        setShown(true);
      }, 450);
    }, SLIDE_MS);
    return () => {
      clearInterval(timer);
      clearTimeout(swap);
    };
  }, [count]);
  return { slide: slides[index % Math.max(count, 1)] ?? null, shown };
}

function Idle({ profile }) {
  // Which slides apply is worked out when the screen goes idle, so a day change is picked up.
  const [today] = useState(() => localDay());
  const slides = activeSlides(profile.slides, today);
  const { slide, shown } = useSlide(slides);
  const welcome = !profile.name && !profile.logo;
  return (
    <div className="grid h-full place-items-center p-[4vmin]">
      <div className="grid w-full max-w-[140vmin] justify-items-center gap-[5vmin]">
        {welcome ? <p className="font-heading text-[clamp(2rem,8vmin,6rem)] font-semibold">Welcome</p> : <ShopHeader profile={profile} />}
        {slide && (
          <div
            className={`grid w-full justify-items-center text-center motion-safe:transition-opacity motion-safe:duration-500 ${shown ? "opacity-100" : "opacity-0"}`}
            data-testid="slide"
          >
            {slide.kind === "image" ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={slide.image} alt={slide.headline} className="max-h-[38vmin] max-w-full rounded-2xl object-contain" />
            ) : (
              <div className="grid gap-[1.5vmin] rounded-3xl bg-highlight/12 px-[6vmin] py-[4vmin] ring-1 ring-highlight/40 ring-inset">
                <p className="font-heading text-[clamp(1.5rem,5.5vmin,4rem)] font-semibold">{slide.headline}</p>
                {slide.body && <p className={`${big} text-muted-foreground`}>{slide.body}</p>}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function Thanks({ snapshot, profile }) {
  return (
    <div className="grid h-full place-items-center p-[4vmin] text-center">
      <div className="grid justify-items-center gap-[3vmin]">
        <p className="font-heading text-[clamp(2.5rem,11vmin,8rem)] leading-none font-semibold">Thank you</p>
        {snapshot.total && <p className="text-[clamp(1.5rem,5vmin,3.5rem)] text-muted-foreground">{formatMoney(snapshot.total, snapshot.currency)}</p>}
        {profile.name && <p className={`${big} text-muted-foreground`}>{profile.name}</p>}
      </div>
    </div>
  );
}

function Sale({ snapshot, profile }) {
  const { currency, items = [], payments = [], phase } = snapshot;
  const money = (v) => formatMoney(v, currency);
  const end = useRef(null);
  // Newest line stays in view.
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [items.length]);

  return (
    <div className="grid h-full min-h-0 grid-rows-[auto_1fr] gap-[2vmin] p-[3vmin]">
      <ShopHeader profile={profile} compact />
      <div className="grid min-h-0 gap-[3vmin] max-lg:grid-rows-[auto_1fr] lg:grid-cols-[1fr_minmax(22rem,34%)]">
        <ul className="min-h-0 divide-y overflow-y-auto rounded-3xl border bg-card px-[3vmin] max-lg:order-2" aria-label="Items">
          {items.map((item, i) => (
            <li key={i} className="grid grid-cols-[1fr_auto] items-baseline gap-x-[2vmin] py-[1.6vmin]">
              <span className="text-[clamp(1.25rem,3.6vmin,2.75rem)] font-medium">{item.name}</span>
              <span className="text-[clamp(1.25rem,3.6vmin,2.75rem)] font-semibold tabular-nums">{money(item.line_total)}</span>
              <span className={`${big} text-muted-foreground tabular-nums`}>
                {item.quantity} × {money(item.unit_price)}
              </span>
              {item.discount ? <span className={`${big} text-success tabular-nums`}>−{money(item.discount)}</span> : <span />}
            </li>
          ))}
          <li ref={end} aria-hidden="true" className="h-0 border-0 p-0" />
        </ul>

        <section className="@container grid content-start gap-[2vmin] rounded-3xl bg-highlight/12 p-[3vmin] ring-1 ring-highlight/40 ring-inset max-lg:order-1" aria-label="Total">
          {snapshot.discount_total && (
            <>
              <Row label="Subtotal" value={money(snapshot.subtotal)} />
              <Row label="You save" value={money(snapshot.discount_total)} tone="text-success" />
            </>
          )}
          <div>
            <p className={`${big} text-muted-foreground`}>Total</p>
            {/* Sized to the panel, not the window, so a long total never wraps. */}
            <p className="text-[clamp(2rem,11cqw,7rem)] leading-none font-semibold tracking-tight whitespace-nowrap tabular-nums" data-testid="display-total">
              {money(snapshot.total)}
            </p>
          </div>
          {payments.length > 0 && (
            <div className="grid gap-[1vmin] border-t pt-[2vmin]">
              {payments.map((p, i) => (
                <Row key={i} label={p.label} value={money(p.amount)} />
              ))}
            </div>
          )}
          {phase === "paying" && snapshot.due && (
            <Row label="Still to pay" value={money(snapshot.due)} strong />
          )}
          {phase === "paid" && snapshot.change && <Row label="Change" value={money(snapshot.change)} strong />}
          {snapshot.qr_url && phase === "paying" && (
            <div className="grid justify-items-center gap-[1vmin] border-t pt-[2vmin]">
              <QrCode value={snapshot.qr_url} label="QR code to pay" className="size-[min(32vmin,18rem)] rounded-xl" />
              <p className={`${big} text-center`}>Scan to pay</p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

function Row({ label, value, strong = false, tone = "" }) {
  return (
    <p className={`flex items-baseline justify-between gap-[2vmin] ${strong ? "text-[clamp(1.5rem,4.6vmin,3.5rem)] font-semibold" : big} ${tone}`}>
      <span className={strong ? "" : "text-muted-foreground"}>{label}</span>
      <span className="tabular-nums">{value}</span>
    </p>
  );
}
