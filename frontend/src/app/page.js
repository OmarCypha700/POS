"use client";

import { AppSkeleton } from "@/components/skeleton-screens";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { auth } from "@/services/api/auth";

/** Entry point: send signed-in devices to the business screen, others to sign-in. */
export default function Home() {
  const router = useRouter();
  useEffect(() => {
    router.replace(auth.isSignedIn() ? "/checkout/" : "/login/");
  }, [router]);
  return <AppSkeleton />;
}
