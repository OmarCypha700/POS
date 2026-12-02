"""Money and quantity validation (ADR-031). Amounts are Decimal end to end."""

from decimal import Decimal, InvalidOperation

from .errors import DomainError

# ISO 4217 minor units for currencies we expect; others default to 2.
MINOR_UNITS = {"GHS": 2, "USD": 2, "EUR": 2, "GBP": 2, "NGN": 2, "XOF": 0}
QUANTITY_PLACES = 3


def minor_units(currency):
    return MINOR_UNITS.get(currency, 2)


def _to_decimal(value, field):
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise DomainError(f"{field} must be a number.", code="invalid_amount") from exc
    if not number.is_finite():
        raise DomainError(f"{field} must be a number.", code="invalid_amount")
    return number


def validate_money(value, currency, *, field="Amount", allow_negative=False):
    """Return a Decimal with at most the currency's minor units, or raise invalid_amount."""
    amount = _to_decimal(value, field)
    if not allow_negative and amount < 0:
        raise DomainError(f"{field} cannot be negative.", code="invalid_amount")
    places = minor_units(currency)
    if amount != amount.quantize(Decimal(1).scaleb(-places)):
        raise DomainError(
            f"{field} can have at most {places} decimal places for {currency}.",
            code="invalid_amount",
        )
    return amount


def format_money(amount, currency):
    """Decimal string at the currency's precision (e.g. "37.50"), for audit records and
    messages. None stays None."""
    if amount is None:
        return None
    return str(Decimal(amount).quantize(Decimal(1).scaleb(-minor_units(currency))))


def validate_quantity(value, *, field="Quantity", allow_negative=True, allow_zero=True):
    quantity = _to_decimal(value, field)
    if quantity != quantity.quantize(Decimal(1).scaleb(-QUANTITY_PLACES)):
        raise DomainError(
            f"{field} can have at most {QUANTITY_PLACES} decimal places.",
            code="invalid_quantity",
        )
    if not allow_negative and quantity < 0:
        raise DomainError(f"{field} cannot be negative.", code="invalid_quantity")
    if not allow_zero and quantity == 0:
        raise DomainError(f"{field} cannot be zero.", code="invalid_quantity")
    return quantity
