"""ISO 4217 currency handling.

Money is never a float anywhere in ExpensIQ: requests, database and responses all
use exact decimals. This module only validates currency codes.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")

#: Active ISO 4217 alphabetic codes.
ISO_4217_CODES: frozenset[str] = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB
    BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUC
    CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF
    GTQ GYD HKD HNL HRK HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR
    KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP
    MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP
    PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SLL SOS SRD
    SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI
    UYU UYW UZS VED VES VND VUV WST XAF XAG XAU XBA XBB XBC XBD XCD XDR XOF XPD
    XPF XPT XSU XTS XUA XXX YER ZAR ZMW ZWL
    """.split()
)

MAX_AMOUNT = Decimal("999999999999.99")
MIN_AMOUNT = Decimal("0.01")
CENTS = Decimal("0.01")


class InvalidMoneyError(ValueError):
    """Raised when an amount or currency is not acceptable."""


def normalise_currency(value: str) -> str:
    code = (value or "").strip().upper()
    if not CURRENCY_PATTERN.match(code):
        raise InvalidMoneyError("Currency must be a 3-letter ISO 4217 code, e.g. 'USD'.")
    if code not in ISO_4217_CODES:
        raise InvalidMoneyError(f"'{code}' is not a recognised ISO 4217 currency code.")
    return code


def quantise_amount(value: Decimal) -> Decimal:
    """Round to cents with banker-safe HALF_UP and validate the range."""
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InvalidMoneyError("Amount must be a decimal number.") from exc

    if not amount.is_finite():
        raise InvalidMoneyError("Amount must be a finite number.")
    if amount != amount.quantize(CENTS):
        raise InvalidMoneyError("Amount may have at most 2 decimal places.")
    if amount < MIN_AMOUNT:
        raise InvalidMoneyError("Amount must be greater than zero.")
    if amount > MAX_AMOUNT:
        raise InvalidMoneyError(f"Amount must not exceed {MAX_AMOUNT}.")
    return amount.quantize(CENTS, rounding=ROUND_HALF_UP)


def format_amount(value: Decimal, currency: str) -> str:
    """Serialize money for JSON: an exact decimal string, never a JSON number."""
    return f"{quantise_amount(value):.2f} {normalise_currency(currency)}"
