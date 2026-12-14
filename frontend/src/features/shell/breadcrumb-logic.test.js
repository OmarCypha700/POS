import { describe, expect, it } from "vitest";

import { navPath, pageTrail } from "./breadcrumb-logic";

describe("breadcrumbs", () => {
  it("leads back from a page that is not in the sidebar", () => {
    expect(pageTrail("/roles/")).toEqual([{ label: "Settings", href: "/settings/" }, { label: "Roles" }]);
    expect(pageTrail("/approval-rules/").map((c) => c.label)).toEqual(["Settings", "Approval rules"]);
    expect(pageTrail("/move-report/").map((c) => c.label)).toEqual(["Settings", "Move report"]);
  });

  it("shows none on pages in the sidebar", () => {
    expect(pageTrail("/checkout/")).toEqual([]);
    expect(pageTrail("/staff/")).toEqual([]);
  });

  it("marks the parent page in the sidebar", () => {
    expect(navPath("/roles/")).toBe("/settings/");
    expect(navPath("/sales/")).toBe("/sales/");
  });
});
