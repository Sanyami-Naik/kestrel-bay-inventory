from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Item
from app.purchasing import (
    BUSINESS_DATE,
    SIX_MONTHS_END,
    _clean_history,
    _make_item_result,
    _quantity_in_item_uom,
    forecast_demand,
    seasonal_index,
    simulate_balance,
)


def test_seasonality_is_smoothed_and_bounded():
    assert seasonal_index(monthly_qty=120, observed_days=30, average_daily=2) == 1.5
    assert seasonal_index(monthly_qty=10000, observed_days=30, average_daily=2) == 2.0
    assert seasonal_index(monthly_qty=0, observed_days=30, average_daily=2) >= 0.5
    assert seasonal_index(monthly_qty=10, observed_days=30, average_daily=0) == 1.0


def test_forecast_applies_month_specific_factor():
    start = date(2026, 11, 30)
    demand = forecast_demand(2, start, 3, {11: 1.0, 12: 1.5})
    assert demand == 8.0


def test_balance_uses_receipts_and_customer_commitments_by_date():
    start = date(2026, 11, 16)
    stockout, balances = simulate_balance(
        starting_qty=10,
        start_date=start,
        days=4,
        daily_rate=1,
        monthly_factors={11: 1.0},
        receipts={start + timedelta(days=3): 5},
        commitments={start + timedelta(days=2): 2},
    )
    assert stockout is None
    assert balances[4] == 8


def test_stockout_date_is_first_negative_day():
    start = date(2026, 11, 16)
    stockout, _ = simulate_balance(2, start, 4, 1, {11: 1.0})
    assert stockout == start + timedelta(days=2)


def test_validated_case_pound_conversion_and_unsupported_conversion():
    item = SimpleNamespace(sell_uom="CS", pack_weight_lb=Decimal("13.2"),
                           pack_conversion_status="validated")
    assert _quantity_in_item_uom(Decimal("132"), "LB", item) == (Decimal("10"), None)
    assert _quantity_in_item_uom(Decimal("10"), "CS", item) == (Decimal("10"), None)
    item.pack_conversion_status = "unsupported"
    quantity, warning = _quantity_in_item_uom(Decimal("132"), "LB", item)
    assert quantity is None
    assert "Cannot safely convert LB to CS" in warning


def test_latest_snapshot_excludes_held_locations_and_expired_stock_but_flags_six_month_lots():
    item = SimpleNamespace(item_code="TEST", description="Test product", category="Seafood",
        vendor_code="V", sell_uom="CS", pack_weight_lb=Decimal("20"),
        pack_conversion_status="validated", status="active")
    vendor = SimpleNamespace(vendor_name="Vendor", lead_time_min_days=7,
        lead_time_max_days=7, lead_time_source=None, source_lead_time=None, country="Canada")

    def lot(snapshot, location, quantity, expiry, lot_no):
        return SimpleNamespace(snapshot_date=snapshot, location=location, qty=Decimal(quantity),
            uom="CS", expiry_date=expiry, lot_no=lot_no)

    inventory = [
        lot(date(2026, 11, 14), "NB", "900", None, "OLD-SNAPSHOT"),
        lot(date(2026, 11, 15), "NB", "10", None, "SELLABLE"),
        lot(date(2026, 11, 15), "QA-HOLD", "100", None, "QA"),
        lot(date(2026, 11, 15), "DAMAGED", "50", None, "DAMAGED"),
        lot(date(2026, 11, 15), "PVD", "20", SIX_MONTHS_END, "CUTOFF"),
        lot(date(2026, 11, 15), "HCS", "30", date(2027, 5, 17), "AFTER-CUTOFF"),
        lot(date(2026, 11, 15), "NB", "5", date(2026, 11, 15), "EXPIRED"),
    ]
    result = _make_item_result(item, vendor, inventory, [], [], None, [], {}, {}, {})
    assert result["latest_inventory_snapshot"] == "2026-11-15"
    assert result["sellable_on_hand"] == 60  # excludes holds, damage, prior snapshot, and expired lot
    assert {row["lot_no"] for row in result["aging_lots"]} == {"CUTOFF", "EXPIRED"}
    assert result["aging_quantity_within_six_months"] == 25
    assert BUSINESS_DATE == date(2026, 11, 16)


def test_open_po_uses_unreceived_remainder_and_excludes_overdue_supply():
    item = SimpleNamespace(item_code="TEST", description="Test", category=None, vendor_code="V",
        sell_uom="CS", pack_weight_lb=None, pack_conversion_status="validated", status="active")
    vendor = SimpleNamespace(vendor_name="Vendor", lead_time_min_days=7,
        lead_time_max_days=7, lead_time_source=None, source_lead_time=None, country="Canada")
    def po(number, ordered, received, expected):
        return SimpleNamespace(po_no=number, line_no=1, qty_ordered=Decimal(ordered),
            qty_received=Decimal(received), uom="CS", expected_date=expected)
    result = _make_item_result(item, vendor, [], [
        po("OVERDUE", "10", "6", date(2026, 11, 15)),
        po("FUTURE", "20", "14", date(2026, 11, 20)),
    ], [], None, [], {}, {}, {})
    assert result["open_po_remaining"] == 10
    assert result["projected_inbound_qty"] == 6
    assert [row["quantity_remaining"] for row in result["open_purchase_orders"]] == [4, 6]
    assert [row["overdue"] for row in result["open_purchase_orders"]] == [True, False]
    assert "overdue_po" in {warning["code"] for warning in result["warnings"]}


def test_history_excludes_noninvoice_internal_cruise_and_zero_price_lines_and_nets_credit():
    item = SimpleNamespace(item_code="TEST", sell_uom="CS", pack_weight_lb=None,
                           pack_conversion_status="validated")
    def sale(order, status="invoiced", customer="REG", qty="1", unit="10", ext="10"):
        return SimpleNamespace(order_no=order, line_no=1, status=status,
            ship_date=date(2026, 11, 15), customer_code=customer, customer_name_source="Regular",
            item_code="TEST", qty=Decimal(qty), uom="CS", unit_price=Decimal(unit), ext_price=Decimal(ext))
    customers = {
        "INTERNAL": SimpleNamespace(customer_type="INTERNAL"),
        "CRUISE": SimpleNamespace(customer_type="CRUISE"),
        "REG": SimpleNamespace(customer_type="RETAIL"),
    }
    kept, monthly, _ = _clean_history([
        sale("invoice"), sale("credit", qty="-0.25", ext="-2.5"),
        sale("open", status="open"), sale("internal", customer="INTERNAL"),
        sale("cruise", customer="CRUISE"), sale("sample", unit="0", ext="0"),
    ], customers, {"TEST": item})
    assert kept["TEST"] == [(date(2026, 11, 15), Decimal("1")),
                             (date(2026, 11, 15), Decimal("-0.25"))]
    assert monthly["TEST"][11] == 0.75


def test_recommendations_exclude_fresh_discontinued_and_retired_zz_items():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for code, storage, status in [
            ("FROZEN-OK", "FROZEN", "active"),
            ("FRESH-OK", "FRESH", "active"),
            ("OLD-ITEM", "FROZEN", "discontinued"),
            ("ZZ-OLD", "FROZEN", "active"),
        ]:
            session.add(Item(item_code=code, description=code, storage=storage, status=status,
                sell_uom="CS", pack_conversion_status="missing"))
        session.commit()
        from app.purchasing import get_product_recommendations
        assert [row["item_code"] for row in get_product_recommendations(session)] == ["FROZEN-OK"]
