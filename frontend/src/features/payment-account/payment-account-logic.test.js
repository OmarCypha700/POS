import { describe, expect, it } from "vitest";

import { accountNoticeText, checkLine, choicesLeft, keysBody, webhookUrl, webhookWarning } from "./payment-account-logic";

const FIELDS = [
  { name: "secret_key", label: "Secret key", required: true, help: "" },
  { name: "webhook_secret", label: "Webhook signing secret", required: false, help: "" },
];

describe("payment account", () => {
  it("builds the webhook address from the API base, else the page", () => {
    expect(webhookUrl("/api/v1/payments/webhooks/paystack/x", "https://shop.example.com/", "http://a")).toBe(
      "https://shop.example.com/api/v1/payments/webhooks/paystack/x",
    );
    expect(webhookUrl("/p", "", "https://b.example.com")).toBe("https://b.example.com/p");
    expect(webhookUrl("", "https://a", "")).toBe("");
  });

  it("warns when the provider cannot reach the address", () => {
    expect(webhookWarning("http://localhost:8000/p")).toMatch(/https/);
    expect(webhookWarning("https://localhost/p")).toMatch(/only reachable/);
    expect(webhookWarning("https://192.168.1.4/p")).toMatch(/only reachable/);
    expect(webhookWarning("https://shop.example.com/p")).toBe("");
  });

  it("sends required keys and leaves out empty optional ones", () => {
    expect(keysBody(FIELDS, { secret_key: "" }).problem).toMatch(/secret key/);
    expect(keysBody(FIELDS, { secret_key: " sk_test_1 ", webhook_secret: " " })).toEqual({
      credentials: { secret_key: "sk_test_1" },
    });
  });

  it("offers only provider modes not yet connected", () => {
    const providers = [{ code: "paystack", name: "Paystack", modes: ["test", "live"] }];
    expect(choicesLeft(providers, [{ provider: "paystack", mode: "test" }])[0].modes).toEqual(["live"]);
    expect(choicesLeft(providers, [{ provider: "paystack", mode: "test" }, { provider: "paystack", mode: "live" }])).toEqual(
      [],
    );
  });

  it("says how the last key check went", () => {
    expect(checkLine({ last_check_ok: null })).toBe("Not checked yet.");
    expect(checkLine({ last_check_ok: false, last_check_message: "Bad key." })).toMatch(/did not work/);
  });

  it("tells the owner about a recent change, and warns when it was not them", () => {
    expect(accountNoticeText(null)).toBeNull();
    const mine = accountNoticeText({ what: "connected", at: "2026-12-15T10:00:00Z", by: "Ama", by_me: true });
    expect(mine).toMatch(/^You connected a payment account/);
    expect(mine).not.toMatch(/not expected/);
    const other = accountNoticeText({ what: "keys_replaced", at: "2026-12-15T10:00:00Z", by: "Kojo", by_me: false });
    expect(other).toMatch(/^Kojo replaced the payment account's keys/);
    expect(other).toMatch(/not expected/);
  });
});
