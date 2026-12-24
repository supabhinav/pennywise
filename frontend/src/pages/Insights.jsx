import { AlertTriangle, Lightbulb } from 'lucide-react'
import { Card, dayText, Loading, Page, Stat, title, useApp, useData } from '../ui'

export default function Insights() {
  const { money } = useApp()
  const data = useData('insights')
  if (!data) return <Loading />
  const f = data.forecast
  const none = <p className="text-muted">Not enough records yet. This gets useful after about a month.</p>
  return (
    <Page name="Insights" about="Worked out on this computer from your own records. Predictions are estimates.">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Likely spending this month" value={money(Math.round(f.month_end_expense))} note={`${money(f.spent)} so far, ${money(f.bills_due)} of bills to come`} />
        <Stat label="Likely left this month" value={money(Math.round(f.month_end_balance))} tone={f.month_end_balance < 0 ? 'bad' : ''} />
        {f.months_used ? <><Stat label="Next month's spending" value={money(Math.round(f.next_month_expense))} note={`Based on ${f.months_used} month${f.months_used > 1 ? 's' : ''}`} />
          <Stat label="Next month's savings" value={money(Math.round(f.next_month_savings))} tone={f.next_month_savings < 0 ? 'bad' : ''} note={`If income is ${money(Math.round(f.next_month_income))}`} /></>
          : <div className="card p-5 text-muted sm:col-span-2">Next month's prediction appears after one full month of records.</div>}
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card name="Patterns and ways to save">{data.tips.length ? <ul className="space-y-3">{data.tips.map((t) => <li key={t} className="flex gap-3"><Lightbulb size={17} className="mt-0.5 shrink-0 text-accent-ink" aria-hidden />{t}</li>)}</ul> : none}</Card>
        <Card name="Unusual expenses">{data.unusual.length ? <ul className="space-y-3">{data.unusual.map((u) => (
          <li key={u.id} className="flex gap-3"><AlertTriangle size={17} className="mt-0.5 shrink-0 text-warn" aria-hidden /><div><div className="font-medium">{u.note || title(u.category)}: <span className="num">{money(u.amount)}</span></div>
            <div className="text-xs text-muted">{dayText(u.date)} · a usual {u.category} expense is {money(u.usual)}</div></div></li>))}</ul> : <p className="text-muted">Nothing unusual in the last 45 days.</p>}</Card>
      </div>
    </Page>
  )
}
