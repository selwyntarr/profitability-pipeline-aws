export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, { credentials: 'include', ...init })
  if (resp.status === 401) {
    if (!location.pathname.startsWith('/login')) location.assign('/login')
    throw new Error('unauthenticated')
  }
  if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
  return resp.json()
}

export const gbp = (v?: number | null) =>
  v == null ? '—' : `£${v.toLocaleString('en-GB', { maximumFractionDigits: 2, minimumFractionDigits: 2 })}`

export const pct = (v?: number | null) =>
  v == null ? '—' : `${(v * 100).toFixed(1)}%`

export const num = (v?: number | null) => (v == null ? '—' : v.toLocaleString('en-GB'))

export const timeShort = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString('en-GB', { hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short' }) : '—'

export interface Product {
  ean: string
  name: string
  supplier: string
  source: string
  verdict: 'BUY' | 'WATCH' | 'SKIP' | 'NO_DATA'
  verdict_reason: string
  unit_cost_gbp: number
  weight_kg: number
  moq: number
  landed_cost_gbp: number
  capital_required_gbp: number
  restricted?: boolean
  amazon_price_gbp?: number
  total_fees_gbp?: number
  allowances_gbp?: number
  profit_gbp?: number
  margin_pct?: number
  roi_pct?: number
  est_monthly_sales?: number
  est_monthly_profit_gbp?: number
  breakeven_price_gbp?: number
  price_stability?: number
  fees_source?: string
  scored_at: string
  market?: {
    price_gbp: number
    avg_price_90d_gbp: number
    sales_rank: number
    units_sold_30d?: number | null
    offer_count: number
  }
  supplier_offers?: { supplier: string; source: string; unit_cost_gbp: number; landed_cost_gbp: number }[]
}
