"""A simulated till for sync tests: builds sale.completed events and pushes them."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from apps.sales import calc

SALE_SCHEMA_VERSION = 1


def product(client, name="Milo 400g", price="35.00", stock=None, branch=None, **extra):
    """Create a product (and optionally its opening stock); return the API representation."""
    resp = client.post("/api/v1/products", {"name": name, "price": price, **extra}, format="json")
    assert resp.status_code == 201, resp.json()
    data = resp.json()
    if stock is not None:
        adj = client.post(
            "/api/v1/stock-adjustments",
            {"variant": data["variant_id"], "branch": branch, "counted_quantity": str(stock)},
            format="json",
        )
        assert adj.status_code == 201, adj.json()
    return data


class Till:
    def __init__(self, client, register_id, currency="GHS"):
        self.client = client
        self.register_id = str(register_id)
        self.currency = currency
        self.seq = 0

    def sale(
        self,
        items,
        *,
        tendered=None,
        seq=None,
        created_at=None,
        totals=None,
        key=None,
        sale_id=None,
        register_id=None,
        seller=None,
        tenders=None,
        customer_id=None,
    ):
        """items: list of (product_dict, quantity) or (product_dict, quantity, overrides).

        `tenders`: list of (method, amount) or (method, amount, reference); builds a v3 event
        (step 3.1), which also names the seller (the given one, or this till's member)."""
        if seq is None:
            self.seq += 1
            seq = self.seq
        lines = []
        for item in items:
            prod, qty = item[0], item[1]
            over = item[2] if len(item) > 2 else {}
            lines.append(
                {
                    "id": str(uuid.uuid4()),
                    "variant_id": over.get("variant_id", prod["variant_id"]),
                    "name": prod["name"],
                    "quantity": str(qty),
                    "unit_price": over.get("unit_price", _money(prod["price"])),
                    "price_version_id": over.get("price_version_id", prod["price_version_id"]),
                }
            )
        computed = calc.compute(
            [(Decimal(line["quantity"]), Decimal(line["unit_price"])) for line in lines],
            Decimal(tendered or "0"),
            self.currency,
        )
        if tendered is None:
            tendered = str(computed.total)
        event_id = str(uuid.uuid4())
        sale = {
            "id": sale_id or str(uuid.uuid4()),
            "register_id": register_id or self.register_id,
            "receipt_no": f"T-{seq:06d}",
            "currency": self.currency,
            "lines": lines,
            "tenders": (
                [
                    {
                        "id": str(uuid.uuid4()),
                        "method": t[0],
                        "amount": str(t[1]),
                        **({"reference": t[2]} if len(t) > 2 else {}),
                    }
                    for t in tenders
                ]
                if tenders is not None
                else [{"id": str(uuid.uuid4()), "method": "cash", "amount": str(tendered)}]
            ),
            "totals": totals or {"subtotal": str(computed.subtotal), "total": str(computed.total)},
        }
        if customer_id is not None:  # v4 (step 3.3)
            sale["customer_id"] = str(customer_id)
        if tenders is not None and seller is None:
            seller = self.member_id()
        if seller is not None:  # v2+ names the seller (ADR-050)
            sale["seller_membership_id"] = str(seller)
        return {
            "event_id": event_id,
            "idempotency_key": key or event_id,
            "type": "sale.completed",
            "schema": 4
            if customer_id is not None or any(t[0] == "credit" for t in tenders or [])
            else 3
            if tenders is not None
            else 2
            if seller is not None
            else SALE_SCHEMA_VERSION,
            "device_seq": seq,
            "device_created_at": (created_at or datetime.now(UTC)).isoformat(),
            "payload": {"sale": sale},
        }

    def member_id(self):
        if not hasattr(self, "_member_id"):
            self._member_id = self.client.get("/api/v1/auth/me").json()["membership_id"]
        return self._member_id

    def _envelope(self, event_type, payload, seq=None, created_at=None, key=None):
        if seq is None:
            self.seq += 1
            seq = self.seq
        event_id = str(uuid.uuid4())
        return {
            "event_id": event_id,
            "idempotency_key": key or event_id,
            "type": event_type,
            "schema": 1,
            "device_seq": seq,
            "device_created_at": (created_at or datetime.now(UTC)).isoformat(),
            "payload": payload,
        }

    def customer(self, name="Ama Serwaa", phone=None, credit_limit=None, customer_id=None, **kw):
        """A customer.created event (step 3.3). The new id is in payload.customer.id."""
        customer = {"id": customer_id or str(uuid.uuid4()), "name": name}
        if phone is not None:
            customer["phone"] = phone
        if credit_limit is not None:
            customer["credit_limit"] = str(credit_limit)
        return self._envelope("customer.created", {"customer": customer}, **kw)

    def payment(
        self,
        customer_id,
        amount,
        method="cash",
        reference=None,
        payment_id=None,
        register_id=...,
        recorded_by=None,
        **kw,
    ):
        """A customer.payment_recorded event (step 3.3)."""
        payment = {
            "id": payment_id or str(uuid.uuid4()),
            "customer_id": str(customer_id),
            "register_id": self.register_id if register_id is ... else register_id,
            "receipt_no": f"P-{self.seq + 1:06d}",
            "currency": self.currency,
            "method": method,
            "amount": str(amount),
            "recorded_by_membership_id": str(recorded_by or self.member_id()),
        }
        if reference is not None:
            payment["reference"] = reference
        return self._envelope("customer.payment_recorded", {"payment": payment}, **kw)

    def expense(
        self,
        amount,
        method="cash",
        category_id=None,
        note=None,
        reference=None,
        expense_id=None,
        register_id=...,
        recorded_by=None,
        **kw,
    ):
        """An expense.recorded event (step 3.4)."""
        expense = {
            "id": expense_id or str(uuid.uuid4()),
            "register_id": self.register_id if register_id is ... else register_id,
            "currency": self.currency,
            "method": method,
            "amount": str(amount),
            "recorded_by_membership_id": str(recorded_by or self.member_id()),
        }
        if category_id is not None:
            expense["category_id"] = str(category_id)
        if note is not None:
            expense["note"] = note
        if reference is not None:
            expense["reference"] = reference
        return self._envelope("expense.recorded", {"expense": expense}, **kw)

    def push(self, *events, schema_version=1, expect=200):
        resp = self.client.post(
            "/api/v1/sync/push",
            {
                "batch_id": str(uuid.uuid4()),
                "client_schema_version": schema_version,
                "app_version": "test",
                "events": list(events),
            },
            format="json",
        )
        assert resp.status_code == expect, resp.json()
        return resp.json()

    def push_one(self, event):
        return self.push(event)["results"][0]


def _money(value):
    """API prices come back with 4 places ("35.0000"); tills send currency precision."""
    return str(Decimal(value).quantize(Decimal("0.01")))


def past(minutes):
    return datetime.now(UTC) - timedelta(minutes=minutes)


def future(minutes):
    return datetime.now(UTC) + timedelta(minutes=minutes)
