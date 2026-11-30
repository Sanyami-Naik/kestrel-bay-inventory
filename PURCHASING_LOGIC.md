# Phase 2 purchasing logic

The purchasing calculations live in `app/purchasing.py`. They use simple dated balances and historical averages so each recommendation can be traced to its inputs.

## Inputs and filters

- Business date is fixed at **November 16, 2026**. Inventory uses the latest available snapshot (currently November 15).
- Only frozen, non-discontinued, non-`ZZ` items are included. `unknown` source statuses stay visible with a warning.
- Sellable stock combines NB, PVD, and HCS, excluding QA-HOLD and DAMAGED. Expired lots are excluded from available stock and shown as aged lots. Inventory with no expiry remains available but is flagged.
- Historical demand uses shipped date and the 365 calendar dates ending on the business date. It includes invoiced quantities, nets credit quantities, and excludes cancelled/open sales, zero-price sample lines, internal transfers, and the cruise customer.
- Open customer lines are additional dated demand commitments. Past-due open lines are treated as due on the business date and flagged.
- Only open PO residuals (`ordered - received`) are considered. Future expected dates are tentative receipts; past-due POs are flagged and excluded from available projected supply until confirmed.
- Received and closed PO lines are excluded by status even when `qty_received < qty_ordered`, following Dana's stated rule that only partial POs left open remain outstanding. The source export contains exceptions; whether those quantity gaps represent supply still owed needs confirmation.
- Quantities are kept in the item's sell unit. Case/pound conversions use only validated pack data; rows that cannot be safely converted are omitted from that sum and surfaced as warnings.

## Assumptions to validate with Dana

- Open customer commitments are treated as additional demand on top of the historical demand forecast. This is conservative and may overestimate demand if booked orders are already represented by the forecast.
- Received and closed POs are excluded even when their received quantity is below the ordered quantity, following Dana's stated requirements. The source export has mismatches, so some remaining quantities may be omitted if those PO statuses are inaccurate.
- Validate both assumptions with Dana before production use. The current code intentionally retains these rules pending that review.

## Formulas

1. **Average daily demand** = `max(0, net invoiced sell-unit quantity over 365 days) / 365`.
2. **Monthly seasonality** = observed daily demand for that item in that calendar month, smoothed with 30 days at its average daily rate, divided by the average daily rate. The factor is bounded to `0.5–2.0`; with no baseline demand it is `1.0`.
3. **Projected balance by date** = prior balance + dated non-overdue receipts − daily seasonal demand − dated open customer commitments. The first date below zero is the projected stockout date.
4. **Risk window** = supplier lead time at the upper end of its range plus safety stock. The product is critical if projected stockout is within lead time, and reorder-soon if it is within lead time plus safety days.
5. **Safety stock** = 14 days for Vietnam/Chile imports; 7 days for Canada and other suppliers. These are initial operating assumptions based on Dana's comments.
6. **Excess quantity** = positive sellable stock + receipts due during the target window − open commitments due during the target window − forecast demand through lead time + safety stock + a 7-day review period.
7. **Aging** = positive sellable lot quantity with expiry on or before **May 16, 2027** (six calendar months after the business date). Expired inventory is reported separately and excluded from supply.

## REST endpoints

- `GET /api/dashboard?include_handled=false` — summary counts, prioritized recommendations, formulas, and assumptions.
- `GET /api/recommendations?include_handled=false` — recommendation list and calculation notes.
- `GET /api/products/{item_code}` — one product's calculated values, lots, commitments, POs, and warnings.
- `POST /api/products/{item_code}/handled` — mark a product handled. Optional JSON body: `{"note":"Called vendor","quantity":120,"uom":"CS","expected_date":"2027-01-15"}`.
- `DELETE /api/products/{item_code}/handled` — undo the handled action.

Handled products are hidden from the default dashboard/recommendation list. A manual order changes projected supply only when both quantity and expected date are provided. The endpoint stores the action in the existing purchasing acknowledgment table; it does not create or send a vendor PO.

## Limits

Seasonality is a smoothed item-level calendar-month rate from one year of history, not a multi-year seasonal model. A future PO ETA is a planning estimate, not confirmation. Harbor cost is not calculated because the exports provide no pallet counts or storage rates. No PO quantity recommendation or automated purchase order is generated in this phase.
