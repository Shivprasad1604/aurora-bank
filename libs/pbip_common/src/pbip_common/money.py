"""Money as integer minor units plus an ISO 4217 currency.

Floats are rejected everywhere: binary floating point cannot represent most decimal
amounts exactly, and a bank cannot afford silent paise drift. Rounding happens only at
explicit boundaries (`from_major`, `percent`) and always uses ROUND_HALF_EVEN.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

# Minor-unit exponent per supported currency. INR is the only operating currency;
# the others exist so cross-currency mistakes are caught rather than silently mixed.
_EXPONENTS: dict[str, int] = {"INR": 2, "USD": 2, "EUR": 2, "GBP": 2, "JPY": 0}

GST_RATE_BPS = 1800  # 18% GST on fees, in basis points


class CurrencyMismatchError(ValueError):
    """Raised when combining money of different currencies."""


@dataclass(frozen=True, slots=True)
class Money:
    """An immutable amount of money in minor units (paise for INR)."""

    amount_minor: int
    currency: str = "INR"

    def __post_init__(self) -> None:
        # bool is a subclass of int; True paise is a bug, not an amount.
        if isinstance(self.amount_minor, bool) or not isinstance(self.amount_minor, int):
            raise TypeError(f"amount_minor must be int, got {type(self.amount_minor).__name__}")
        if self.currency not in _EXPONENTS:
            raise ValueError(f"unsupported currency {self.currency!r}")

    # --- construction -------------------------------------------------------------
    @classmethod
    def zero(cls, currency: str = "INR") -> Money:
        """Return zero in the given currency."""
        return cls(0, currency)

    @classmethod
    def from_major(cls, amount: Decimal | int | str, currency: str = "INR") -> Money:
        """Build from a major-unit amount (rupees), rounding HALF_EVEN to minor units."""
        if isinstance(amount, float):
            raise TypeError("float is not allowed for money; use Decimal or str")
        exp = _EXPONENTS.get(currency)
        if exp is None:
            raise ValueError(f"unsupported currency {currency!r}")
        minor = (Decimal(amount) * (Decimal(10) ** exp)).quantize(
            Decimal(1), rounding=ROUND_HALF_EVEN
        )
        return cls(int(minor), currency)

    # --- arithmetic ---------------------------------------------------------------
    def _check(self, other: object) -> Money:
        if not isinstance(other, Money):
            raise TypeError(f"cannot combine Money with {type(other).__name__}")
        if other.currency != self.currency:
            raise CurrencyMismatchError(f"{self.currency} vs {other.currency}")
        return other

    def __add__(self, other: Money) -> Money:
        o = self._check(other)
        return Money(self.amount_minor + o.amount_minor, self.currency)

    def __sub__(self, other: Money) -> Money:
        o = self._check(other)
        return Money(self.amount_minor - o.amount_minor, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount_minor, self.currency)

    def __mul__(self, factor: int) -> Money:
        if isinstance(factor, bool) or not isinstance(factor, int):
            raise TypeError("Money can only be multiplied by int; use percent() for rates")
        return Money(self.amount_minor * factor, self.currency)

    __rmul__ = __mul__

    def __lt__(self, other: Money) -> bool:
        return self.amount_minor < self._check(other).amount_minor

    def __le__(self, other: Money) -> bool:
        return self.amount_minor <= self._check(other).amount_minor

    def __gt__(self, other: Money) -> bool:
        return self.amount_minor > self._check(other).amount_minor

    def __ge__(self, other: Money) -> bool:
        return self.amount_minor >= self._check(other).amount_minor

    def percent_bps(self, bps: int) -> Money:
        """Return `bps` basis points of this amount, rounded HALF_EVEN to minor units."""
        if isinstance(bps, bool) or not isinstance(bps, int):
            raise TypeError("bps must be int")
        value = (Decimal(self.amount_minor) * Decimal(bps) / Decimal(10_000)).quantize(
            Decimal(1), rounding=ROUND_HALF_EVEN
        )
        return Money(int(value), self.currency)

    @property
    def is_zero(self) -> bool:
        return self.amount_minor == 0

    @property
    def is_negative(self) -> bool:
        return self.amount_minor < 0

    def to_major(self) -> Decimal:
        """Exact major-unit value as Decimal (for display and reports only)."""
        exp = _EXPONENTS[self.currency]
        return Decimal(self.amount_minor).scaleb(-exp)

    # --- formatting ---------------------------------------------------------------
    def format_en_in(self) -> str:
        """Format with Indian digit grouping, e.g. ₹1,00,000.00."""
        symbol = "₹" if self.currency == "INR" else f"{self.currency} "
        exp = _EXPONENTS[self.currency]
        sign = "-" if self.amount_minor < 0 else ""
        whole, frac = divmod(abs(self.amount_minor), 10**exp)
        grouped = group_indian(whole)
        if exp == 0:
            return f"{sign}{symbol}{grouped}"
        return f"{sign}{symbol}{grouped}.{frac:0{exp}d}"

    def __str__(self) -> str:
        return self.format_en_in()


def group_indian(n: int) -> str:
    """Group a non-negative integer the Indian way: last 3 digits, then pairs."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    pairs: list[str] = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    if head:
        pairs.insert(0, head)
    return ",".join([*pairs, tail])


def gst_on(fee: Money) -> Money:
    """GST (18%) on a fee, HALF_EVEN to the paisa."""
    return fee.percent_bps(GST_RATE_BPS)


# --- API boundary model -----------------------------------------------------------

AmountMinor = Annotated[StrictInt, Field(ge=0, le=10**15)]
Currency = Annotated[StrictStr, Field(pattern=r"^[A-Z]{3}$")]


class MoneyModel(BaseModel):
    """Strict wire representation: `{"amount_minor": 12345, "currency": "INR"}`.

    `StrictInt` makes Pydantic reject floats (and numeric strings) with a 422.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    amount_minor: AmountMinor
    currency: Currency = "INR"

    def to_money(self) -> Money:
        return Money(self.amount_minor, self.currency)

    @classmethod
    def of(cls, money: Money) -> Self:
        return cls(amount_minor=money.amount_minor, currency=money.currency)

    @classmethod
    def from_any(cls, value: Any) -> Self:
        return cls.model_validate(value)
