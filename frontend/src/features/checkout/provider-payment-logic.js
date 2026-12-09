import Big from "big.js";

import { formatAmount, parseAmount } from "@/domain/money";

/**
 * Asking the customer to pay through the business's provider (step 6.3, doc 21 §5.3), tested
 * without a browser. The till never decides on its own that a payment went through: it shows
 * what the server says after the server has asked the provider itself.
 */

export const NETWORK_LABELS = { mtn: "MTN", telecel: "Telecel", airteltigo: "AirtelTigo" };
export const POLL_MS = 3000;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Whether the till may offer Request payment: the business has an account, this person may
 * use it here (the server says so in /me), and the till is online. */
export function gatewayAvailable(context, online) {
  return Boolean(online && context?.payment_gateway && context.permissions?.includes("payments.gateway.use"));
}

/** Whether the provider can make a checkout page the customer opens from a QR code. */
export function linkAvailable(gateway) {
  return Boolean(gateway?.link_methods?.length);
}

/** The ways of paying a QR checkout page offers, for the cashier to say ("MoMo or card"). */
export function linkMethodsText(gateway) {
  const names = { momo: "MoMo", card: "card", bank_transfer: "bank transfer" };
  return (gateway?.link_methods ?? []).map((m) => names[m] ?? m).join(" or ");
}

/** The body for POST /payment-attempts, or the first problem with the form. `form.way` is
 * "momo" (a prompt on the customer's phone) or "link" (a QR code of the checkout page). */
export function requestBody(form, { gateway, currency, registerId, id, saleId }) {
  const amount = parseAmount(form.amount, currency);
  if (amount === null || new Big(amount).lte(0)) return { problem: "Enter the amount to ask for." };
  const email = String(form.email ?? "").trim();
  if (form.way === "link") {
    if (!linkAvailable(gateway)) return { problem: `${gateway.name} cannot show a QR code here.` };
    const problem = emailProblem(email, gateway);
    if (problem) return { problem };
    return {
      body: {
        id,
        register: registerId,
        ...(saleId ? { sale_id: saleId } : {}),
        amount,
        channel: "link",
        ...(email ? { customer_email: email } : {}),
      },
    };
  }
  const networks = gateway.channels?.momo ?? [];
  if (!networks.includes(form.network)) return { problem: "Choose the customer's network." };
  const digits = String(form.phone ?? "").replace(/\D/g, "");
  if (!(digits.length === 10 && digits.startsWith("0")) && !(digits.length === 12 && digits.startsWith("233"))) {
    return { problem: "Enter the customer's mobile money number, e.g. 024 123 4567." };
  }
  const problem = emailProblem(email, gateway);
  if (problem) return { problem };
  return {
    body: {
      id,
      register: registerId,
      ...(saleId ? { sale_id: saleId } : {}),
      amount,
      channel: "momo",
      network: form.network,
      phone: digits,
      ...(email ? { customer_email: email } : {}),
    },
  };
}

function emailProblem(email, gateway) {
  if (gateway.needs_email && !email) {
    return `${gateway.name} needs the customer's email address. If they have none, take the payment another way.`;
  }
  if (email && !EMAIL.test(email)) return "That email address does not look right.";
  return "";
}

const NOT_PAID = {
  failed: "The payment did not go through.",
  cancelled: "Stopped waiting.",
  expired: "The provider never answered.",
  mismatch: "The provider confirmed a different amount. It is not counted: a manager will check it.",
};

/** Where a payment stands for the till: waiting, paid, not_paid, or timed_out (the till stops
 * waiting after the timeout; the server keeps checking). */
export function paymentState(attempt, { now = Date.now(), timeoutAt } = {}) {
  if (!attempt) return { state: "waiting", text: "Asking the provider…" };
  if (attempt.status === "succeeded") return { state: "paid", text: `Paid, confirmed by the provider.` };
  if (NOT_PAID[attempt.status]) {
    const reason = attempt.status === "failed" && attempt.message ? ` ${attempt.message}` : "";
    return { state: "not_paid", text: `${NOT_PAID[attempt.status]}${reason}` };
  }
  if (timeoutAt && now >= timeoutAt) {
    return {
      state: "timed_out",
      text: "No answer yet. Take the payment another way. If the customer pays later, it shows on the Payments page as paid, not used.",
    };
  }
  return { state: "waiting", text: attempt.message || "Waiting for the customer to approve on their phone…" };
}

/** The payment row a confirmed payment becomes: locked, for exactly what the provider confirmed. */
export function paidPaymentRow(attempt, currency, key) {
  return {
    key,
    // A QR checkout page is paid however the customer chose there (MoMo or card).
    method: attempt.paid_method || attempt.channel,
    amount: formatAmount(attempt.confirmed_amount, currency),
    reference: attempt.reference,
    payment_attempt_id: attempt.id,
    verified: true,
  };
}

/** Seconds left before the till stops waiting. */
export function secondsLeft(timeoutAt, now = Date.now()) {
  return Math.max(0, Math.ceil((timeoutAt - now) / 1000));
}
