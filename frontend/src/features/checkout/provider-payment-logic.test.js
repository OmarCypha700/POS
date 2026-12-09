import { describe, expect, it } from "vitest";

import {
  gatewayAvailable,
  linkAvailable,
  linkMethodsText,
  paidPaymentRow,
  paymentState,
  requestBody,
  secondsLeft,
} from "./provider-payment-logic";

const GATEWAY = { provider: "paystack", name: "Paystack", channels: { momo: ["mtn", "telecel", "airteltigo"] }, needs_email: true };
const OPTS = { gateway: GATEWAY, currency: "GHS", registerId: "r1", id: "a1" };

describe("asking for a payment through the provider", () => {
  it("is offered only online, with an account and the permission", () => {
    const context = { payment_gateway: GATEWAY, permissions: ["payments.gateway.use"] };
    expect(gatewayAvailable(context, true)).toBe(true);
    expect(gatewayAvailable(context, false)).toBe(false);
    expect(gatewayAvailable({ ...context, payment_gateway: null }, true)).toBe(false);
    expect(gatewayAvailable({ ...context, permissions: [] }, true)).toBe(false);
  });

  it("checks the form and never makes up an email", () => {
    const form = { amount: "46", network: "mtn", phone: "055 123 4987", email: "a@example.com" };
    expect(requestBody(form, OPTS).body).toEqual({
      id: "a1", register: "r1", amount: "46.00", channel: "momo", network: "mtn", phone: "0551234987",
      customer_email: "a@example.com",
    });
    expect(requestBody({ ...form, email: "" }, OPTS).problem).toMatch(/needs the customer's email/);
    expect(requestBody({ ...form, email: "" }, { ...OPTS, gateway: { ...GATEWAY, needs_email: false } }).body).not.toHaveProperty(
      "customer_email",
    );
    expect(requestBody({ ...form, phone: "123" }, OPTS).problem).toMatch(/mobile money number/);
    expect(requestBody({ ...form, network: "" }, OPTS).problem).toMatch(/network/);
    expect(requestBody({ ...form, amount: "0" }, OPTS).problem).toMatch(/amount/);
    expect(requestBody({ ...form, email: "nope" }, OPTS).problem).toMatch(/email/);
  });

  it("shows only what the server says, and stops waiting after the timeout", () => {
    expect(paymentState({ status: "succeeded" }).state).toBe("paid");
    expect(paymentState({ status: "failed", message: "Declined." }).text).toBe("The payment did not go through. Declined.");
    expect(paymentState({ status: "mismatch" }).state).toBe("not_paid");
    expect(paymentState({ status: "pending", message: "Approve on your phone" }, { now: 1, timeoutAt: 10 })).toEqual({
      state: "waiting",
      text: "Approve on your phone",
    });
    expect(paymentState({ status: "pending" }, { now: 10, timeoutAt: 10 }).state).toBe("timed_out");
    expect(secondsLeft(10500, 1000)).toBe(10);
  });

  it("turns a confirmed payment into a locked row for what was confirmed", () => {
    const row = paidPaymentRow(
      { id: "a1", channel: "momo", confirmed_amount: "46.0000", reference: "acp_1" },
      "GHS",
      "k",
    );
    expect(row).toEqual({ key: "k", method: "momo", amount: "46.00", reference: "acp_1", payment_attempt_id: "a1", verified: true });
  });

  it("asks for a QR checkout page with no number, and the row takes how the customer paid", () => {
    const gateway = { name: "Paystack", needs_email: true, channels: { momo: ["mtn"] }, link_methods: ["momo", "card"] };
    expect(linkAvailable(gateway)).toBe(true);
    expect(linkAvailable({ ...gateway, link_methods: [] })).toBe(false);
    expect(linkMethodsText(gateway)).toBe("MoMo or card");
    const ctx = { gateway, currency: "GHS", registerId: "r1", id: "a1" };
    expect(requestBody({ way: "link", amount: "10", email: "" }, ctx).problem).toMatch(/email/);
    expect(requestBody({ way: "link", amount: "10", email: "ama@example.com" }, ctx).body).toEqual({
      id: "a1",
      register: "r1",
      amount: "10.00",
      channel: "link",
      customer_email: "ama@example.com",
    });
    const row = paidPaymentRow(
      { id: "a1", channel: "link", paid_method: "card", confirmed_amount: "10.0000", reference: "acp_1" },
      "GHS",
      "v1",
    );
    expect(row).toMatchObject({ method: "card", amount: "10.00", payment_attempt_id: "a1" });
  });
});
