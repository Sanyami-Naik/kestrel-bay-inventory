from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Vendor(Base):
    __tablename__ = "vendors"
    vendor_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    vendor_name: Mapped[str] = mapped_column(String(200), nullable=False)
    country: Mapped[str | None] = mapped_column(String(80))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    lead_time_min_days: Mapped[int | None] = mapped_column(Integer)
    lead_time_max_days: Mapped[int | None] = mapped_column(Integer)
    source_lead_time: Mapped[str | None] = mapped_column(String(80))
    lead_time_source: Mapped[str | None] = mapped_column(String(80))
    payment_terms: Mapped[str | None] = mapped_column(String(80))
    currency: Mapped[str | None] = mapped_column(String(8))
    contact_email: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(80))
    address: Mapped[str | None] = mapped_column(Text)


class Customer(Base):
    __tablename__ = "customers"
    customer_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_type: Mapped[str | None] = mapped_column(String(40))
    salesperson: Mapped[str | None] = mapped_column(String(80))
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(8))
    credit_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    payment_terms: Mapped[str | None] = mapped_column(String(80))
    delivery_route: Mapped[str | None] = mapped_column(String(40))
    tax_id: Mapped[str | None] = mapped_column(String(80))
    created_date: Mapped[date | None] = mapped_column(Date)


class Item(Base):
    __tablename__ = "items"
    item_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(250), nullable=False)
    category: Mapped[str | None] = mapped_column(String(80))
    storage: Mapped[str | None] = mapped_column(String(32))
    pack_size: Mapped[str | None] = mapped_column(String(80))
    sell_uom: Mapped[str | None] = mapped_column(String(12))
    pack_weight_lb: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    pack_conversion_status: Mapped[str] = mapped_column(String(24), nullable=False)
    vendor_code: Mapped[str | None] = mapped_column(ForeignKey("vendors.vendor_code"))
    shelf_life_months: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    source_status: Mapped[str | None] = mapped_column(String(40))
    upc: Mapped[str | None] = mapped_column(String(32))
    default_bin: Mapped[str | None] = mapped_column(String(40))
    created_date: Mapped[date | None] = mapped_column(Date)
    aliases: Mapped[list["ItemAlias"]] = relationship(back_populates="item", cascade="all, delete-orphan")


class ItemAlias(Base):
    __tablename__ = "item_aliases"
    source_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_code: Mapped[str] = mapped_column(ForeignKey("items.item_code"), nullable=False)
    item: Mapped[Item] = relationship(back_populates="aliases")


class InventoryLot(Base):
    __tablename__ = "inventory_lots"
    snapshot_date: Mapped[date] = mapped_column(Date, primary_key=True)
    item_code: Mapped[str] = mapped_column(ForeignKey("items.item_code"), primary_key=True)
    location: Mapped[str] = mapped_column(String(32), primary_key=True)
    lot_no: Mapped[str] = mapped_column(String(64), primary_key=True)
    description_source: Mapped[str | None] = mapped_column(String(250))
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    source_qty: Mapped[str] = mapped_column(String(40), nullable=False)
    uom: Mapped[str | None] = mapped_column(String(12))
    source_uom: Mapped[str | None] = mapped_column(String(12))
    pack_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    received_date: Mapped[date | None] = mapped_column(Date)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    vendor_lot_ref: Mapped[str | None] = mapped_column(String(80))


class SalesLine(Base):
    __tablename__ = "sales_lines"
    order_no: Mapped[str] = mapped_column(String(40), primary_key=True)
    line_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    ship_date: Mapped[date] = mapped_column(Date, nullable=False)
    customer_code: Mapped[str] = mapped_column(ForeignKey("customers.customer_code"), nullable=False)
    customer_name_source: Mapped[str | None] = mapped_column(String(200))
    item_code: Mapped[str] = mapped_column(ForeignKey("items.item_code"), nullable=False)
    item_description_source: Mapped[str | None] = mapped_column(String(250))
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    source_qty: Mapped[str] = mapped_column(String(40), nullable=False)
    uom: Mapped[str | None] = mapped_column(String(12))
    source_uom: Mapped[str | None] = mapped_column(String(12))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    ext_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    status: Mapped[str | None] = mapped_column(String(24))
    source_status: Mapped[str | None] = mapped_column(String(24))
    salesperson: Mapped[str | None] = mapped_column(String(80))


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"
    po_no: Mapped[str] = mapped_column(String(40), primary_key=True)
    line_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_code: Mapped[str] = mapped_column(ForeignKey("vendors.vendor_code"), nullable=False)
    item_code: Mapped[str] = mapped_column(ForeignKey("items.item_code"), nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_date: Mapped[date] = mapped_column(Date, nullable=False)
    qty_ordered: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    qty_received: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    uom: Mapped[str | None] = mapped_column(String(12))
    source_uom: Mapped[str | None] = mapped_column(String(12))
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    status: Mapped[str | None] = mapped_column(String(24))
    source_status: Mapped[str | None] = mapped_column(String(24))
    incoterms: Mapped[str | None] = mapped_column(String(80))
    container_no: Mapped[str | None] = mapped_column(String(80))
    buyer: Mapped[str | None] = mapped_column(String(80))


class PurchasingAcknowledgment(Base):
    """Dana's manual record that an off-system order has already been placed."""
    __tablename__ = "purchasing_acknowledgments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_code: Mapped[str] = mapped_column(ForeignKey("items.item_code"), nullable=False)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    uom: Mapped[str | None] = mapped_column(String(12))
    expected_date: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)


class PriceRecord(Base):
    __tablename__ = "price_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_item_code: Mapped[str] = mapped_column(String(64), nullable=False)
    item_code: Mapped[str | None] = mapped_column(ForeignKey("items.item_code"))
    price_tier: Mapped[str] = mapped_column(String(32), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    uom: Mapped[str | None] = mapped_column(String(12))
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    __table_args__ = (UniqueConstraint("source_item_code", "price_tier", "effective_from", name="uq_price_source_tier_date"),)
