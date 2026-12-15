"""The provider interface (doc 05 §8, ADR-052) and the list of providers this server offers.

An adapter talks to one provider. It never decides on its own that a sale is paid: services.py
does, from `verify()`, the server-to-server check. Adapters never log or return credentials.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings

from apps.platform_core.errors import DomainError

# Mobile money networks in Ghana, by our names (adapters map them to the provider's codes).
NETWORKS = {"mtn": "MTN", "telecel": "Telecel", "airteltigo": "AirtelTigo"}


class BadCredentials(DomainError):
    code = "bad_provider_credentials"
    title = "Those provider keys cannot be used"


class ProviderUnavailable(Exception):
    """The provider could not be reached or answered with an error. Nothing is decided."""


@dataclass
class InitiateResult:
    status: str  # pending | failed | unknown (we cannot tell whether it reached the provider)
    provider_reference: str = ""
    message: str = ""
    data: dict = field(default_factory=dict)  # kept on the attempt; never secrets


@dataclass
class CheckResult:
    status: str  # succeeded | failed | pending | not_found
    amount: Decimal | None = None
    currency: str = ""
    fee: Decimal | None = None  # only when the provider reports it
    provider_reference: str = ""
    message: str = ""
    method: str = ""  # how the customer paid, in our names (momo, card), when the provider says


@dataclass
class RefundResult:
    # pending | processed | failed | needs_attention | not_found (the provider has no such
    # refund: it was never received, so it may be sent again with the same reference)
    status: str
    provider_refund_id: str = ""
    message: str = ""
    data: dict = field(default_factory=dict)  # kept on the refund; never secrets


@dataclass
class SignatureResult:
    valid: bool
    detail: str = ""


@dataclass
class WebhookData:
    event_id: str
    event_type: str = ""
    reference: str = ""  # our PaymentAttempt.reference
    says: str = "other"  # succeeded | failed | other
    kind: str = "payment"  # payment | refund (step 6.4): which of ours to check


@dataclass
class SettlementItemData:
    amount: Decimal
    reference: str = ""  # ours, if the provider gives it back
    provider_reference: str = ""
    fee: Decimal | None = None


@dataclass
class SettlementData:
    settlement_id: str
    status: str
    currency: str
    gross_amount: Decimal
    net_amount: Decimal
    fees: Decimal | None = None
    settled_at: object = None  # an aware datetime, or None while pending
    items: list = field(default_factory=list)  # SettlementItemData


class PaymentProvider:
    code = ""
    name = ""
    modes = ("test", "live")
    channels = {"momo": tuple(NETWORKS)}
    signature_header = ""  # the HTTP header carrying the webhook signature
    needs_email = False  # whether the provider insists on the customer's email address
    # The keys the owner types in when connecting (step 6.3): name, label, required, help.
    key_fields = ()
    # Ways of paying offered on the provider's checkout page (step 6.3, a QR code at the till).
    # Empty: the provider has no checkout link here.
    link_methods = ()

    def clean_credentials(self, credentials, mode):
        """(credentials to store, a hint safe to show). Raise BadCredentials."""
        raise NotImplementedError

    def server_credentials(self):
        """(credentials, mode) from this server's environment, or None. Only dedicated and
        local servers may use it (one business, one provider account); a shared server never
        does, because its businesses must each take payments into their own account."""
        return None

    def check_account(self, credentials, mode):
        """(ok, message): whether the keys work. Raise ProviderUnavailable."""
        raise NotImplementedError

    def initiate(self, attempt, credentials, *, phone, network, email=""):
        """Ask the customer to pay. Raise ProviderUnavailable if the answer is unknown."""
        raise NotImplementedError

    def create_link(self, attempt, credentials, *, email=""):
        """A checkout page the customer opens on their own phone (from a QR code). Returns an
        InitiateResult whose data has `checkout_url`. Raise ProviderUnavailable."""
        raise NotImplementedError

    def verify(self, attempt, credentials):
        """The server-to-server check. Raise ProviderUnavailable."""
        raise NotImplementedError

    def refund(self, refund, attempt, credentials):
        """Send a refund (step 6.4) with our reference, so sending it twice refunds once.
        Returns RefundResult. Raise ProviderUnavailable when the answer is unknown."""
        raise NotImplementedError

    def check_refund(self, refund, credentials):
        """Where a refund stands, by our reference. Returns RefundResult. Raise
        ProviderUnavailable."""
        raise NotImplementedError

    def verify_signature(self, body, headers, credentials):
        raise NotImplementedError

    def signature_value(self, headers):
        """The signature as received, kept with the stored event."""
        return headers.get(self.signature_header, "")

    def parse_webhook(self, body):
        """WebhookData from a body whose signature is already checked. Raise ValueError."""
        raise NotImplementedError

    def settlements(self, account, credentials, *, since, until):
        """[SettlementData] the provider paid (or will pay) into the account between the
        dates, each with its payments (step 6.5). Raise ProviderUnavailable."""
        raise NotImplementedError


def registry():
    from .fake import FakeProvider
    from .paystack import PaystackProvider

    providers = {PaystackProvider.code: PaystackProvider()}
    if getattr(settings, "PAYMENTS_FAKE_PROVIDER", False):
        providers[FakeProvider.code] = FakeProvider()
    return providers


def get(code):
    return registry().get(code)
