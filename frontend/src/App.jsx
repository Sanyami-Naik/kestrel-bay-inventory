import { useCallback, useEffect, useMemo, useState } from 'react'

const API_URL = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8001').replace(/\/$/, '')

const FILTERS = [
  { id: 'all', label: 'All attention' },
  { id: 'stockout', label: 'Stockout risk' },
  { id: 'safety', label: 'Safety stock' },
  { id: 'aging', label: 'Aging' },
  { id: 'excess', label: 'Excess' },
  { id: 'overdue', label: 'Overdue PO' },
  { id: 'handled', label: 'Handled' },
]

const WARNING_LABELS = {
  overdue_po: 'Open PO is past its expected date',
  po_eta_unverified: 'Incoming PO date is unconfirmed',
  lead_time_range: 'Supplier lead time is a range',
  vendor_sheet_conflict: 'Supplier sheet conflicts with Dana’s estimate',
  no_recent_demand: 'No recent shipped demand found',
  unknown_item_status: 'Item status needs review',
  missing_expiry_date: 'A lot is missing its expiry date',
  credits_netted: 'Customer credits were included in demand',
  inventory_uom_mismatch: 'Some stock units could not be converted',
  sales_uom_mismatch: 'Some sales units could not be converted',
  commitment_uom_mismatch: 'Some order units could not be converted',
  po_uom_mismatch: 'Some PO units could not be converted',
  pack_conversion_uncertain: 'Pack size needs review',
  overdue_customer_commitment: 'A customer order is past its ship date',
  incomplete_acknowledgment: 'Handled order is missing quantity or date',
  acknowledgment_uom_mismatch: 'Handled order units could not be converted',
  overdue_acknowledgment: 'Handled order date has passed',
}

async function api(path, options = {}) {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  })
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = await response.json()
      message = body.detail || message
    } catch {
      // Keep the HTTP status message if the response is not JSON.
    }
    throw new Error(message)
  }
  return response.json()
}

function number(value, digits = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: digits }).format(Number(value))
}

function formatDate(value) {
  if (!value) return 'Not available'
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(`${value}T00:00:00Z`))
}

function riskLabel(status) {
  return {
    stockout_before_lead: 'Stockout risk',
    reorder_within_buffer: 'Safety stock',
    covered: 'Covered',
    no_recent_demand: 'No recent demand',
    unknown_lead_time: 'Review lead time',
  }[status] || 'Review data'
}

function riskClass(status) {
  if (status === 'stockout_before_lead') return 'danger'
  if (status === 'reorder_within_buffer') return 'warning'
  if (status === 'unknown_lead_time') return 'muted'
  return 'good'
}

function primaryIssue(product) {
  if (product.handled) return { label: 'Handled', className: 'handled' }
  if (product.risk_status === 'stockout_before_lead') return { label: 'Act now', className: 'danger' }
  if (product.risk_status === 'reorder_within_buffer') return { label: 'Review order', className: 'warning' }
  if (product.warnings?.some((warning) => warning.code === 'overdue_po')) return { label: 'PO overdue', className: 'danger' }
  if (product.aging_quantity_within_six_months > 0) return { label: 'Aging stock', className: 'warning' }
  if (product.excess_quantity > 0) return { label: 'Excess stock', className: 'teal' }
  return { label: 'Review data', className: 'muted' }
}

function matchesFilter(product, filter) {
  if (filter === 'handled') return product.handled
  if (product.handled) return false
  if (filter === 'all') return true
  if (filter === 'stockout') return product.risk_status === 'stockout_before_lead'
  if (filter === 'safety') return product.risk_status === 'reorder_within_buffer'
  if (filter === 'aging') return product.aging_quantity_within_six_months > 0
  if (filter === 'excess') return product.excess_quantity > 0
  if (filter === 'overdue') return product.warnings?.some((warning) => warning.code === 'overdue_po')
  return true
}

function SummaryCard({ label, value, note, tone, icon }) {
  return (
    <article className={`summary-card ${tone}`}>
      <div className="summary-top"><span className="summary-icon" aria-hidden="true">{icon}</span><span className="summary-label">{label}</span></div>
      <div className="summary-value">{value ?? '—'}</div>
      <div className="summary-note">{note}</div>
    </article>
  )
}

function EmptyState({ title, children }) {
  return <div className="empty-state"><span className="empty-mark">✓</span><h3>{title}</h3><p>{children}</p></div>
}

function ProductTable({ products, onSelect, loading, filter }) {
  if (loading) return <div className="table-state"><span className="spinner" /> Loading purchasing recommendations…</div>
  if (!products.length) return <EmptyState title={filter === 'handled' ? 'No handled products yet' : 'Nothing needs attention in this view'}>{filter === 'handled' ? 'Products you mark as handled will appear here so you can reopen them.' : 'Try another filter or search for a different product.'}</EmptyState>

  return (
    <div className="table-scroll">
      <table>
        <thead><tr><th>Product</th><th>Priority</th><th>Sellable stock</th><th>Daily demand</th><th>Projected run-out</th><th>Excess / aging</th><th aria-label="Open details" /></tr></thead>
        <tbody>
          {products.map((product) => {
            const issue = primaryIssue(product)
            return (
              <tr key={product.item_code} tabIndex="0" onClick={() => onSelect(product.item_code)} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') onSelect(product.item_code) }}>
                <td><div className="product-name">{product.description}</div><div className="product-code">{product.item_code} <span>·</span> {product.category || 'Uncategorized'}</div></td>
                <td><span className={`pill ${issue.className}`}>{issue.label}</span>{product.handled && <div className="cell-note">Risk: {riskLabel(product.risk_status)}</div>}</td>
                <td><strong>{number(product.sellable_on_hand)}</strong><span className="unit"> {product.uom}</span></td>
                <td>{number(product.average_daily_demand, 1)}<span className="unit"> {product.uom}/day</span></td>
                <td>{product.projected_stockout_date ? <><strong>{formatDate(product.projected_stockout_date)}</strong><div className="cell-note">{product.days_until_projected_stockout === 0 ? 'Today' : `${number(product.days_until_projected_stockout)} days`}</div></> : <span className="subtle">No run-out projected</span>}</td>
                <td><div>{product.excess_quantity > 0 ? <strong>{number(product.excess_quantity)} {product.uom} excess</strong> : <span className="subtle">No excess flagged</span>}</div>{product.aging_quantity_within_six_months > 0 && <div className="cell-note aging-text">{number(product.aging_quantity_within_six_months)} {product.uom} aging</div>}</td>
                <td><span className="row-arrow" aria-hidden="true">›</span></td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Metric({ label, value, detail }) {
  return <div className="detail-metric"><span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</div>
}

function OrderList({ title, rows, kind, emptyText }) {
  return (
    <section className="detail-section">
      <div className="section-heading"><h3>{title}</h3><span className="count-badge">{rows?.length || 0}</span></div>
      {!rows?.length ? <p className="section-empty">{emptyText}</p> : (
        <div className="order-list">
          {rows.map((row, index) => (
            <div className="order-row" key={`${row.po_no || row.order_no}-${row.line_no}-${index}`}>
              <span className={`order-icon ${kind}`} aria-hidden="true">{kind === 'incoming' ? '↓' : '↑'}</span>
              <div className="order-copy"><strong>{kind === 'incoming' ? row.po_no : row.order_no}</strong><span>{kind === 'incoming' ? `Due ${formatDate(row.expected_date)}` : `Ships ${formatDate(row.ship_date)}`}</span></div>
              <div className="order-quantity"><strong>{number(kind === 'incoming' ? row.quantity_remaining : row.quantity)} {row.uom}</strong>{row.overdue && <span className="tiny-alert">Overdue</span>}</div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function ProductDetail({ itemCode, onClose, onChanged }) {
  const [product, setProduct] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  const loadProduct = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setProduct(await api(`/api/products/${encodeURIComponent(itemCode)}`))
    } catch (issue) {
      setError(issue.message)
    } finally {
      setLoading(false)
    }
  }, [itemCode])

  useEffect(() => { loadProduct() }, [loadProduct])

  async function toggleHandled() {
    if (!product) return
    const wasHandled = product.handled
    setSaving(true)
    setError('')
    try {
      if (product.handled) {
        await api(`/api/products/${encodeURIComponent(itemCode)}/handled`, { method: 'DELETE' })
      } else {
        await api(`/api/products/${encodeURIComponent(itemCode)}/handled`, {
          method: 'POST', body: JSON.stringify({ note: 'Marked handled from the purchasing dashboard' }),
        })
      }
      await loadProduct()
      await onChanged(wasHandled)
    } catch (issue) {
      setError(issue.message)
    } finally {
      setSaving(false)
    }
  }

  const formulaEntries = Object.entries(product?.calculation?.formulas || {})

  return (
    <div className="detail-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <aside className="detail-panel" role="dialog" aria-modal="true" aria-label="Product purchasing details">
        <div className="detail-toolbar"><span className="eyebrow">PRODUCT DETAILS</span><button className="icon-button" onClick={onClose} aria-label="Close details">×</button></div>
        {loading ? <div className="detail-loading"><span className="spinner" /> Loading product details…</div> : error && !product ? <div className="inline-error">{error}<button className="text-button" onClick={loadProduct}>Try again</button></div> : product && (
          <>
            <div className="detail-title-block">
              <div className="product-code">{product.item_code} <span>·</span> {product.category || 'Uncategorized'}</div>
              <h2>{product.description}</h2>
              <div className="detail-title-meta">{product.handled && <span className="pill handled">Handled</span>}<span className={`pill ${riskClass(product.risk_status)}`}>{riskLabel(product.risk_status)}</span><span>{product.vendor_name || product.vendor_code || 'Supplier unknown'}</span></div>
            </div>
            <div className="detail-action-row">
              <button className={product.handled ? 'button-secondary' : 'button-primary'} onClick={toggleHandled} disabled={saving}>
                {saving ? 'Saving…' : product.handled ? 'Undo handled' : 'Mark as handled'}
              </button>
              {product.handled && <span className="handled-note">Acknowledged; underlying risk is unchanged</span>}
            </div>
            {error && <div className="inline-error compact">{error}</div>}

            <div className="detail-metrics-grid">
              <Metric label="Sellable on hand" value={`${number(product.sellable_on_hand)} ${product.uom}`} detail={`Snapshot ${formatDate(product.latest_inventory_snapshot)}`} />
              <Metric label="Average daily demand" value={`${number(product.average_daily_demand, 1)} ${product.uom}/day`} detail={`Seasonal factor ${number(product.seasonal_factor_next_month, 2)}× next month`} />
              <Metric label="Supplier lead time" value={product.lead_time_min_days === product.lead_time_max_days ? `${number(product.lead_time_days_used)} days` : `${number(product.lead_time_min_days)}–${number(product.lead_time_max_days)} days`} detail={`${number(product.safety_stock_days)} days safety stock`} />
              <Metric label="Projected run-out" value={product.projected_stockout_date ? formatDate(product.projected_stockout_date) : 'Not projected'} detail={product.days_until_projected_stockout !== null ? `${number(product.days_until_projected_stockout)} days from business date` : 'Based on current inputs'} />
            </div>

            {product.risk_status === 'stockout_before_lead' && <div className="explanation-callout danger-callout"><strong>Why this needs attention</strong><p>Current stock is projected to run out before a new order could arrive using the conservative supplier lead time. Review incoming shipments and booked orders below.</p></div>}
            {product.risk_status === 'reorder_within_buffer' && <div className="explanation-callout warning-callout"><strong>Safety stock is at risk</strong><p>Projected supply reaches the safety buffer before replenishment. Consider reviewing this item in the next purchase cycle.</p></div>}
            {product.risk_status === 'covered' && product.excess_quantity > 0 && <div className="explanation-callout teal-callout"><strong>Stock exceeds the near-term target</strong><p>After forecast demand, booked orders and expected receipts through the lead-time, safety and review window, about {number(product.excess_quantity)} {product.uom} remain.</p></div>}

            <section className="detail-section stock-section">
              <div className="section-heading"><h3>Stock by location</h3><span className="subtle">{product.uom}</span></div>
              <div className="location-grid">{Object.entries(product.stock_by_location || {}).map(([location, quantity]) => <div className="location-cell" key={location}><span>{location === 'HCS' ? 'Harbor Cold Storage' : location === 'NB' ? 'New Bedford' : location === 'PVD' ? 'Providence' : location}</span><strong>{number(quantity)}</strong></div>)}</div>
              {product.harbor_cold_storage_qty > 0 && <p className="harbor-note">{number(product.harbor_cold_storage_qty)} {product.uom} is stored at Harbor Cold Storage.</p>}
            </section>

            <div className="detail-metrics-grid compact-grid">
              <Metric label="Booked customer orders" value={`${number(product.open_customer_commitments)} ${product.uom}`} detail={`${product.open_customer_orders?.length || 0} open lines`} />
              <Metric label="Open PO quantity" value={`${number(product.open_po_remaining)} ${product.uom}`} detail={`${product.open_purchase_orders?.length || 0} open lines`} />
              <Metric label="Forecast through target" value={`${number(product.expected_demand_through_target_days)} ${product.uom}`} detail={`${product.target_horizon_days} days including buffer and review`} />
              <Metric label="Projected excess including incoming shipments" value={`${number(product.excess_quantity)} ${product.uom}`} detail="After expected demand and booked orders" />
            </div>

            <OrderList title="Incoming shipments" rows={product.open_purchase_orders} kind="incoming" emptyText="No open purchase orders for this product." />
            <OrderList title="Booked customer orders" rows={product.open_customer_orders} kind="commitment" emptyText="No open customer commitments for this product." />

            <section className="detail-section">
              <div className="section-heading"><h3>Lots nearing expiry</h3><span className="count-badge">{product.aging_lots?.length || 0}</span></div>
              {!product.aging_lots?.length ? <p className="section-empty">No lots expire within six months.</p> : <div className="lot-list">{product.aging_lots.map((lot) => <div className="lot-row" key={`${lot.lot_no}-${lot.location}`}><div><strong>{lot.lot_no}</strong><span>{lot.location} · expires {formatDate(lot.expiry_date)}</span></div><div className="lot-qty"><strong>{number(lot.quantity)} {lot.uom}</strong><span className={lot.expired ? 'expired-text' : 'aging-text'}>{lot.expired ? 'Expired' : `${number(lot.days_to_expiry)} days left`}</span></div></div>)}</div>}
            </section>

            {product.warnings?.length > 0 && <section className="detail-section warning-section"><div className="section-heading"><h3>Items to verify</h3><span className="count-badge warning-count">{product.warnings.length}</span></div><ul className="warning-list">{product.warnings.map((warning, index) => <li key={`${warning.code}-${index}`}><span className="warning-dot" />{WARNING_LABELS[warning.code] || warning.message}</li>)}</ul></section>}

            {formulaEntries.length > 0 && <details className="formula-details"><summary>How this estimate is calculated</summary><div className="formula-list">{formulaEntries.map(([key, value]) => <p key={key}><strong>{key.replaceAll('_', ' ')}</strong>{value}</p>)}</div></details>}
          </>
        )}
      </aside>
    </div>
  )
}

export default function App() {
  const [dashboard, setDashboard] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('all')
  const [selectedItem, setSelectedItem] = useState(null)
  const [refreshing, setRefreshing] = useState(false)

  const loadDashboard = useCallback(async (showLoading = true) => {
    if (showLoading) setLoading(true)
    setError('')
    try {
      setDashboard(await api('/api/dashboard?include_handled=true'))
    } catch (issue) {
      setError(issue.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadDashboard() }, [loadDashboard])

  const allProducts = dashboard?.recommendations || []
  const attentionProducts = allProducts.filter((product) => !product.handled)
  const handledProducts = allProducts.filter((product) => product.handled)
  const attentionCounts = {
    stockout: attentionProducts.filter((product) => product.risk_status === 'stockout_before_lead').length,
    safety: attentionProducts.filter((product) => product.risk_status === 'reorder_within_buffer').length,
    excess: attentionProducts.filter((product) => product.excess_quantity > 0).length,
    aging: attentionProducts.filter((product) => product.aging_quantity_within_six_months > 0).length,
    overdue: attentionProducts.filter((product) => product.warnings?.some((warning) => warning.code === 'overdue_po')).length,
  }

  const products = useMemo(() => {
    const query = search.trim().toLowerCase()
    return allProducts.filter((product) => {
      const matchesSearch = !query || `${product.item_code} ${product.description} ${product.category || ''} ${product.vendor_name || ''}`.toLowerCase().includes(query)
      return matchesSearch && matchesFilter(product, filter)
    })
  }, [allProducts, search, filter])

  async function refreshAfterAction(wasHandled = false) {
    setRefreshing(true)
    await loadDashboard(false)
    if (wasHandled) setFilter('all')
    setRefreshing(false)
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand"><span className="brand-mark">K</span><div><strong>Kestrel Bay</strong><span>SEAFOOD PURCHASING</span></div></div>
        <div className="topbar-right"><span className="live-dot" /> Purchasing workspace <span className="topbar-divider" /> <span className="user-avatar">DO</span><span className="user-name">Dana Okafor</span></div>
      </header>

      <main className="page-content">
        <section className="welcome-row">
          <div><p className="eyebrow">MONDAY PURCHASING REVIEW</p><h1>Good morning, Dana</h1><p className="welcome-copy">Here’s what needs your attention before this week’s orders go out.</p></div>
          <div className="date-card"><span className="date-icon" aria-hidden="true">▦</span><div><span>Business date</span><strong>{dashboard?.business_date ? formatDate(dashboard.business_date) : '—'}</strong></div></div>
        </section>

        {error && !dashboard && <div className="page-error"><div className="error-symbol">!</div><div><strong>We couldn’t load purchasing data</strong><p>{error}. Check that the Nammu API is running and VITE_API_URL points to it.</p><button className="button-secondary" onClick={() => loadDashboard()}>Try again</button></div></div>}

        {dashboard && <>
          <section className="summary-grid" aria-label="Purchasing summary">
            <SummaryCard label="Stockout risks · unhandled" value={attentionCounts.stockout} note={`${handledProducts.filter((product) => product.risk_status === 'stockout_before_lead').length} acknowledged`} tone="card-red" icon="!" />
            <SummaryCard label="Safety warnings · unhandled" value={attentionCounts.safety} note={`${handledProducts.filter((product) => product.risk_status === 'reorder_within_buffer').length} acknowledged`} tone="card-amber" icon="◷" />
            <SummaryCard label="Excess products · unhandled" value={attentionCounts.excess} note={`${handledProducts.filter((product) => product.excess_quantity > 0).length} acknowledged`} tone="card-teal" icon="＋" />
            <SummaryCard label="Aging products · unhandled" value={attentionCounts.aging} note={`${handledProducts.filter((product) => product.aging_quantity_within_six_months > 0).length} acknowledged`} tone="card-orange" icon="⌛" />
            <SummaryCard label="Overdue POs · unhandled" value={attentionCounts.overdue} note={`${handledProducts.filter((product) => product.warnings?.some((warning) => warning.code === 'overdue_po')).length} acknowledged`} tone="card-navy" icon="↗" />
          </section>

          <section className="attention-section">
            <div className="attention-heading"><div><div className="heading-title-line"><h2>This week’s buying list</h2><span className="result-count">{number(attentionProducts.length)} require attention · {number(handledProducts.length)} handled</span></div><p>Handled items keep their risk calculation and can be reopened at any time.</p></div><button className="refresh-button" onClick={() => loadDashboard(false)} disabled={refreshing || loading}><span className={refreshing ? 'refresh-spin' : ''}>↻</span> Refresh</button></div>
            {error && dashboard && <div className="inline-error">Refresh failed: {error}</div>}
            <div className="table-controls"><label className="search-box"><span aria-hidden="true">⌕</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search product, code or supplier" aria-label="Search products" /></label><div className="filter-list" role="tablist" aria-label="Filter products">{FILTERS.map((option) => <button key={option.id} role="tab" aria-selected={filter === option.id} className={filter === option.id ? 'filter-button active' : 'filter-button'} onClick={() => setFilter(option.id)}>{option.label}</button>)}</div></div>
            <div className="results-caption"><span>{filter === 'handled' ? <>Showing <strong>{number(products.length)}</strong> acknowledged items</> : <>Showing <strong>{number(products.length)}</strong> of <strong>{number(attentionProducts.length)}</strong> items requiring attention</>}</span><span className="snapshot-caption">Stock snapshot · {allProducts.find((product) => product.latest_inventory_snapshot) ? formatDate(allProducts.find((product) => product.latest_inventory_snapshot).latest_inventory_snapshot) : 'Latest available'}</span></div>
            <div className="table-card"><ProductTable products={products} onSelect={setSelectedItem} loading={loading} filter={filter} /></div>
            <div className="footnote"><span className="footnote-icon">i</span><span>Estimates use shipped sales, sellable stock, booked customer orders and open purchase orders. Supplier arrival dates can change; check any flagged data before ordering.</span></div>
          </section>
        </>}
      </main>
      <footer className="footer"><span>Nammu purchasing · Kestrel Bay Seafood</span><span>Frozen inventory · New Bedford, Providence & Harbor</span></footer>
      {selectedItem && <ProductDetail itemCode={selectedItem} onClose={() => setSelectedItem(null)} onChanged={refreshAfterAction} />}
    </div>
  )
}
