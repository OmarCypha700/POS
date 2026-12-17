"use client";

import { ProfileScreenSkeleton } from "@/components/skeleton-screens";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApprovalPinCard } from "@/features/approvals/approvals";
import { TwoStepCard } from "@/features/auth/two-step";
import { FEATURE_TWO_STEP } from "@/features/auth/two-step-logic";
import { MyPasswordCard } from "@/features/staff/staff";
import { useSync } from "@/features/sync/sync-provider";

/** The signed-in person's own things: who they are here, their password, PIN and sign-in.
 * The details show offline; changing anything needs the server. */
export function Profile() {
  const { till, online } = useSync();
  const context = till.context;
  if (!context) return <ProfileScreenSkeleton />;
  const permissions = context.permissions ?? [];
  const details = [
    ["Name", context.user_name],
    ["Email", context.user_email],
    ["Phone", context.user_phone],
    ["Business", context.business_name],
    ["Branch", context.branch_name ?? context.branch_code],
    ["Till", context.register_code],
  ].filter(([, value]) => value);

  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Your profile</h1>
        {!online && <p className="text-sm text-muted-foreground">Connect to change your password or PIN.</p>}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Your details</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm" data-testid="profile-details">
            {details.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="min-w-0 break-words">{value}</dd>
              </div>
            ))}
          </dl>
        </CardContent>
      </Card>
      {online && <MyPasswordCard />}
      {online && permissions.includes("approvals.request.approve") && <ApprovalPinCard />}
      {FEATURE_TWO_STEP && online && <TwoStepCard business={context.business_name} />}
    </section>
  );
}
