"""Small, explicit normalization helpers for the supplied BlueTide exports."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re


BUSINESS_ITEM_ALIASES = {
    # Literal variants observed in items.csv. Keep these explicit so future
    # spelling aliases can be reviewed without changing source files.
    "COD-LOIN ": "COD-LOIN",
    "Sal-Por6": "SAL-POR6",
    "shr-1620 ": "SHR-1620",
}


def clean_text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def normalize_code(value):
    if value is not None and str(value) in BUSINESS_ITEM_ALIASES:
        return BUSINESS_ITEM_ALIASES[str(value)]
    value = clean_text(value)
    if value is None:
        return None
    return BUSINESS_ITEM_ALIASES.get(value, value.upper())


def normalize_status(value, kind="generic"):
    value = clean_text(value)
    if value is None:
        return "unknown" if kind == "item" else None
    key = value.upper()
    if kind == "item":
        if key in {"A", "ACTIVE"}:
            return "active"
        if key in {"DISC", "DISCONTINUED"}:
            return "discontinued"
        return "unknown"
    if kind == "sales":
        return {"INVOICED": "invoiced", "CANCELLED": "cancelled", "OPEN": "open"}.get(key, key.lower())
    if kind == "purchase_order":
        return {"OPEN": "open", "CANCELLED": "cancelled", "RECEIVED": "received", "CLOSED": "closed"}.get(key, key.lower())
    return key.lower()


def normalize_uom(value):
    value = clean_text(value)
    if value is None:
        return None
    key = value.upper()
    return {"CASE": "CS", "CASES": "CS", "LB": "LB", "LBS": "LB", "POUND": "LB", "POUNDS": "LB"}.get(key, key)


def parse_date(value):
    value = clean_text(value)
    if value is None:
        return None
    # The export's slash-formatted sales dates are in US month/day/year form.
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Unsupported date format: {value!r}")


def decimal_value(value):
    value = clean_text(value)
    if value is None:
        return None
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value: {value!r}") from exc


def pack_weight_lb(pack_size, sell_uom):
    """Return validated pounds per case, or None for unsupported/non-case packs."""
    if normalize_uom(sell_uom) != "CS" or not clean_text(pack_size):
        return None
    text = clean_text(pack_size).lower().replace(" ", "")
    # Explicit multipacks: 6x2.2lb, 5x2lb, 10/2#, etc.
    match = re.fullmatch(r"(\d+)[x](\d+(?:\.\d+)?)\s*(lb|#)", text)
    if match:
        return Decimal(match.group(1)) * Decimal(match.group(2))
    match = re.fullmatch(r"(\d+)/(\d+(?:\.\d+)?)#", text)
    if match:
        return Decimal(match.group(1)) * Decimal(match.group(2))
    # Explicit total case weight: 10 lb cs, 30lb, 16.5 lb block.
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(lb|#)(?:cs|case|block)?", text)
    if match:
        return Decimal(match.group(1))
    # Explicit metric mass per case, with an exact unit conversion.
    match = re.fullmatch(r"(\d+(?:\.\d+)?)kg(?:cs|case)?", text)
    if match:
        return Decimal(match.group(1)) * Decimal("2.2046226218")
    return None
