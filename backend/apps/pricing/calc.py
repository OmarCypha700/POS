"""Payment fees and gross-up (doc 05 §9, doc 21 §5.6). Pure Decimal arithmetic, no database.

A schedule is any object with `rate` (a fraction: 0.0195 for 1.95 %), `fixed`, `cap` and
`minimum` (None when not set).

- fee(G) = clamp(rate·G + fixed, minimum, cap), the fee on a gross amount G.
- A charged fee is rounded to the currency's minor unit (half up), as a provider charges it.
- Gross-up (the price G that leaves at least T after fees) uses the fee unrounded, so it never
  falls short whatever way the provider rounds; the closed forms of doc 05 §9 and the solver
  agree, and the tests cross-check them.
- With a payment mix (weights w_i summing to 1), the expected net is
  N(G) = Σ w_i·(G − fee_i(G)), which never falls as G rises, so the smallest G with N(G) ≥ T
  is found by bisection on whole minor units.
"""

from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

ZERO = Decimal(0)
ONE = Decimal(1)


def unit(places=2):
    return Decimal(1).scaleb(-places)


def raw_fee(gross, schedule):
    """The fee on `gross`, unrounded. No schedule: no fee."""
    if schedule is None:
        return ZERO
    fee = schedule.rate * gross + (schedule.fixed or ZERO)
    if schedule.minimum is not None and fee < schedule.minimum:
        fee = schedule.minimum
    if schedule.cap is not None and fee > schedule.cap:
        fee = schedule.cap
    return fee


def fee(gross, schedule, places=2):
    """The fee as charged: rounded half up to the currency's minor unit."""
    return raw_fee(gross, schedule).quantize(unit(places), rounding=ROUND_HALF_UP)


def net(gross, mix):
    """Expected amount kept from `gross` with a mix [(weight, schedule or None)]."""
    return sum((w * (gross - raw_fee(gross, s)) for w, s in mix), ZERO)


def closed_form_gross(target, schedule, places=2):
    """Doc 05 §9 for one schedule, rounded up to the minor unit; None if rate ≥ 100 %."""
    if schedule.rate >= ONE:
        return None
    fixed = schedule.fixed or ZERO
    gross = (target + fixed) / (ONE - schedule.rate)
    if schedule.cap is not None and schedule.rate * gross + fixed >= schedule.cap:
        gross = target + schedule.cap
    if schedule.minimum is not None and schedule.rate * gross + fixed <= schedule.minimum:
        gross = target + schedule.minimum
    return gross.quantize(unit(places), rounding=ROUND_CEILING)


def gross_for_net(target, mix, places=2):
    """The smallest price (in whole minor units) whose expected net with the mix is at least
    `target`. The weights must add up to 1. Raises ValueError if no price can (a rate of 100 %
    or more on the whole mix)."""
    return price_for(target, mix, places=places)


def price_for(target, mix, *, margin=ZERO, places=2):
    """The smallest price P (in whole minor units) with net(P) − margin·P ≥ target: what is
    left after fees covers `target` plus `margin` (a fraction) of the price itself. With
    margin 0 this is the gross-up. Raises ValueError when no price can."""
    step = unit(places)
    target, margin = Decimal(target), Decimal(margin)
    if target <= 0:
        return ZERO
    if not ZERO <= margin < ONE:
        raise ValueError("A margin must be from 0 to less than 100 %.")
    if sum((w for w, _ in mix), ZERO) != ONE:
        raise ValueError("The payment mix must add up to 100 %.")
    if all(s is not None and s.rate >= ONE for w, s in mix if w):
        raise ValueError("No price can cover a fee of 100 % or more.")

    def enough(price):
        return net(price, mix) - margin * price >= target

    low = target.quantize(step, rounding=ROUND_CEILING)
    if enough(low):
        return low
    high, jump = low, step
    for _ in range(200):
        high = low + jump
        if enough(high):
            break
        jump *= 2
    else:
        raise ValueError("No price can cover these fees and this margin.")
    lo_units, hi_units = int(low / step), int(high / step)  # not enough(lo), enough(hi)
    while hi_units - lo_units > 1:
        middle = (lo_units + hi_units) // 2
        if enough(Decimal(middle) * step):
            hi_units = middle
        else:
            lo_units = middle
    return Decimal(hi_units) * step


# ---------------------------------------------------------------- pricing assistant (6.7)


def round_up(price, step):
    """Up to the next multiple of `step` (0.10 by default in the assistant, D6-10)."""
    return (price / step).to_integral_value(rounding=ROUND_CEILING) * step


def round_down(price, step):
    return (price / step).to_integral_value(rounding=ROUND_FLOOR) * step


def margin_after_fees(price, cost, mix):
    """(what is left after expected fees − cost) as a % of the price, 2 places; None at 0."""
    if not price:
        return None
    return ((net(price, mix) - cost) * 100 / price).quantize(Decimal("0.01"), ROUND_HALF_UP)


KEEP_PROFIT, KEEP_MARGIN, CHANGE_PERCENT = "keep_profit", "keep_margin", "change_percent"


def suggest(
    *,
    old,
    cost,
    mix,
    strategy,
    change_percent=None,
    target_margin_percent=None,
    min_margin_percent=None,
    max_increase_percent=None,
    step=Decimal("0.10"),
    places=2,
):
    """One product's suggested price (doc 05 §9, doc 21 §5.7). Returns
    {"status": "change" | "same" | "left_out", "price": Decimal or None, "why": [text]}.

    - keep_profit: keep what the shop makes on it now (old − cost) after the expected fees:
      the smallest P with net(P) − cost ≥ old − cost.
    - keep_margin: keep the margin % (now (old − cost) / old, or the target typed) after fees:
      the smallest P with net(P) − cost ≥ margin · P.
    - change_percent: old × (1 + change / 100); no fee arithmetic.
    Then a minimum margin after fees raises it, rounding goes up to the next step (never
    down, so never below cost), and a largest increase holds it back (rounded down to a step,
    never below the old price). A price that would sell below cost after fees is left out.
    """
    hundred = Decimal(100)
    why = []
    if cost is None or cost <= 0:
        return {"status": "left_out", "price": None, "why": ["No cost price: enter one first."]}
    if old is None or old <= 0:
        return {"status": "left_out", "price": None, "why": ["No selling price yet."]}
    try:
        if strategy == KEEP_PROFIT:
            price = price_for(old, mix, places=places)
            why.append(f"Keeps the {old - cost} made on each one now, after the expected fees.")
        elif strategy == KEEP_MARGIN:
            margin = (
                Decimal(target_margin_percent) / hundred
                if target_margin_percent is not None
                else (old - cost) / old
            )
            if margin <= 0:
                return {
                    "status": "left_out",
                    "price": None,
                    "why": ["It makes no margin now; choose a target margin instead."],
                }
            price = price_for(cost, mix, margin=margin, places=places)
            shown = (margin * hundred).quantize(Decimal("0.01"), ROUND_HALF_UP)
            why.append(f"Keeps a {shown} % margin after the expected fees.")
        elif strategy == CHANGE_PERCENT:
            price = (old * (1 + Decimal(change_percent) / hundred)).quantize(
                unit(places), rounding=ROUND_HALF_UP
            )
            why.append(f"{change_percent} % on the old price.")
        else:
            raise ValueError(f"Unknown strategy {strategy!r}.")
        if min_margin_percent is not None:
            floor = price_for(
                cost, mix, margin=Decimal(min_margin_percent) / hundred, places=places
            )
            if floor > price:
                price = floor
                why.append(f"Raised to keep at least a {min_margin_percent} % margin after fees.")
    except ValueError as err:
        return {"status": "left_out", "price": None, "why": [str(err)]}
    rounded = round_up(price, step)
    if rounded != price:
        why.append(f"Rounded up to the next {step}.")
    price = rounded
    if max_increase_percent is not None:
        ceiling = old * (1 + Decimal(max_increase_percent) / hundred)
        if price > ceiling:
            price = max(round_down(ceiling, step), old)
            why.append(f"Held at the largest increase of {max_increase_percent} %.")
            if min_margin_percent is not None and margin_after_fees(price, cost, mix) < Decimal(
                min_margin_percent
            ):
                why.append("This is below your minimum margin.")
    if net(price, mix) < cost:
        return {
            "status": "left_out",
            "price": price,
            "why": [*why, "It would sell below cost after fees; left out."],
        }
    if price == old:
        return {"status": "same", "price": price, "why": [*why, "No change needed."]}
    return {"status": "change", "price": price, "why": why}
