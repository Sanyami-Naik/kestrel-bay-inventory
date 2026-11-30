"""Transparent, rule-based purchasing calculations for the Phase 2 MVP."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from calendar import monthrange
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import BUSINESS_DATE
from app.models import (
    Customer, InventoryLot, Item, PurchaseOrderLine, PurchasingAcknowledgment,
    SalesLine, Vendor,
)

ZERO = Decimal("0")
ONE = Decimal("1")
SIX_MONTHS_END = date(2027, 5, 16)  # six calendar months after the fixed business date
LOOKBACK_START = BUSINESS_DATE - timedelta(days=364)  # 365 dates, inclusive
EXCLUDED_LOCATIONS = {"QA-HOLD", "DAMAGED"}


def seasonal_index(monthly_qty, observed_days, average_daily):
    """Smoothed item/month rate ratio with 30 days of average-rate prior."""
    if average_daily <= 0 or observed_days <= 0:
        return 1.0
    raw = (monthly_qty + average_daily * 30) / (average_daily * (observed_days + 30))
    return max(0.5, min(2.0, float(raw)))


def forecast_demand(daily_rate, start_date, days, monthly_factors):
    """Forecast `days` calendar days, applying the item's historical month factor."""
    total = 0.0
    for offset in range(max(0, days)):
        current = start_date + timedelta(days=offset)
        total += daily_rate * monthly_factors.get(current.month, 1.0)
    return total


def simulate_balance(starting_qty, start_date, days, daily_rate, monthly_factors,
                     receipts=None, commitments=None):
    """Apply dated receipts, normal demand, and customer commitments day by day."""
    receipts = receipts or {}
    commitments = commitments or {}
    balance = float(starting_qty)
    stockout_date = None
    checkpoints = {}
    for offset in range(max(0, days) + 1):
        current = start_date + timedelta(days=offset)
        balance += float(receipts.get(current, 0))
        balance -= float(daily_rate) * monthly_factors.get(current.month, 1.0)
        balance -= float(commitments.get(current, 0))
        if balance < 0 and stockout_date is None:
            stockout_date = current
        checkpoints[offset] = balance
    return stockout_date, checkpoints


def _add_months(value, months):
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def _quantity_in_item_uom(quantity, source_uom, item):
    """Convert only when item master pack data explicitly supports the conversion."""
    quantity = Decimal(quantity or 0)
    source_uom = (source_uom or "").upper()
    target_uom = (item.sell_uom or "").upper()
    if source_uom == target_uom:
        return quantity, None
    pack_weight = item.pack_weight_lb
    if pack_weight and item.pack_conversion_status == "validated":
        if source_uom == "LB" and target_uom == "CS":
            return quantity / pack_weight, None
        if source_uom == "CS" and target_uom == "LB":
            return quantity * pack_weight, None
    return None, f"Cannot safely convert {source_uom or 'unknown UOM'} to {target_uom or 'unknown UOM'}."


def _is_excluded_customer(line, customer_by_code):
    customer = customer_by_code.get(line.customer_code)
    kind = (customer.customer_type if customer else "") or ""
    name = (line.customer_name_source or "").upper()
    return kind.upper() in {"INTERNAL", "CRUISE"} or "TRANSFER" in name


def _clean_history(lines, customer_by_code, item_by_code):
    """Keep shipped invoices from normal customers; net credits and remove samples."""
    kept = defaultdict(list)
    monthly_qty = defaultdict(lambda: defaultdict(float))
    problems = defaultdict(set)
    for line in lines:
        if line.status != "invoiced" or line.ship_date > BUSINESS_DATE or line.ship_date < LOOKBACK_START:
            continue
        if _is_excluded_customer(line, customer_by_code):
            continue
        if line.unit_price == 0 or line.ext_price == 0:  # sample lines
            continue
        item = item_by_code.get(line.item_code)
        if item is None:
            continue
        qty, problem = _quantity_in_item_uom(line.qty, line.uom, item)
        if qty is None:
            problems[line.item_code].add(problem)
            continue
        kept[line.item_code].append((line.ship_date, qty))
        monthly_qty[line.item_code][line.ship_date.month] += float(qty)
    for code in monthly_qty:
        for month in monthly_qty[code]:
            monthly_qty[code][month] = max(0.0, monthly_qty[code][month])
    return kept, monthly_qty, problems


def _observed_days_by_month():
    counts = defaultdict(int)
    day = LOOKBACK_START
    while day <= BUSINESS_DATE:
        counts[day.month] += 1
        day += timedelta(days=1)
    return counts


def _safety_days(vendor):
    if vendor and vendor.country in {"Vietnam", "Chile"}:
        return 14
    if vendor and vendor.country == "Canada":
        return 7  # Dana said Canada needs less buffer than imports.
    return 7


def _append_warning(warnings, code, message):
    if not any(row["code"] == code and row["message"] == message for row in warnings):
        warnings.append({"code": code, "message": message})


def _as_float(value):
    return float(value) if value is not None else None


def _make_item_result(item, vendor, inventory, po_lines, commitments,
                      acknowledgment, history, monthly_qty, history_problems, observed_days):
    warnings = []
    stock_by_location = defaultdict(Decimal)
    sellable_qty = ZERO
    aging_lots = []
    missing_expiry = False
    snapshot = max((row.snapshot_date for row in inventory), default=None)
    for lot in inventory:
        if lot.snapshot_date != snapshot or lot.location in EXCLUDED_LOCATIONS:
            continue
        if lot.qty > 0 and lot.expiry_date is None:
            missing_expiry = True
        if lot.expiry_date and lot.expiry_date < BUSINESS_DATE:
            if lot.qty > 0:
                qty, problem = _quantity_in_item_uom(lot.qty, lot.uom, item)
                if qty is not None:
                    aging_lots.append({"lot_no": lot.lot_no, "location": lot.location,
                        "quantity": float(qty), "uom": item.sell_uom, "expiry_date": lot.expiry_date.isoformat(),
                        "days_to_expiry": (lot.expiry_date - BUSINESS_DATE).days, "expired": True})
            continue  # expired lots are not available to promise
        qty, problem = _quantity_in_item_uom(lot.qty, lot.uom, item)
        if problem:
            _append_warning(warnings, "inventory_uom_mismatch", problem)
            continue
        sellable_qty += qty
        stock_by_location[lot.location] += qty
        if lot.qty > 0 and lot.expiry_date and lot.expiry_date <= SIX_MONTHS_END:
            aging_lots.append({"lot_no": lot.lot_no, "location": lot.location,
                "quantity": float(qty), "uom": item.sell_uom, "expiry_date": lot.expiry_date.isoformat(),
                "days_to_expiry": (lot.expiry_date - BUSINESS_DATE).days, "expired": False})
    if missing_expiry:
        _append_warning(warnings, "missing_expiry_date", "Sellable stock includes at least one lot with no expiry date.")

    net_history = sum((qty for _day, qty in history), ZERO)
    average_daily = max(0.0, float(net_history) / 365.0)
    if average_daily == 0:
        _append_warning(warnings, "no_recent_demand", "No positive cleaned shipped demand was found in the trailing 365 days.")
    if any(qty < 0 for _day, qty in history):
        _append_warning(warnings, "credits_netted", "Credit quantities are netted against shipped demand.")
    for problem in history_problems.get(item.item_code, set()):
        _append_warning(warnings, "sales_uom_mismatch", problem)
    monthly_factors = {
        month: seasonal_index(monthly_qty.get(item.item_code, {}).get(month, 0.0),
                              observed_days.get(month, 0), average_daily)
        for month in range(1, 13)
    }

    future_commitments = defaultdict(float)
    commitment_rows = []
    for line in commitments:
        qty, problem = _quantity_in_item_uom(line.qty, line.uom, item)
        if problem:
            _append_warning(warnings, "commitment_uom_mismatch", problem)
            continue
        due = line.ship_date if line.ship_date >= BUSINESS_DATE else BUSINESS_DATE
        future_commitments[due] += float(max(qty, ZERO))
        commitment_rows.append({"order_no": line.order_no, "line_no": line.line_no,
            "quantity": float(qty), "uom": item.sell_uom, "ship_date": line.ship_date.isoformat(),
            "overdue": line.ship_date < BUSINESS_DATE})
        if line.ship_date < BUSINESS_DATE:
            _append_warning(warnings, "overdue_customer_commitment", "An open customer order has a ship date before the business date.")

    po_rows = []
    receipts = defaultdict(float)
    future_inbound = ZERO
    horizon_inputs = []
    for line in po_lines:
        remaining = max(ZERO, line.qty_ordered - line.qty_received)
        if remaining <= 0:
            continue
        qty, problem = _quantity_in_item_uom(remaining, line.uom, item)
        if problem:
            _append_warning(warnings, "po_uom_mismatch", problem)
            continue
        overdue = line.expected_date < BUSINESS_DATE
        po_rows.append({"po_no": line.po_no, "line_no": line.line_no, "quantity_remaining": float(qty),
            "uom": item.sell_uom, "expected_date": line.expected_date.isoformat(), "overdue": overdue,
            "days_overdue": (BUSINESS_DATE - line.expected_date).days if overdue else 0})
        if overdue:
            _append_warning(warnings, "overdue_po", "An open PO is past its expected date; its quantity is excluded from projected supply.")
            continue
        _append_warning(warnings, "po_eta_unverified", "Future PO expected dates are vendor estimates and may be stale.")
        future_inbound += qty
        receipts[line.expected_date] += float(qty)
        horizon_inputs.append((line.expected_date, qty))

    acknowledgment_data = None
    if acknowledgment:
        acknowledgment_data = {"handled": True, "note": acknowledgment.note,
            "acknowledged_at": acknowledgment.acknowledged_at.isoformat(),
            "quantity": _as_float(acknowledgment.quantity), "uom": acknowledgment.uom,
            "expected_date": acknowledgment.expected_date.isoformat() if acknowledgment.expected_date else None}
        if acknowledgment.quantity and acknowledgment.expected_date:
            qty, problem = _quantity_in_item_uom(acknowledgment.quantity, acknowledgment.uom or item.sell_uom, item)
            if problem:
                _append_warning(warnings, "acknowledgment_uom_mismatch", problem)
            elif acknowledgment.expected_date < BUSINESS_DATE:
                _append_warning(warnings, "overdue_acknowledgment", "The manually acknowledged order has a past expected date.")
            else:
                future_inbound += qty
                receipts[acknowledgment.expected_date] += float(qty)
                horizon_inputs.append((acknowledgment.expected_date, qty))
        elif acknowledgment.quantity or acknowledgment.expected_date:
            _append_warning(warnings, "incomplete_acknowledgment", "A handled order only affects supply when both quantity and expected date are provided.")

    if item.status == "unknown":
        _append_warning(warnings, "unknown_item_status", "The source item status is blank or unrecognized.")
    if item.pack_conversion_status in {"missing", "unsupported"}:
        _append_warning(warnings, "pack_conversion_uncertain", f"Pack-size conversion is {item.pack_conversion_status}.")
    if vendor is None or vendor.lead_time_max_days is None:
        _append_warning(warnings, "unknown_lead_time", "No usable supplier lead time is available.")
        lead_days = None
        safety_days = 7
    else:
        lead_days = vendor.lead_time_max_days  # conservative end of supplier range
        safety_days = _safety_days(vendor)
        if vendor.lead_time_min_days != vendor.lead_time_max_days:
            _append_warning(warnings, "lead_time_range", f"Supplier lead time ranges {vendor.lead_time_min_days}-{vendor.lead_time_max_days} days; calculations use the upper end.")
        if vendor.lead_time_source == "Dana kickoff" and vendor.source_lead_time:
            source_days = int(vendor.source_lead_time) if vendor.source_lead_time.isdigit() else None
            if source_days is not None and not (vendor.lead_time_min_days <= source_days <= vendor.lead_time_max_days):
                _append_warning(warnings, "vendor_sheet_conflict", f"Vendor sheet says {source_days} days; Dana's kickoff estimate is used instead.")

    lead_horizon = lead_days + safety_days if lead_days is not None else 30
    review_days = 7
    target_days = lead_horizon + review_days
    # Include only receipts expected inside the target window and commitments due
    # inside it when measuring surplus beyond the lead-time/safety/review target.
    target_end = BUSINESS_DATE + timedelta(days=target_days)
    inbound_in_target = sum((qty for eta, qty in horizon_inputs if eta <= target_end), ZERO)
    commitments_in_target = sum(qty for day, qty in future_commitments.items() if day <= target_end)
    expected_target_demand = forecast_demand(average_daily, BUSINESS_DATE, target_days + 1, monthly_factors)
    position_at_target = float(sellable_qty + inbound_in_target) - commitments_in_target
    excess_qty = max(0.0, position_at_target - expected_target_demand) if lead_days is not None else 0.0

    sim_days = max(target_days, 1)
    projected_out, balances = simulate_balance(sellable_qty, BUSINESS_DATE, sim_days,
        average_daily, monthly_factors, receipts, future_commitments)
    lead_balance = balances.get(lead_days or 0, balances.get(0, 0.0))
    target_balance = balances.get(lead_horizon, balances.get(sim_days, 0.0))
    if lead_days is None:
        risk_status = "unknown_lead_time"
    elif average_daily <= 0 and not commitment_rows:
        risk_status = "no_recent_demand"
    elif projected_out and (projected_out - BUSINESS_DATE).days <= lead_days:
        risk_status = "stockout_before_lead"
    elif projected_out and (projected_out - BUSINESS_DATE).days <= lead_horizon:
        risk_status = "reorder_within_buffer"
    else:
        risk_status = "covered"

    aging_qty = sum(row["quantity"] for row in aging_lots)
    hcs_qty = float(stock_by_location.get("HCS", ZERO))
    has_signal = bool(warnings) or risk_status in {"stockout_before_lead", "reorder_within_buffer", "unknown_lead_time"} or excess_qty > 0 or aging_qty > 0
    return {
        "item_code": item.item_code, "description": item.description, "category": item.category,
        "vendor_code": item.vendor_code, "vendor_name": vendor.vendor_name if vendor else None,
        "status": item.status, "uom": item.sell_uom,
        "handled": acknowledgment is not None, "acknowledgment": acknowledgment_data,
        "risk_status": risk_status, "projected_stockout_date": projected_out.isoformat() if projected_out else None,
        "days_until_projected_stockout": (projected_out - BUSINESS_DATE).days if projected_out else None,
        "lead_time_days_used": lead_days, "lead_time_min_days": vendor.lead_time_min_days if vendor else None,
        "lead_time_max_days": vendor.lead_time_max_days if vendor else None,
        "safety_stock_days": safety_days, "review_period_days": review_days,
        "latest_inventory_snapshot": snapshot.isoformat() if snapshot else None,
        "sellable_on_hand": float(sellable_qty), "stock_by_location": {k: float(v) for k, v in stock_by_location.items()},
        "harbor_cold_storage_qty": hcs_qty, "open_po_remaining": float(sum((Decimal(str(row["quantity_remaining"])) for row in po_rows), ZERO)),
        "projected_inbound_qty": float(future_inbound), "open_customer_commitments": float(sum(future_commitments.values())),
        "average_daily_demand": round(average_daily, 4), "seasonal_factor_next_month": monthly_factors[(BUSINESS_DATE + timedelta(days=lead_days or 0)).month],
        "expected_demand_through_target_days": round(expected_target_demand, 4),
        "projected_balance_at_lead_days": round(lead_balance, 4), "projected_balance_at_target_days": round(target_balance, 4),
        "target_horizon_days": target_days, "excess_quantity": round(excess_qty, 4),
        "aging_quantity_within_six_months": round(aging_qty, 4), "aging_lots": aging_lots,
        "open_purchase_orders": po_rows, "open_customer_orders": commitment_rows,
        "warnings": warnings, "has_recommendation_signal": has_signal,
    }


def _priority(product):
    order = {"stockout_before_lead": 0, "reorder_within_buffer": 1, "unknown_lead_time": 2, "covered": 3, "no_recent_demand": 4}
    return (order.get(product["risk_status"], 5), -product["aging_quantity_within_six_months"],
            -product["excess_quantity"], product["item_code"])


def get_product_recommendations(session: Session):
    """Load the small current dataset once and calculate all frozen-item views."""
    items = session.scalars(select(Item).where(Item.storage == "FROZEN", Item.status != "discontinued")).all()
    item_by_code = {item.item_code: item for item in items}
    vendor_codes = {item.vendor_code for item in items if item.vendor_code}
    vendors = {row.vendor_code: row for row in session.scalars(select(Vendor).where(Vendor.vendor_code.in_(vendor_codes))).all()} if vendor_codes else {}
    customers = session.scalars(select(Customer)).all()
    customer_by_code = {row.customer_code: row for row in customers}
    latest = session.scalar(select(InventoryLot.snapshot_date).order_by(InventoryLot.snapshot_date.desc()).limit(1))
    inventory_rows = session.scalars(select(InventoryLot).where(InventoryLot.snapshot_date == latest)).all() if latest else []
    sales_rows = session.scalars(select(SalesLine).where(SalesLine.ship_date >= LOOKBACK_START,
        SalesLine.ship_date <= BUSINESS_DATE)).all()
    open_sales = session.scalars(select(SalesLine).where(SalesLine.status == "open")).all()
    open_pos = session.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.status == "open")).all()
    acknowledgments = session.scalars(select(PurchasingAcknowledgment).order_by(PurchasingAcknowledgment.id)).all()

    by_inventory = defaultdict(list)
    for row in inventory_rows:
        if row.item_code in item_by_code:
            by_inventory[row.item_code].append(row)
    history, monthly_qty, history_problems = _clean_history(sales_rows, customer_by_code, item_by_code)
    observed_days = _observed_days_by_month()
    by_commitments = defaultdict(list)
    for row in open_sales:
        if row.item_code in item_by_code and not _is_excluded_customer(row, customer_by_code) and row.unit_price != 0 and row.ext_price != 0:
            by_commitments[row.item_code].append(row)
    by_po = defaultdict(list)
    for row in open_pos:
        if row.item_code in item_by_code:
            by_po[row.item_code].append(row)
    by_ack = {}
    for row in acknowledgments:
        by_ack[row.item_code] = row

    results = []
    for item in items:
        # ZZ is a retired prefix even where BlueTide's status says active.
        if item.item_code.startswith("ZZ"):
            continue
        results.append(_make_item_result(item, vendors.get(item.vendor_code), by_inventory[item.item_code],
            by_po[item.item_code], by_commitments[item.item_code], by_ack.get(item.item_code),
            history.get(item.item_code, []), monthly_qty, history_problems, observed_days))
    results.sort(key=_priority)
    return results


def recommendation_explanation():
    return {
        "business_date": BUSINESS_DATE.isoformat(),
        "formulas": {
            "historical_demand": "Sum invoiced shipped quantity in the trailing 365 calendar dates / 365; net credits, exclude zero-price samples, internal transfers and cruise customer.",
            "seasonality": "For each item, compare its month-of-year daily sales rate with its 365-day rate; smooth with 30 baseline days and cap the factor at 0.5-2.0.",
            "projected_balance": "Latest sellable stock + dated non-overdue open PO receipts - daily seasonal demand - dated open customer commitments.",
            "stockout_risk": "Flag when the simulated balance first falls below zero before supplier lead time (critical) or before lead time plus safety buffer (reorder).",
            "safety_stock": "14 days for Vietnam/Chile imports, 7 days for Canada and other vendors; use the upper end of known lead-time ranges.",
            "excess": "Positive stock position remaining after forecast demand, booked orders and known non-overdue receipts through lead time + safety buffer + 7-day review period.",
            "aging": "Sellable lots expiring on or before May 16, 2027 (six calendar months after the business date). Expired lots are excluded from available stock and shown separately.",
        },
        "assumptions": [
            "Use the latest inventory snapshot (Nov 15, 2026) and combine NB, PVD and HCS; exclude QA-HOLD and DAMAGED.",
            "Use only frozen items; exclude discontinued items and all ZZ-prefixed products.",
            "Future PO expected dates are tentative. Past-due open POs are flagged and not counted as available supply until confirmed.",
            "A handled item is hidden from recommendations by default. A manual order affects supply only if both quantity and expected date are entered.",
            "Quantities are converted only with a validated item pack conversion; otherwise the affected line is omitted and a warning is returned.",
        ],
    }


def dashboard_payload(session: Session, include_handled=False):
    products = get_product_recommendations(session)
    handled_count = sum(1 for product in products if product["handled"])
    visible = [product for product in products if include_handled or not product["handled"]]
    recommendations = [product for product in visible if product["has_recommendation_signal"] or (include_handled and product["handled"])]
    return {
        "business_date": BUSINESS_DATE.isoformat(),
        "summary": {
            "eligible_frozen_products": len(products),
            "stockout_before_lead": sum(p["risk_status"] == "stockout_before_lead" for p in visible),
            "reorder_within_buffer": sum(p["risk_status"] == "reorder_within_buffer" for p in visible),
            "excess_products": sum(p["excess_quantity"] > 0 for p in visible),
            "aging_products": sum(p["aging_quantity_within_six_months"] > 0 for p in visible),
            "overdue_po_products": sum(any(w["code"] == "overdue_po" for w in p["warnings"]) for p in visible),
            "handled_products": handled_count,
            "recommendation_count": len(recommendations),
        },
        "recommendations": recommendations,
        **recommendation_explanation(),
    }


def mark_product_handled(session: Session, item: Item, note=None, quantity=None, uom=None, expected_date=None):
    existing = session.scalar(select(PurchasingAcknowledgment).where(
        PurchasingAcknowledgment.item_code == item.item_code).order_by(PurchasingAcknowledgment.id.desc()))
    if existing:
        if note is not None: existing.note = note
        if quantity is not None: existing.quantity = Decimal(str(quantity))
        if uom is not None: existing.uom = uom.upper()
        if expected_date is not None: existing.expected_date = expected_date
        session.commit()
        return existing
    record = PurchasingAcknowledgment(item_code=item.item_code,
        acknowledged_at=datetime.now(timezone.utc).replace(tzinfo=None),
        quantity=Decimal(str(quantity)) if quantity is not None else None,
        uom=(uom or item.sell_uom).upper() if (uom or item.sell_uom) else None,
        expected_date=expected_date, note=note)
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


def unmark_product_handled(session: Session, item_code: str):
    rows = session.scalars(select(PurchasingAcknowledgment).where(
        PurchasingAcknowledgment.item_code == item_code)).all()
    for row in rows:
        session.delete(row)
    session.commit()
    return len(rows)
