from decimal import Decimal

from app.normalization import normalize_code, normalize_status, normalize_uom, pack_weight_lb, parse_date


def test_source_item_code_variants_normalize_to_one_code():
    assert normalize_code("shr-1620 ") == "SHR-1620"
    assert normalize_code("COD-LOIN ") == "COD-LOIN"


def test_status_and_units_are_canonical():
    assert normalize_status("A", "item") == "active"
    assert normalize_status("DISC", "item") == "discontinued"
    assert normalize_status("OPEN", "purchase_order") == "open"
    assert normalize_uom("lb") == "LB"


def test_dates_and_pack_sizes_use_explicit_formats():
    assert parse_date("01/04/2026").isoformat() == "2026-01-04"
    assert pack_weight_lb("10 lb cs", "CS") == Decimal("10")
    assert pack_weight_lb("6x2.2lb", "CS") == Decimal("13.2")
    assert pack_weight_lb("10/2#", "CS") == Decimal("20")
    assert pack_weight_lb("catch wt", "LB") is None
