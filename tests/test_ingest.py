from datetime import date, datetime

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.database import Base
from app.ingest import import_csvs
from app.models import Customer, InventoryLot, Item, ItemAlias, PriceRecord, PurchaseOrderLine, PurchasingAcknowledgment, SalesLine, Vendor
from app.purchasing import dashboard_payload, get_product_recommendations


def test_import_is_repeatable_and_relationships_resolve():
    db = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(db)
    first = import_csvs(db)
    second = import_csvs(db)
    assert first["sales_source"] == second["sales_source"] == 15750
    with Session(db) as session:
        assert session.scalar(select(func.count()).select_from(Item)) == 45
        assert session.scalar(select(func.count()).select_from(Vendor)) == 8
        assert session.scalar(select(func.count()).select_from(Customer)) == 52
        assert session.scalar(select(func.count()).select_from(InventoryLot)) == 228
        assert session.scalar(select(func.count()).select_from(SalesLine)) == 15750
        assert session.scalar(select(func.count()).select_from(PurchaseOrderLine)) == 375
        assert session.scalar(select(func.count()).select_from(PriceRecord)) == 79
        assert session.scalar(select(func.count()).select_from(ItemAlias)) == 48
        assert all(session.get(Vendor, item.vendor_code) is not None
                   for item in session.scalars(select(Item)) if item.vendor_code)
        assert session.get(Item, "SHR-1620") is not None
        shrimp_aliases = session.scalars(select(ItemAlias).where(ItemAlias.item_code == "SHR-1620")).all()
        assert len(shrimp_aliases) >= 2
        assert {alias.item_code for alias in shrimp_aliases} == {"SHR-1620"}
        assert session.get(PurchaseOrderLine, ("PO-260439", 1)) is not None
        assert session.get(SalesLine, ("SO-245503", 1)).item_code == "SHR-1620"
        assert session.get(InventoryLot, (date(2026, 11, 15), "SHR-1620", "PVD", "L260921-02")) is not None
        unmatched = session.scalars(select(PriceRecord).where(PriceRecord.item_code.is_(None))).all()
        assert unmatched
        assert {record.source_item_code for record in unmatched} == {"FUEL-SURCH", "FUEL SURCHARGE"}

        assert all(customer.customer_name == customer.customer_code and customer.tax_id is None
                   and customer.credit_limit is None and customer.city is None
                   and customer.salesperson is None for customer in session.scalars(select(Customer)))
        assert all(vendor.contact_email is None and vendor.phone is None and vendor.address is None
                   for vendor in session.scalars(select(Vendor)))
        sales = session.scalars(select(SalesLine)).all()
        assert all(row.customer_name_source in {None, "TRANSFER"} and row.salesperson is None for row in sales)
        assert any(row.customer_name_source == "TRANSFER" for row in sales)

        before = next(row for row in get_product_recommendations(session) if row["item_code"] == "SHR-1620")
        session.add(PurchasingAcknowledgment(item_code="SHR-1620", acknowledged_at=datetime(2026, 11, 16), note="handled"))
        session.commit()
        with_handled = dashboard_payload(session, include_handled=True)
        without_handled = dashboard_payload(session, include_handled=False)
        handled_product = next(row for row in with_handled["recommendations"] if row["item_code"] == "SHR-1620")
        assert handled_product["handled"] is True
        assert handled_product["risk_status"] == before["risk_status"]
        assert handled_product["excess_quantity"] == before["excess_quantity"]
        assert all(row["item_code"] != "SHR-1620" for row in without_handled["recommendations"])
