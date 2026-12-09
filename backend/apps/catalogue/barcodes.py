"""Barcode numbers: check digits, what kind a code is, and in-store numbers (step 7.1,
doc 22 §5.4, ADR-053).

- EAN-13, EAN-8 and UPC-A (GTIN-13, GTIN-8, GTIN-12) end in a check digit: the other digits
  weighted 3 and 1 alternately from the right, and the digit that brings the sum to a
  multiple of 10. A code of 8, 12 or 13 digits must have the right one, or it is refused.
- Anything else (letters, other lengths) is the business's own code, printed as Code 128.
- In-store codes use GS1's range for numbers used within a company: "04", 10 digits the
  business chooses, then the check digit (S10 §3). They only work inside the shop.

Pure functions: no database, used by catalogue services and label printing.
"""

GTIN_LENGTHS = {8: "ean8", 12: "upca", 13: "ean13"}
IN_STORE_PREFIX = "04"
IN_STORE_LENGTH = 13
CODE128_MAX = 48  # longer codes do not fit any label we print


def gtin_check_digit(body):
    """The check digit for the digits before it (a str of digits)."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return str((10 - total % 10) % 10)


def is_gtin_shaped(code):
    return code.isascii() and code.isdigit() and len(code) in GTIN_LENGTHS


def has_valid_check_digit(code):
    return is_gtin_shaped(code) and gtin_check_digit(code[:-1]) == code[-1]


def kind_of(code):
    """'ean13', 'upca', 'ean8' for a valid GTIN; 'code128' for the business's own codes;
    None when the code cannot be printed as a barcode at all."""
    if is_gtin_shaped(code):
        return GTIN_LENGTHS[len(code)] if has_valid_check_digit(code) else None
    if 0 < len(code) <= CODE128_MAX and all(32 <= ord(c) < 127 for c in code):
        return "code128"
    return None


def problem_with(code):
    """Why an entered code is refused, or None. Only codes shaped like supplier barcodes are
    checked; other codes are the business's own and stay as they are."""
    if is_gtin_shaped(code) and not has_valid_check_digit(code):
        right = gtin_check_digit(code[:-1])
        return (
            f"Barcode '{code}' has a wrong check digit (the last digit should be {right}). "
            "Scan it again or check the number on the pack."
        )
    return None


def is_in_store(code):
    return (
        len(code) == IN_STORE_LENGTH
        and code.startswith(IN_STORE_PREFIX)
        and has_valid_check_digit(code)
    )


def in_store_code(number):
    """The in-store EAN-13 for a business's own running number (1, 2, 3…)."""
    body = f"{IN_STORE_PREFIX}{number:010d}"
    if len(body) != IN_STORE_LENGTH - 1:
        raise ValueError("No in-store numbers left")
    return body + gtin_check_digit(body)


def in_store_number(code):
    """The running number of an in-store code, or None."""
    if not is_in_store(code):
        return None
    return int(code[len(IN_STORE_PREFIX) : -1])
