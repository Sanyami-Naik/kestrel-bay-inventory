"""Repeatable CSV-to-database import for the seven supplied BlueTide exports."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import re

import pandas as pd
from sqlalchemy import select

from app.database import Base, SessionLocal, engine
from app.models import Customer, InventoryLot, Item, ItemAlias, PriceRecord, PurchaseOrderLine, SalesLine, Vendor
from app.normalization import (
    clean_text, decimal_value, normalize_code, normalize_status, normalize_uom, pack_weight_lb, parse_date,
)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
KICKOFF_LEAD_TIMES = {
    "BXE": (70, 84),  # Vietnam: 10-12 weeks
    "AFS": (42, 42),  # Chile: about six weeks
    "MNP": (14, 14),  # Canada: about two weeks
}


def load_csv(name):
    path = DATA_DIR / f"{name}.csv"
    if not path.is_file():
        raise FileNotFoundError(f"Expected source CSV: {path}")
    # Keep identifiers and source formatting intact; parse fields explicitly below.
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig").to_dict(orient="records")


def _valid_pack(item):
    weight = pack_weight_lb(item.get("pack_size"), item.get("sell_uom"))
    if normalize_uom(item.get("sell_uom")) != "CS":
        return None, "not_applicable"
    if not clean_text(item.get("pack_size")):
        return None, "missing"
    return (weight, "validated") if weight is not None else (None, "unsupported")


def _vendor_lead(v):
    source = clean_text(v.get("lead_time_days"))
    days = int(source) if source and source.isdigit() else None
    low, high = KICKOFF_LEAD_TIMES.get(v["vendor_code"], (None, None))
    if low is not None:
        return None, low, high, source, "Dana kickoff"
    # Preserve ranges as text instead of pretending they are a single exact value.
    range_match = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*wks\s*", source or "", re.I)
    if range_match:
        return days, int(range_match.group(1)) * 7, int(range_match.group(2)) * 7, source, "vendor export range"
    return days, days, days, source, "vendor export" if days is not None else None


def import_csvs(database_engine=engine):
    """Upsert source rows. Re-running is safe; exact duplicate source lines are skipped."""
    Base.metadata.create_all(database_engine)
    stats = Counter()
    with SessionLocal(bind=database_engine) as session, session.begin():
        # Read existing natural keys in a few queries rather than doing one
        # network round-trip per source row. This keeps hosted PostgreSQL imports
        # practical while retaining the same repeatable upsert behavior.
        vendors_by_code = {row.vendor_code: row for row in session.scalars(select(Vendor))}
        customers_by_code = {row.customer_code: row for row in session.scalars(select(Customer))}
        items_by_code = {row.item_code: row for row in session.scalars(select(Item))}
        aliases_by_code = {row.source_code: row for row in session.scalars(select(ItemAlias))}
        inventory_by_key = {(row.snapshot_date, row.item_code, row.location, row.lot_no): row
                            for row in session.scalars(select(InventoryLot))}
        sales_by_key = {(row.order_no, row.line_no): row for row in session.scalars(select(SalesLine))}
        pos_by_key = {(row.po_no, row.line_no): row for row in session.scalars(select(PurchaseOrderLine))}
        prices_by_key = {(row.source_item_code, row.price_tier, row.effective_from): row
                         for row in session.scalars(select(PriceRecord))}

        # Vendors and customers are loaded before their foreign-key dependents.
        for row in load_csv("vendors"):
            code = normalize_code(row["vendor_code"])
            days, low, high, source, lead_source = _vendor_lead({**row, "vendor_code": code})
            record = vendors_by_code.get(code)
            values = dict(vendor_name=clean_text(row["vendor_name"]) or code,
                country=clean_text(row["country"]), lead_time_days=days,
                lead_time_min_days=low, lead_time_max_days=high, source_lead_time=source,
                lead_time_source=lead_source, payment_terms=None, currency=None,
                contact_email=None, phone=None, address=None)
            if record is None:
                record = Vendor(vendor_code=code, **values)
                session.add(record)
                vendors_by_code[code] = record
            else:
                for key, value in values.items(): setattr(record, key, value)
            stats["vendors"] += 1
        # The session disables autoflush. Persist parent rows before dependent
        # item/PO inserts so PostgreSQL foreign-key checks see the vendors.
        session.flush()
        for row in load_csv("customers"):
            code = normalize_code(row["customer_code"])
            # Retain only the stable key and customer type used by purchasing.
            # Use the key as a non-identifying display placeholder; discard PII
            # and commercial/customer service fields that the MVP never reads.
            values = dict(customer_name=code,
                customer_type=clean_text(row["customer_type"]), salesperson=None,
                city=None, state=None, credit_limit=None, payment_terms=None,
                delivery_route=None, tax_id=None, created_date=None)
            record = customers_by_code.get(code)
            if record is None:
                record = Customer(customer_code=code, **values)
                session.add(record)
                customers_by_code[code] = record
            else:
                for key, value in values.items(): setattr(record, key, value)
            stats["customers"] += 1
        session.flush()

        # Normalize colliding item codes and merge only missing attributes into the
        # first (most complete) source row. Preserve each original code as an alias.
        for row in load_csv("items"):
            code = normalize_code(row["item_code"])
            if code is None: raise ValueError("Item row has an empty item_code")
            pack_lb, pack_status = _valid_pack(row)
            values = dict(description=clean_text(row["description"]) or code,
                category=clean_text(row["category"]), storage=clean_text(row["storage"]),
                pack_size=clean_text(row["pack_size"]), sell_uom=normalize_uom(row["sell_uom"]),
                pack_weight_lb=pack_lb, pack_conversion_status=pack_status,
                vendor_code=normalize_code(row["vendor_code"]),
                shelf_life_months=int(row["shelf_life_months"]) if clean_text(row["shelf_life_months"]) else None,
                status=normalize_status(row["status"], "item"), source_status=clean_text(row["status"]),
                upc=clean_text(row["upc"]), default_bin=clean_text(row["default_bin"]),
                created_date=parse_date(row["created_date"]))
            record = items_by_code.get(code)
            if record is None:
                record = Item(item_code=code, **values)
                session.add(record)
                session.flush()
                items_by_code[code] = record
            else:
                # The canonical row wins. Backfill only fields that were absent.
                for key, value in values.items():
                    if getattr(record, key) is None and value is not None:
                        setattr(record, key, value)
                if record.status == "unknown" and values["status"] != "unknown":
                    record.status, record.source_status = values["status"], values["source_status"]
            original = row["item_code"]
            alias = aliases_by_code.get(original)
            if alias is None:
                alias = ItemAlias(source_code=original, item_code=code)
                session.add(alias)
                aliases_by_code[original] = alias
            elif alias.item_code != code: raise ValueError(f"Alias {original!r} maps to multiple items")
            stats["items_source"] += 1
        session.flush()

        # Import transactional facts. Natural keys make reruns idempotent.
        for row in load_csv("inventory_on_hand"):
            item = normalize_code(row["item_code"])
            key = (parse_date(row["snapshot_date"]), item, clean_text(row["location"]), clean_text(row["lot_no"]))
            values = dict(description_source=clean_text(row["description"]), qty=decimal_value(row["qty"]),
                source_qty=row["qty"], uom=normalize_uom(row["uom"]), source_uom=clean_text(row["uom"]),
                pack_date=parse_date(row["pack_date"]), expiry_date=parse_date(row["expiry_date"]),
                received_date=parse_date(row["received_date"]), unit_cost=decimal_value(row["unit_cost"]),
                vendor_lot_ref=clean_text(row["vendor_lot_ref"]))
            record = inventory_by_key.get(key)
            if record is None:
                record = InventoryLot(snapshot_date=key[0], item_code=item, location=key[2], lot_no=key[3], **values)
                session.add(record)
                inventory_by_key[key] = record
            else:
                for k, v in values.items(): setattr(record, k, v)
            stats["inventory_source"] += 1

        for row in load_csv("sales_lines"):
            item = normalize_code(row["item_code"])
            key = (clean_text(row["order_no"]), int(row["line_no"]))
            customer_name = clean_text(row["customer_name"]) or ""
            values = dict(order_date=parse_date(row["order_date"]), ship_date=parse_date(row["ship_date"]),
                customer_code=normalize_code(row["customer_code"]),
                customer_name_source="TRANSFER" if "TRANSFER" in customer_name.upper() else None,
                item_code=item, item_description_source=clean_text(row["item_description"]),
                qty=decimal_value(row["qty"]), source_qty=row["qty"], uom=normalize_uom(row["uom"]),
                source_uom=clean_text(row["uom"]), unit_price=decimal_value(row["unit_price"]),
                ext_price=decimal_value(row["ext_price"]), status=normalize_status(row["status"], "sales"),
                source_status=clean_text(row["status"]), salesperson=None)
            record = sales_by_key.get(key)
            if record is None:
                record = SalesLine(order_no=key[0], line_no=key[1], **values)
                session.add(record)
                sales_by_key[key] = record
            else:
                for k, v in values.items(): setattr(record, k, v)
            stats["sales_source"] += 1

        seen_po = {}
        for row in load_csv("purchase_orders"):
            key = (clean_text(row["po_no"]), int(row["line_no"]))
            values = dict(vendor_code=normalize_code(row["vendor_code"]), item_code=normalize_code(row["item_code"]),
                order_date=parse_date(row["order_date"]), expected_date=parse_date(row["expected_date"]),
                qty_ordered=decimal_value(row["qty_ordered"]), qty_received=decimal_value(row["qty_received"]),
                uom=normalize_uom(row["uom"]), source_uom=clean_text(row["uom"]), unit_cost=decimal_value(row["unit_cost"]),
                status=normalize_status(row["status"], "purchase_order"), source_status=clean_text(row["status"]),
                incoterms=clean_text(row["incoterms"]), container_no=clean_text(row["container_no"]), buyer=clean_text(row["buyer"]))
            if key in seen_po:
                if seen_po[key] != values: raise ValueError(f"Conflicting duplicate PO line: {key}")
                stats["po_duplicate_rows_skipped"] += 1
                continue
            seen_po[key] = values
            record = pos_by_key.get(key)
            if record is None:
                record = PurchaseOrderLine(po_no=key[0], line_no=key[1], **values)
                session.add(record)
                pos_by_key[key] = record
            else:
                for k, v in values.items(): setattr(record, k, v)
            stats["purchase_order_source"] += 1

        # Price rows for FUEL-SURCH have no item master row; retain their source key.
        for row in load_csv("price_list"):
            source_code = clean_text(row["item_code"])
            item_code = normalize_code(source_code)
            if item_code and item_code not in items_by_code: item_code = None
            tier, effective = clean_text(row["price_tier"]), parse_date(row["effective_from"])
            key = (source_code, tier, effective)
            record = prices_by_key.get(key)
            values = dict(item_code=item_code, price=decimal_value(row["price"]), uom=normalize_uom(row["uom"]),
                effective_to=parse_date(row["effective_to"]))
            if record is None:
                record = PriceRecord(source_item_code=source_code, price_tier=tier, effective_from=effective, **values)
                session.add(record)
                prices_by_key[key] = record
            else:
                for k, v in values.items(): setattr(record, k, v)
            stats["price_source"] += 1
    return dict(stats)


if __name__ == "__main__":
    print(import_csvs())
