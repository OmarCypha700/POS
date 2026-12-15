"""The customer screen's logo and promotions (step 29.3, doc 29, ADR-064).

Images are kept in the business record as small data addresses, resized by the browser before
they are sent, so no file storage is needed and they travel with the business in an export.
This module is the server's own check of them: type, size and that the bytes really are that
kind of image. A till draws only what passes here.
"""

import base64
import binascii
import hashlib
import re

from django.db import transaction

from apps.audit import services as audit
from apps.platform_core.errors import ConflictError, DomainError

from .models import DisplaySlide
from .services import primary_organisation

MAX_IMAGE_CHARS = 400_000  # about 300 KB of picture once decoded
MAX_SLIDES = 12
_DATA_URL = re.compile(r"^data:image/(png|jpeg|webp|gif);base64,([A-Za-z0-9+/]+={0,2})$")
# The first bytes of each type, so a file can't pass as a picture by its label alone.
_MAGIC = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpeg": (b"\xff\xd8\xff",),
    "gif": (b"GIF87a", b"GIF89a"),
    "webp": (b"RIFF",),
}


def clean_image(value):
    """The image data address if it is a valid small picture, "" if empty, else DomainError."""
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) > MAX_IMAGE_CHARS:
        raise DomainError("The picture is too large. Use one under 300 KB.", code="image_too_large")
    match = _DATA_URL.match(value)
    if not match:
        raise DomainError("Use a PNG, JPEG, WebP or GIF picture.", code="image_not_valid")
    kind, payload = match.groups()
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise DomainError("The picture could not be read.", code="image_not_valid") from None
    if not raw.startswith(_MAGIC[kind]) or (kind == "webp" and raw[8:12] != b"WEBP"):
        raise DomainError("The file is not the kind of picture it says.", code="image_not_valid")
    return value


def clean_slide(data, *, current=None):
    """Validated fields for a slide from `data`, the rest taken from `current` (or defaults)."""

    def pick(name, default=""):
        if name in data:
            return data[name]
        return getattr(current, name) if current is not None else default

    kind = pick("kind", None)
    if kind not in DisplaySlide.Kind.values:
        raise DomainError("Choose a picture or a headline.", code="slide_kind")
    fields = {
        "kind": kind,
        "headline": (pick("headline") or "").strip(),
        "body": (pick("body") or "").strip(),
        "image": clean_image(pick("image")),
        "starts_on": pick("starts_on", None),
        "ends_on": pick("ends_on", None),
        "is_active": bool(pick("is_active", True)),
    }
    if kind == DisplaySlide.Kind.IMAGE:
        if not fields["image"]:
            raise DomainError("Add the picture for this slide.", code="slide_image_missing")
        fields["body"] = ""
    else:
        if not fields["headline"]:
            raise DomainError("Write the headline for this slide.", code="slide_headline_missing")
        fields["image"] = ""
    if fields["starts_on"] and fields["ends_on"] and fields["ends_on"] < fields["starts_on"]:
        raise DomainError("The end date is before the start date.", code="slide_dates")
    return fields


def _slide_summary(slide):
    return {
        "kind": slide.kind,
        "headline": slide.headline,
        "has_picture": bool(slide.image),
        "starts_on": slide.starts_on.isoformat() if slide.starts_on else None,
        "ends_on": slide.ends_on.isoformat() if slide.ends_on else None,
        "is_active": slide.is_active,
    }


@transaction.atomic
def set_logo(*, actor, logo):
    org = primary_organisation()
    logo = clean_image(logo)
    before = bool(org.display_logo)
    org.display_logo = logo
    org.save(update_fields=["display_logo", "updated_at"])
    audit.record(
        action="display.logo_changed",
        target_type="organisation",
        target_id=org.id,
        actor=actor,
        before={"logo": "set" if before else "none"},
        after={"logo": "set" if logo else "none"},
    )
    return org


@transaction.atomic
def create_slide(*, actor, **data):
    if DisplaySlide.objects.count() >= MAX_SLIDES:
        raise ConflictError(
            f"A shop can have {MAX_SLIDES} promotions. Remove one first.", code="too_many_slides"
        )
    fields = clean_slide(data)
    last = DisplaySlide.objects.order_by("-position").first()
    slide = DisplaySlide.objects.create(**fields, position=(last.position + 1) if last else 0)
    audit.record(
        action="display.slide_added",
        target_type="display_slide",
        target_id=slide.id,
        actor=actor,
        after=_slide_summary(slide),
    )
    return slide


@transaction.atomic
def update_slide(slide, *, actor, **data):
    before = _slide_summary(slide)
    fields = clean_slide(data, current=slide)
    for name, value in fields.items():
        setattr(slide, name, value)
    if "position" in data:
        slide.position = max(0, int(data["position"]))
    slide.save()
    audit.record(
        action="display.slide_changed",
        target_type="display_slide",
        target_id=slide.id,
        actor=actor,
        before=before,
        after=_slide_summary(slide),
    )
    return slide


@transaction.atomic
def delete_slide(slide, *, actor):
    before = _slide_summary(slide)
    slide_id = slide.id
    slide.delete()
    audit.record(
        action="display.slide_removed",
        target_type="display_slide",
        target_id=slide_id,
        actor=actor,
        before=before,
    )


def till_profile():
    """What a till shows and caches: the name, the logo and the promotions that are switched
    on (the till applies the dates, on its own clock, so it works offline)."""
    org = primary_organisation()
    slides = DisplaySlide.objects.filter(is_active=True)
    return {
        "name": (org.trading_name or org.legal_name) if org else "",
        "logo": org.display_logo if org else "",
        "slides": [
            {
                "id": str(s.id),
                "kind": s.kind,
                "headline": s.headline,
                "body": s.body,
                "image": s.image,
                "starts_on": s.starts_on.isoformat() if s.starts_on else None,
                "ends_on": s.ends_on.isoformat() if s.ends_on else None,
                "is_active": True,
            }
            for s in slides
        ],
    }


def profile_version(profile=None):
    """A short fingerprint of the profile, sent in /me so a till fetches the pictures only
    when something changed."""
    profile = profile or till_profile()
    digest = hashlib.sha256()
    digest.update(profile["name"].encode())
    digest.update(profile["logo"].encode())
    for slide in profile["slides"]:
        for key in ("id", "kind", "headline", "body", "image", "starts_on", "ends_on"):
            digest.update(str(slide[key]).encode())
    return digest.hexdigest()[:16]


def till_version(membership, device):
    """The /me section: the version of the profile, not the profile."""
    return profile_version()
