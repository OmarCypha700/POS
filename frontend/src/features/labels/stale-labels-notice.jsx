"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { useSync } from "@/features/sync/sync-provider";
import { api } from "@/services/api/client";

import { staleText } from "./labels-logic";

/**
 * After prices change (a product edit or an approved price run), says how many shelf labels
 * now show an old price, with a link to print them (doc 22 §5.3). Shows nothing to people
 * who can't print labels, on plans without labels, or when every label is current.
 * `check` changes each time prices may have changed; nothing is fetched while it is 0.
 */
export function StaleLabelsNotice({ check }) {
  const { till, online } = useSync();
  const allowed = (till.context?.permissions ?? []).includes("labels.label.print");
  const [count, setCount] = useState(0);

  useEffect(() => {
    if (!check || !allowed || !online) return undefined;
    let cancelled = false;
    api.get("/api/v1/label-status").then(
      (status) => !cancelled && setCount(status.out_of_date_count),
      () => !cancelled && setCount(0),
    );
    return () => {
      cancelled = true;
    };
  }, [check, allowed, online]);

  if (!check || !allowed || !count) return null;
  return (
    <p role="status" className="rounded-xl border border-highlight/45 bg-highlight/10 px-3 py-2 text-sm">
      {staleText(count)}{" "}
      <Link href="/labels/#out-of-date" className="font-medium underline">
        Print them
      </Link>
    </p>
  );
}
