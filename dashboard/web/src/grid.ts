import { ENDS, type End, type Product } from './api'

export type Kind = 'text' | 'tag' | 'money' | 'percent'

export interface Column {
  key: string
  name: string
  kind: Kind
  value: (p: Product) => string | number | null
}

export const END_ORDER = Object.keys(ENDS) as End[]

export const COLUMNS: Column[] = [
  { key: 'name', name: 'Product', kind: 'text', value: (p) => p.name },
  { key: 'end', name: 'Verdict', kind: 'tag', value: (p) => END_ORDER.indexOf(p.end) },
  { key: 'item', name: 'Item number', kind: 'text', value: (p) => p.item_number },
  { key: 'source', name: 'Supplier', kind: 'tag', value: (p) => p.source },
  { key: 'shop', name: 'Matched to', kind: 'text', value: (p) => p.stage === 'matched' ? p.shop_product?.name ?? null : null },
  { key: 'cost', name: 'Cost', kind: 'money', value: (p) => p.cost },
  { key: 'shipping', name: 'Shipping', kind: 'money', value: (p) => p.shipping },
  { key: 'tax', name: 'Tax and duty', kind: 'money', value: (p) => p.tax },
  { key: 'fees', name: 'Selling fees', kind: 'money', value: (p) => p.fees },
  { key: 'allowances', name: 'Returns, storage', kind: 'money', value: (p) => p.allowances },
  { key: 'price', name: 'Shop price', kind: 'money', value: (p) => p.price },
  { key: 'profit', name: 'Profit each', kind: 'money', value: (p) => p.profit },
  { key: 'margin', name: 'Margin', kind: 'percent', value: (p) => p.margin },
]

export const VIEWS: Record<string, (p: Product) => boolean> = {
  'All products': () => true,
  'What to buy': (p) => p.end === 'BUY',
  'Worth watching': (p) => p.end === 'WATCH',
  'No price': (p) => p.end === 'NO_DATA',
}

export interface GridState {
  view: string
  query: string
  source: string
  group: '' | 'end' | 'source'
  sort: string
  direction: 1 | -1
  hidden: string[]
  tall: boolean
}

export const startingGrid: GridState = {
  view: 'All products',
  query: '',
  source: '',
  group: '',
  sort: 'profit',
  direction: -1,
  hidden: ['shipping', 'tax', 'fees', 'allowances'],
  tall: false,
}

export function visibleProducts(items: Product[], g: GridState, query: string): Product[] {
  const needle = query.trim().toLowerCase()
  const { value } = COLUMNS.find((c) => c.key === g.sort)!
  return items
    .filter((p) => VIEWS[g.view](p) && (!g.source || p.source === g.source)
      && `${p.name}\n${p.item_number}\n${p.supplier}\n${p.shop_product?.name ?? ''}`.toLowerCase().includes(needle))
    .sort((a, b) => {
      const [x, y] = [value(a), value(b)]
      if (x == null || y == null) return Number(x == null) - Number(y == null)
      const order = typeof x === 'string' ? x.localeCompare(String(y), 'en', { numeric: true }) : x - Number(y)
      return order * g.direction
    })
}
