"use client";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useTillSwitch, writeSwitch } from "@/features/customer-display/till-display";

/**
 * Settings → this till uses a customer screen (doc 29 §4.7). Shown only when the business has
 * the Customer screen feature on. The choice is kept on this device, so each till of a
 * business decides for itself; it is off until chosen.
 */
export function TillDisplayCard() {
  const on = useTillSwitch();
  return (
    <Card>
      <CardHeader>
        <CardTitle>Customer screen on this till</CardTitle>
        <CardDescription>
          Show the sale and the total to the customer on a second screen. When this is on, the till has a
          Customer screen button that opens it in its own window; drag that window to the second monitor.
          Selling is never affected, whether the window is open or not.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          size="sm"
          variant={on ? "default" : "outline"}
          aria-pressed={on}
          onClick={() => writeSwitch(!on)}
        >
          {on ? "On for this till" : "Off for this till"}
        </Button>
        <p className="text-sm text-muted-foreground">{on ? "The button is on the checkout page." : "No button on the checkout page."}</p>
      </CardContent>
    </Card>
  );
}
