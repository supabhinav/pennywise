import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { dayText, monthText, title, useApp } from './ui'

const label = (key) => (key.length === 7 ? monthText(key) : String(+key.slice(8)))

function Tip({ active, payload, label: key }) {
  const { money } = useApp()
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-pop">
      <div className="mb-1 font-medium">{key.length === 7 ? monthText(key, true) : dayText(key)}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-sm" style={{ background: p.color }} /><span className="text-muted">{title(p.dataKey)}</span>
          <span className="num ml-auto pl-4 font-medium">{money(p.value)}</span>
        </div>
      ))}
    </div>
  )
}

const compact = (value) => new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 }).format(value)

/** Income and expenses side by side, on one axis. `only` shows a single series. */
export function MoneyBars({ data, only, height = 240, name }) {
  const { money } = useApp()
  const series = only ? [only] : ['income', 'expense']
  const colors = { income: 'var(--series-1)', expense: 'var(--series-2)' }
  return (
    <figure>
      {!only && (
        <figcaption className="mb-3 flex gap-4 text-xs text-muted">
          {series.map((s) => <span key={s} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: colors[s] }} />{title(s)}</span>)}
        </figcaption>
      )}
      <div style={{ height }} aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} barGap={2} margin={{ top: 4, right: 0, left: 0, bottom: 0 }} accessibilityLayer={false}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="key" tickFormatter={label} tickLine={false} axisLine={{ stroke: 'var(--line)' }} tick={{ fill: 'var(--muted)', fontSize: 12 }} minTickGap={12} />
            <YAxis tickFormatter={compact} tickLine={false} axisLine={false} width={48} tick={{ fill: 'var(--muted)', fontSize: 12 }} />
            <Tooltip content={<Tip />} cursor={{ fill: 'var(--sunken)' }} isAnimationActive={false} />
            {series.map((s) => <Bar key={s} dataKey={s} fill={only ? 'var(--series-1)' : colors[s]} radius={[4, 4, 0, 0]} maxBarSize={22} isAnimationActive={false} />)}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <table className="sr-only">
        <caption>{name}</caption>
        <thead><tr><th>Period</th>{series.map((s) => <th key={s}>{s}</th>)}</tr></thead>
        <tbody>{data.map((d) => <tr key={d.key}><td>{d.key}</td>{series.map((s) => <td key={s}>{money(d[s])}</td>)}</tr>)}</tbody>
      </table>
    </figure>
  )
}

/** Labelled bars for amounts by name, largest first. One colour, because the labels carry the names. */
export function NameBars({ values, icons, limit = 20 }) {
  const { money } = useApp()
  const rows = Object.entries(values).slice(0, limit)
  const total = Object.values(values).reduce((a, b) => a + b, 0)
  const most = rows[0]?.[1] || 1
  return (
    <ul className="space-y-3.5">
      {rows.map(([name, amount]) => (
        <li key={name}>
          <div className="mb-1.5 flex items-baseline justify-between gap-3">
            <span className="truncate">{icons?.[name] && <span aria-hidden className="mr-2">{icons[name].icon}</span>}{title(name)}</span>
            <span className="num whitespace-nowrap font-medium">{money(amount)} <span className="ml-1 inline-block w-9 text-right text-xs font-normal text-muted">{Math.round((100 * amount) / total)}%</span></span>
          </div>
          <div className="h-2 rounded-r bg-[var(--series-1)]" style={{ width: `${Math.max(1, (100 * amount) / most)}%` }} />
        </li>
      ))}
    </ul>
  )
}
