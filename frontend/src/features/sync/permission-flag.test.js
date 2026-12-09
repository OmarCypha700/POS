import { describe, expect, it } from "vitest";

import { permissionFlagMessage } from "./permission-flag";

describe("permission flags", () => {
  it("says what was done, not always 'sold'", () => {
    expect(permissionFlagMessage({ action: "sale.returned" })).toMatch(/^Items were returned/);
    expect(permissionFlagMessage({ action: "expense.recorded" })).toMatch(/^An expense/);
    expect(permissionFlagMessage({ action: "shift.opened" })).toMatch(/shift was opened/);
  });

  it("reads flags from before the action was named as sales", () => {
    expect(permissionFlagMessage({})).toMatch(/^Sold by someone/);
    expect(permissionFlagMessage({ action: "something.new" })).toMatch(/It was kept\.$/);
  });
});
