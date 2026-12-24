import { useState } from 'react'
import { ChevronLeft, ChevronRight, Download } from 'lucide-react'
import { download, query } from '../api'
import { MoneyBars, NameBars } from '../charts'
import { Button, Card, dayText, Empty, Field, IconButton, Input, Loading, Page, Stat, Tabs, useApp, useData, useForm } from '../ui'
import { iconsOf } from './Transactions'

const change = (now, before) => (now === before && before ? 'Same as the period before' : before ? `${now >= before ? '+' : '−'}${Math.abs(Math.round((100 * (now - before)) / before))}% on the period before` : 'Nothing to compare with')
const nextDay = (iso, by) => { const d = new Date(iso + 'T12:00Z'); d.setUTCDate(d.getUTCDate() + by); return d.toISOString().slice(0, 10) }

export default function Reports() {
  const { money, today, notify } = useApp()
  const [period, setPeriod] = useState('month')
  const [day, setDay] = useState(today)
  const { values: range, bind } = useForm({ start: today.slice(0, 8) + '01', end: today })
  const custom = period === 'custom'
  const ready = !custom || (range.start && range.end && range.start <= range.end)
  const data = useData(ready ? 'report' + query(custom ? { period, ...range } : { period, day }) : null)
  const categories = useData('categories')
  if (!data || !categories) return <Loading />
  const file = (kind) => download(`export/${kind}` + query({ start: data.start, end: data.end })).catch((e) => notify(e.message, 'bad'))
  return (
    <Page name="Reports" about={`${dayText(data.start)} to ${dayText(data.end)}`} actions={[['pdf', 'PDF'], ['xlsx', 'Excel'], ['csv', 'CSV']].map(([k, n]) => <Button key={k} icon={Download} onClick={() => file(k)}>{n}</Button>)}>
      <div className="flex flex-wrap items-end gap-3">
        <Tabs label="Period" value={period} onChange={(p) => { setPeriod(p); setDay(today) }} options={[['week', 'Week'], ['month', 'Month'], ['year', 'Year'], ['financial year', 'Financial year'], ['custom', 'Custom']]} />
        {custom ? <><Field label="From"><Input type="date" {...bind('start')} /></Field><Field label="To"><Input type="date" {...bind('end')} /></Field></>
          : <span className="flex"><IconButton icon={ChevronLeft} label="Earlier" onClick={() => setDay(nextDay(data.start, -1))} /><IconButton icon={ChevronRight} label="Later" disabled={data.end >= today} onClick={() => setDay(nextDay(data.end, 1))} /></span>}
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Income" value={money(data.income)} note={change(data.income, data.previous.income)} /><Stat label="Expenses" value={money(data.expense)} note={change(data.expense, data.previous.expense)} />
        <Stat label="Saved" value={money(data.balance)} tone={data.balance < 0 ? 'bad' : ''} note={`Before: ${money(data.previous.balance)}`} />
        <Stat label="Savings rate" value={data.savings_rate === null ? 'No income' : `${data.savings_rate}%`} note={data.previous.savings_rate === null ? '' : `Before: ${data.previous.savings_rate}%`} /></div>
      {!data.income && !data.expense ? <Card><Empty text="No records in this period." /></Card> : <>
        <Card name={data.trend_by === 'month' ? 'Income and expenses by month' : 'Spending by day'}>{data.trend_by === 'month' ? <MoneyBars data={data.trend} name="Income and expenses by month" /> : <MoneyBars data={data.trend} only="expense" name="Spending by day" />}</Card>
        <div className="grid gap-5 lg:grid-cols-2">
          <Card name="Expenses by category">{data.expense ? <NameBars values={data.expense_by_category} icons={iconsOf(categories, 'expense')} /> : <p className="text-muted">No expenses.</p>}</Card>
          <div className="space-y-5"><Card name="Income by category">{data.income ? <NameBars values={data.income_by_category} icons={iconsOf(categories, 'income')} /> : <p className="text-muted">No income.</p>}</Card>
            {data.expense > 0 && <Card name="Expenses by payment method"><NameBars values={data.by_method} /></Card>}
            <Card name="GST"><dl className="space-y-1.5"><div className="flex justify-between"><dt className="text-muted">Paid on expenses</dt><dd className="num font-medium">{money(data.gst_paid)}</dd></div>
              <div className="flex justify-between"><dt className="text-muted">Collected on income</dt><dd className="num font-medium">{money(data.gst_collected)}</dd></div></dl>
              <p className="mt-3 text-xs text-muted">Totals of the GST you entered. Check them before using them in a tax return.</p></Card></div></div></>}
    </Page>
  )
}
