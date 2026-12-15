"""The customer screen's logo and promotions (step 29.3, doc 29, ADR-064)."""

import base64

import pytest

from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context

# Tiny but real files: the first bytes decide, not the label.
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 40).decode()
JPEG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + b"x" * 40).decode()
WEBP = "data:image/webp;base64," + base64.b64encode(b"RIFF\x00\x00\x00\x00WEBPVP8 ").decode()
SVG = "data:image/svg+xml;base64," + base64.b64encode(b"<svg onload='x()'/>").decode()
FAKE_PNG = "data:image/png;base64," + base64.b64encode(b"<html>not a picture</html>").decode()

LOGO = "/api/v1/organisation/display"
SLIDES = "/api/v1/display-slides"
TILL = "/api/v1/display"


def text_slide(**extra):
    return {
        "kind": "text",
        "headline": "Fresh bread every morning",
        "body": "Baked at 6am",
        **extra,
    }


@pytest.fixture
def shop(make_business):
    return make_business(plan="business")


# --- the logo ------------------------------------------------------------------------


def test_the_owner_sets_and_removes_the_logo(shop):
    assert shop.client.get(LOGO).json() == {"logo": ""}
    resp = shop.client.patch(LOGO, {"logo": PNG}, format="json")
    assert resp.status_code == 200, resp.json()
    assert shop.client.get(LOGO).json()["logo"] == PNG
    assert shop.client.patch(LOGO, {"logo": ""}, format="json").json() == {"logo": ""}


@pytest.mark.parametrize("image", [JPEG, WEBP])
def test_other_picture_types_are_accepted(shop, image):
    assert shop.client.patch(LOGO, {"logo": image}, format="json").status_code == 200


@pytest.mark.parametrize(
    "logo, code",
    [
        (SVG, "image_not_valid"),  # a script can ride in an SVG
        (FAKE_PNG, "image_not_valid"),  # labelled as a PNG, not one
        ("https://example.test/logo.png", "image_not_valid"),  # nothing is loaded from elsewhere
        ("data:image/png;base64,@@@@", "image_not_valid"),
        ("data:image/png;base64," + "A" * 400_001, "image_too_large"),
    ],
)
def test_a_logo_that_is_not_a_small_picture_is_refused(shop, logo, code):
    resp = shop.client.patch(LOGO, {"logo": logo}, format="json")
    assert resp.status_code == 400
    assert resp.json()["code"] == code
    assert shop.client.get(LOGO).json()["logo"] == ""


def test_changing_the_logo_is_audited_without_the_picture(shop):
    shop.client.patch(LOGO, {"logo": PNG}, format="json")
    with tenant_context(shop.tenant_id):
        event = AuditEvent.objects.filter(action="display.logo_changed").latest("seq")
    assert event.after == {"logo": "set"}
    assert PNG not in str(event.after) + str(event.before)


# --- promotions ----------------------------------------------------------------------


def test_slides_are_added_changed_and_removed(shop):
    made = shop.client.post(SLIDES, text_slide(), format="json")
    assert made.status_code == 201, made.json()
    slide = made.json()
    assert slide["position"] == 0 and slide["is_active"] is True
    second = shop.client.post(
        SLIDES, {"kind": "image", "image": PNG, "headline": "Fanta offer"}, format="json"
    ).json()
    assert second["position"] == 1 and second["body"] == ""
    changed = shop.client.patch(
        f"{SLIDES}/{slide['id']}", {"headline": "Warm bread", "is_active": False}, format="json"
    )
    assert changed.status_code == 200 and changed.json()["headline"] == "Warm bread"
    assert [s["headline"] for s in shop.client.get(SLIDES).json()["results"]] == [
        "Warm bread",
        "Fanta offer",
    ]
    assert shop.client.delete(f"{SLIDES}/{slide['id']}").status_code == 204
    assert [s["id"] for s in shop.client.get(SLIDES).json()["results"]] == [second["id"]]
    with tenant_context(shop.tenant_id):
        actions = set(
            AuditEvent.objects.filter(action__startswith="display.slide").values_list(
                "action", flat=True
            )
        )
    assert actions == {"display.slide_added", "display.slide_changed", "display.slide_removed"}


@pytest.mark.parametrize(
    "body, code",
    [
        ({"headline": "x"}, "slide_kind"),
        ({"kind": "banner"}, "validation_error"),  # not one of the two kinds
        ({"kind": "text", "headline": "  "}, "slide_headline_missing"),
        ({"kind": "image"}, "slide_image_missing"),
        ({"kind": "image", "image": SVG}, "image_not_valid"),
        (
            {
                "kind": "text",
                "headline": "Sale",
                "starts_on": "2026-12-20",
                "ends_on": "2026-12-10",
            },
            "slide_dates",
        ),
    ],
)
def test_a_slide_that_cannot_be_shown_is_refused(shop, body, code):
    resp = shop.client.post(SLIDES, body, format="json")
    assert resp.status_code == 400, resp.json()
    assert resp.json()["code"] == code


def test_a_shop_has_at_most_twelve_promotions(shop):
    for _ in range(12):
        assert shop.client.post(SLIDES, text_slide(), format="json").status_code == 201
    resp = shop.client.post(SLIDES, text_slide(), format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "too_many_slides"


# --- who may, and what a till gets -----------------------------------------------------


def test_only_owners_and_general_managers_manage_the_display(shop):
    slide = shop.client.post(SLIDES, text_slide(), format="json").json()
    manager = shop.add_staff("general_manager")
    assert manager.patch(LOGO, {"logo": PNG}, format="json").status_code == 200
    assert manager.post(SLIDES, text_slide(), format="json").status_code == 201
    for role in ("cashier", "supervisor", "branch_manager", "accountant", "auditor"):
        staff = (
            shop.add_staff(role, "branch", [shop.branch_id])
            if role in ("cashier", "supervisor", "branch_manager")
            else shop.add_staff(role)
        )
        assert staff.get(LOGO).status_code == 403, role
        assert staff.patch(LOGO, {"logo": PNG}, format="json").status_code == 403, role
        assert staff.get(SLIDES).status_code == 403, role
        assert staff.post(SLIDES, text_slide(), format="json").status_code == 403, role
        assert staff.delete(f"{SLIDES}/{slide['id']}").status_code == 403, role


def test_every_till_gets_the_profile_with_only_the_slides_that_are_on(shop):
    shop.client.patch(LOGO, {"logo": PNG}, format="json")
    shop.client.post(SLIDES, text_slide(), format="json")
    off = shop.client.post(SLIDES, text_slide(headline="Old offer"), format="json").json()
    shop.client.patch(f"{SLIDES}/{off['id']}", {"is_active": False}, format="json")
    cashier = shop.add_staff("cashier", "branch", [shop.branch_id])
    profile = cashier.get(TILL).json()
    assert profile["logo"] == PNG
    assert [s["headline"] for s in profile["slides"]] == ["Fresh bread every morning"]
    assert profile["name"]


def test_the_till_is_told_when_the_profile_changes(shop):
    first = shop.client.get("/api/v1/auth/me").json()["display_version"]
    assert first == shop.client.get(TILL).json()["version"]
    shop.client.patch(LOGO, {"logo": PNG}, format="json")
    second = shop.client.get("/api/v1/auth/me").json()["display_version"]
    assert second != first
    shop.client.post(SLIDES, text_slide(), format="json")
    third = shop.client.get("/api/v1/auth/me").json()["display_version"]
    assert third not in (first, second)
    assert shop.client.get("/api/v1/auth/me").json()["display_version"] == third  # stable


def test_each_business_has_its_own_logo_and_promotions(shop, make_business):
    other = make_business(plan="business")
    shop.client.patch(LOGO, {"logo": PNG}, format="json")
    mine = shop.client.post(SLIDES, text_slide(), format="json").json()
    assert other.client.get(LOGO).json()["logo"] == ""
    assert other.client.get(SLIDES).json()["results"] == []
    assert other.client.get(TILL).json()["slides"] == []
    assert (
        other.client.patch(
            f"{SLIDES}/{mine['id']}", {"headline": "Mine now"}, format="json"
        ).status_code
        == 404
    )
    assert other.client.delete(f"{SLIDES}/{mine['id']}").status_code == 404
