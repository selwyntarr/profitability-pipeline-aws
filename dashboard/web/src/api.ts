import { useEffect, useState } from 'react'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  let resp: Response
  try {
    resp = await fetch(path, {
      credentials: 'include',
      signal: AbortSignal.timeout(30_000),
      ...(body !== undefined && {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }),
    })
  } catch {
    throw new ApiError(0, 'The dashboard’s server isn’t answering.')
  }
  const data = await resp.json().catch(() => null)
  if (resp.status === 401 && !location.pathname.startsWith('/login')) location.assign('/login')
  if (!resp.ok) throw new ApiError(resp.status, data?.detail ?? 'The dashboard’s server isn’t answering.')
  if (data === null) throw new ApiError(resp.status, 'The dashboard’s server sent an answer that can’t be read.')
  return data
}

export function useApi<T>(path: string, version: number) {
  const [state, setState] = useState<{ data: T | null; error: string | null }>({ data: null, error: null })
  useEffect(() => {
    let current = true
    api<T>(path).then(
      (data) => current && setState({ data, error: null }),
      (e: Error) => current && setState({ data: null, error: e.message }),
    )
    return () => { current = false }
  }, [path, version])
  return state
}

const money = (v: number, sign: string) =>
  `${v < 0 ? '−' : ''}${sign}${Math.abs(v).toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

export const gbp = (v: number) => money(v, '£')

export const inCurrency = (v: number, code: string) => money(v, `${code} `)

export const pct = (v: number) => `${v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(0)}%`

export const num = (v: number) => v.toLocaleString('en-GB')

export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`

export const when = (iso: string) =>
  new Date(iso).toLocaleString('en-GB', { hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short' })

export const PROVENANCE =
  'Product names and shop prices are real. Costs, shipping, tax, fees and sales estimates are made up for the demo.'

export const ENDS = {
  BUY: 'Buy',
  WATCH: 'Watch',
  SKIP: 'Skip',
  NO_DATA: 'No price',
  WAITING: 'Needs review',
  NO_MATCH: 'No match',
  NO_RESULT: 'No result yet',
} as const

export type End = keyof typeof ENDS

export type Stage = 'matched' | 'needs_review' | 'no_match' | 'not_matched_yet'

export type DecisionKind = 'same' | 'different' | 'not_sure' | 'price'

export interface Decision {
  decision: DecisionKind
  price_gbp: number | null
  decided_at: string
}

export interface Answer {
  decision: DecisionKind
  price_gbp: number | null
  outdated: boolean
}

export interface Product {
  product_id: string
  item_number: string
  name: string
  supplier: string
  source: string
  stage: Stage
  end: End
  shop_product: { id: string; name: string; price_gbp?: number | null } | null
  match_reason: string | null
  question: 'price' | 'match' | null
  about: string | null
  answer: Answer | null
  cost: number | null
  cost_original: number | null
  currency: string | null
  shipping: number | null
  tax: number | null
  price: number | null
  fees: number | null
  allowances: number | null
  profit: number | null
  margin: number | null
  reason: string | null
  offers: { product_id: string; supplier: string; unit_cost_gbp: number; landed_cost_gbp: number }[]
  original_file: string
  original_row: number | null
  has_scan: boolean
  decision: Decision | null
}

export type Marks = [string, boolean][]

export interface ReviewItem extends Product {
  name_marks?: Marks
  shop_marks?: Marks
}

export interface SourceCount {
  id: string
  label: string
  accepted: number
  rejected: number
}

export interface Overview {
  sent: number
  accepted: number
  rejected: number
  sources: SourceCount[]
  flow: { stage: Stage; end: End; count: number }[]
  to_review: number
  pending: number
  best_buys: Product[]
  updated_at: string | null
}

export interface PageProps {
  version: number
  refresh: () => void
}
