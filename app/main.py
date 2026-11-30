from datetime import date

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import BUSINESS_DATE, CORS_ORIGINS
from app.database import Base, engine, get_session
import app.models  # noqa: F401 - registers model metadata
from app.models import Item
from app.normalization import normalize_code
from app.purchasing import (
    dashboard_payload, get_product_recommendations, mark_product_handled,
    recommendation_explanation, unmark_product_handled,
)

app = FastAPI(title="Nammu", description="Kestrel Bay purchasing data foundation")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)
Base.metadata.create_all(engine)


@app.get("/health")
def health():
    return {"status": "ok", "business_date": BUSINESS_DATE.isoformat()}


class HandledRequest(BaseModel):
    note: str | None = None
    quantity: float | None = Field(default=None, gt=0)
    uom: str | None = None
    expected_date: date | None = None


@app.get("/api/dashboard")
def dashboard(include_handled: bool = False, session: Session = Depends(get_session)):
    return dashboard_payload(session, include_handled=include_handled)


@app.get("/api/recommendations")
def recommendations(include_handled: bool = False, session: Session = Depends(get_session)):
    payload = dashboard_payload(session, include_handled=include_handled)
    return {"business_date": payload["business_date"],
            "recommendations": payload["recommendations"],
            "formulas": payload["formulas"], "assumptions": payload["assumptions"]}


@app.get("/api/products/{item_code}")
def product_detail(item_code: str, session: Session = Depends(get_session)):
    code = normalize_code(item_code)
    result = next((row for row in get_product_recommendations(session) if row["item_code"] == code), None)
    if result is None:
        raise HTTPException(status_code=404, detail="Frozen product not found")
    return {**result, "calculation": recommendation_explanation()}


@app.post("/api/products/{item_code}/handled")
def mark_handled(item_code: str, body: HandledRequest | None = None,
                 session: Session = Depends(get_session)):
    code = normalize_code(item_code)
    item = session.get(Item, code)
    if item is None:
        raise HTTPException(status_code=404, detail="Product not found")
    record = mark_product_handled(session, item,
        note=body.note if body else None,
        quantity=body.quantity if body else None,
        uom=body.uom if body else None,
        expected_date=body.expected_date if body else None)
    return {"item_code": code, "handled": True, "acknowledged_at": record.acknowledged_at.isoformat(),
            "quantity": float(record.quantity) if record.quantity is not None else None,
            "uom": record.uom, "expected_date": record.expected_date.isoformat() if record.expected_date else None,
            "note": record.note}


@app.delete("/api/products/{item_code}/handled")
def undo_handled(item_code: str, session: Session = Depends(get_session)):
    code = normalize_code(item_code)
    item = session.get(Item, code)
    if item is None:
        raise HTTPException(status_code=404, detail="Product not found")
    removed = unmark_product_handled(session, code)
    return {"item_code": code, "handled": False, "removed_acknowledgments": removed}
