"use client";

import Link from "next/link";
import { Check } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useSync } from "@/features/sync/sync-provider";

const HIDDEN_KEY = "getting_started_hidden";

/** Which setup steps are done, from what is on this device (works offline). */
export async function setupProgress(repo, context) {
  const [products, sales] = await Promise.all([repo.count("products"), repo.count("sales")]);
  return [
    {
      id: "details",
      label: "Add your business details for receipts",
      hint: "Phone number, address and, if you have one, your TIN.",
      href: "/settings/",
      done: Boolean(context?.business_phone || context?.branch_address?.trim()),
    },
    {
      id: "products",
      label: "Add your first products",
      hint: "Name and price are enough to start.",
      href: "/products/",
      done: products > 0,
    },
    {
      id: "sale",
      label: "Make your first sale",
      hint: "Tap a product below, take the money, done. It works without internet too.",
      href: null,
      done: sales > 0,
    },
  ];
}

/**
 * A short checklist after sign-up (step 3.6): business details, first products, first
 * sale. Shown at the till to those who can edit the business, until done or hidden.
 */
export function GettingStarted() {
  const { repo, till, status } = useSync();
  const [steps, setSteps] = useState(null);
  const [hidden, setHidden] = useState(true);
  const context = till.context;
  const canEdit = context?.permissions?.includes("organisations.organisation.edit");

  useEffect(() => {
    if (!canEdit || !repo) return undefined;
    let cancelled = false;
    Promise.all([setupProgress(repo, context), repo.getMeta(HIDDEN_KEY)]).then(([found, isHidden]) => {
      if (cancelled) return;
      setSteps(found);
      setHidden(Boolean(isHidden));
    });
    return () => {
      cancelled = true;
    };
  }, [repo, context, canEdit, status]);

  if (!canEdit || !steps || hidden) return null;
  const doneCount = steps.filter((s) => s.done).length;
  const allDone = doneCount === steps.length;

  async function hide() {
    await repo.setMeta(HIDDEN_KEY, true);
    setHidden(true);
  }

  return (
    <Card data-testid="getting-started">
      <CardHeader>
        <CardTitle>{allDone ? "You're set up" : "Getting started"}</CardTitle>
        <CardDescription>
          {allDone ? "Your business is ready to sell." : `${doneCount} of ${steps.length} done.`}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        <ol className="grid gap-2">
          {steps.map((step, index) => (
            <li key={step.id} className="flex gap-3 text-sm" data-testid={`setup-step-${step.id}`}
              data-done={step.done}>
              <span aria-hidden className={`mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border text-xs ${step.done ? "border-success bg-success text-status-foreground" : ""}`}>
                {step.done ? <Check className="size-3.5" strokeWidth={3} /> : index + 1}
              </span>
              <span className="grid gap-0.5">
                <span className={step.done ? "text-muted-foreground line-through" : "font-medium"}>
                  {step.href && !step.done ? (
                    <Link href={step.href} className="underline underline-offset-2">{step.label}</Link>
                  ) : (
                    step.label
                  )}
                  <span className="sr-only">{step.done ? " (done)" : " (to do)"}</span>
                </span>
                {!step.done && <span className="text-muted-foreground">{step.hint}</span>}
              </span>
            </li>
          ))}
        </ol>
        <div>
          <Button type="button" size="sm" variant={allDone ? "default" : "ghost"} onClick={hide}>
            {allDone ? "Close" : "Hide this list"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
