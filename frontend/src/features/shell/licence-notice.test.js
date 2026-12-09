import { describe, expect, it } from "vitest";

import { LICENCE_NOTICE_PERMISSION, licenceNotice } from "./licence-notice";

const manager = [LICENCE_NOTICE_PERMISSION, "sales.sale.create"];
const cashier = ["sales.sale.create"];
const grace = { state: "grace", valid_until: "2027-01-10T00:00:00Z", grace_until: "2027-02-09T00:00:00Z" };

describe("licence notice", () => {
  it("says nothing while the licence is valid or where licences don't apply", () => {
    expect(licenceNotice({ state: "valid" }, manager)).toBeNull();
    expect(licenceNotice(null, manager)).toBeNull();
    expect(licenceNotice(undefined, manager)).toBeNull(); // an older server sends no licence
  });

  it("is shown to owners and managers, not cashiers", () => {
    expect(licenceNotice(grace, cashier)).toBeNull();
    expect(licenceNotice(grace, undefined)).toBeNull();
    expect(licenceNotice(grace, manager)).not.toBeNull();
  });

  it("gives the dates during grace and says selling never stops", () => {
    const { tone, text } = licenceNotice(grace, manager, "en-GB");
    expect(tone).toBe("warning");
    expect(text).toContain("10 January 2027");
    expect(text).toContain("9 February 2027");
    expect(text).toContain("Selling never stops");
  });

  it("says what is paused, and that selling is not, after grace or with no licence", () => {
    for (const state of ["admin_paused", "missing"]) {
      const { tone, text } = licenceNotice({ state }, manager);
      expect(tone).toBe("alert");
      expect(text).toMatch(/adding staff, branches and tills is paused/);
      expect(text).toMatch(/Selling.*work.*as normal/);
    }
  });
});
