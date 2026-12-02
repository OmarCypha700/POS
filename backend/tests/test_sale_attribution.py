"""ADR-050: a sale is credited to the member who made it, even when another member's sign-in
sends it later (the step 2.5 known limitation)."""

from datetime import UTC, datetime, timedelta

import pytest
from rest_framework.test import APIClient

from conftest import PASSWORD, authed_client, device_payload

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


def sign_in(email, device):
    resp = APIClient().post(
        "/api/v1/auth/login",
        {"identifier": email, "password": PASSWORD, "device": device},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    client = authed_client(resp.json()["access_token"])
    client.membership_id = resp.json()["membership_id"]
    return client


@pytest.fixture
def shop(make_business):
    biz = make_business()
    for name in ("Ama", "Kojo"):
        biz.add_staff("cashier", "register", [biz.register_id], name=name)
    members = {m["user"]["display_name"]: m for m in biz.client.get("/api/v1/members").json()}
    soap = product(biz.client, "Soap", "5.00", stock=50, branch=biz.branch_id)
    till_device = {**device_payload("Shared till"), "register_id": biz.register_id}
    return biz, members, soap, till_device


def emails(biz):
    return {
        m["user"]["display_name"]: m["user"]["email"]
        for m in biz.client.get("/api/v1/members").json()
    }


def test_sale_made_by_one_cashier_and_sent_after_another_signs_in_is_credited_correctly(shop):
    biz, members, soap, till_device = shop
    addresses = emails(biz)

    ama = sign_in(addresses["Ama"], till_device)  # Ama uses the shared till...
    event = Till(ama, biz.register_id).sale([(soap, 1)], seller=ama.membership_id)
    # ...signs out before the sale is sent; Kojo signs in on the same till and it goes up.
    kojo = sign_in(addresses["Kojo"], till_device)
    result = Till(kojo, biz.register_id).push_one(event)

    assert result["status"] == "accepted", result
    sale = biz.client.get(f"/api/v1/sales/{result['sale_id']}").json()
    assert sale["membership"] == ama.membership_id

    audit = biz.client.get("/api/v1/audit-events?action=sale.recorded").json()["results"][0]
    assert audit["actor_membership_id"] == ama.membership_id
    assert audit["after"]["sent_by_membership_id"] == kojo.membership_id


def test_seller_who_never_signed_in_on_that_device_is_not_accepted(shop):
    biz, members, soap, till_device = shop
    addresses = emails(biz)
    kojo = sign_in(addresses["Kojo"], till_device)
    ama_elsewhere = sign_in(addresses["Ama"], device_payload("Ama's own phone"))

    # Kojo's till claims Ama made a sale, but Ama never signed in on this till.
    event = Till(kojo, biz.register_id).sale([(soap, 1)], seller=ama_elsewhere.membership_id)
    result = Till(kojo, biz.register_id).push_one(event)

    assert result["status"] == "accepted_with_conflict"  # kept, never refused
    assert [c["type"] for c in result["conflicts"]] == ["seller_unverified"]
    sale = biz.client.get(f"/api/v1/sales/{result['sale_id']}").json()
    assert sale["membership"] == kojo.membership_id  # credited to the sender
    flag = biz.client.get(f"/api/v1/conflicts/{result['conflicts'][0]['id']}").json()
    assert flag["details"]["claimed_seller_membership_id"] == ama_elsewhere.membership_id


def test_seller_claim_dated_before_their_first_sign_in_on_the_device_is_not_accepted(shop):
    biz, members, soap, till_device = shop
    addresses = emails(biz)
    ama = sign_in(addresses["Ama"], till_device)
    yesterday = datetime.now(UTC) - timedelta(days=1)
    event = Till(ama, biz.register_id).sale(
        [(soap, 1)], seller=ama.membership_id, created_at=yesterday
    )
    kojo = sign_in(addresses["Kojo"], till_device)
    result = Till(kojo, biz.register_id).push_one(event)
    assert "seller_unverified" in [c["type"] for c in result["conflicts"]]


def test_seller_from_another_business_is_not_accepted(make_business, shop):
    biz, members, soap, till_device = shop
    other = make_business()
    kojo = sign_in(emails(biz)["Kojo"], till_device)
    event = Till(kojo, biz.register_id).sale([(soap, 1)], seller=other.membership_id)
    result = Till(kojo, biz.register_id).push_one(event)
    assert [c["type"] for c in result["conflicts"]] == ["seller_unverified"]


def test_events_without_a_seller_are_still_accepted_and_credited_to_the_sender(shop):
    """v1 events queued by older app versions keep working."""
    biz, members, soap, till_device = shop
    kojo = sign_in(emails(biz)["Kojo"], till_device)
    result = Till(kojo, biz.register_id).push_one(Till(kojo, biz.register_id).sale([(soap, 1)]))
    assert result["status"] == "accepted"
    assert biz.client.get(f"/api/v1/sales/{result['sale_id']}").json()["membership"] == (
        kojo.membership_id
    )


def test_v2_event_without_the_seller_field_is_malformed(shop):
    biz, members, soap, till_device = shop
    kojo = sign_in(emails(biz)["Kojo"], till_device)
    till = Till(kojo, biz.register_id)
    event = till.sale([(soap, 1)], seller=kojo.membership_id)
    del event["payload"]["sale"]["seller_membership_id"]
    result = till.push_one(event)
    assert result["status"] == "rejected" and result["error_code"] == "invalid_event"
