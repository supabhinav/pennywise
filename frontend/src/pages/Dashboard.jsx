import { useState } from 'react'
import { Plus, ReceiptText } from 'lucide-react'
import { MoneyBars, NameBars } from '../charts'
import { Button, Card, Empty, Loading, Meter, Page, Stat, title, useApp, useData } from '../ui'
import { iconsOf, Row, TransactionForm } from './Transactions'

export default function Dashboard() {
  const { me, money, today } = useApp()
  const data = useData('overview')
  const categories = useData('categories')
  const [adding, setAdding] = useState(false)
  if (!data || !categories) return <Loading />
  const { summary: s, accounts, budgets, goals } = data
  const rate = s.income ? Math.round((100 * s.balance) / s.income) : null
  const month = new Date(today + 'T00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const more = (page) => <a className="link text-[13px]" href={`#/${page}`}>View all</a>
  return (
    <Page name={`Hello, ${me.name}`} about={month} actions={<Button kind="main" icon={Plus} onClick={() => setAdding(true)}>Add transaction</Button>}>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Total balance" value={money(accounts.total_balance)} note={`Across ${accounts.accounts.filter((a) => !a.archived).length} accounts`} tone={accounts.total_balance < 0 ? 'bad' : ''} />
        <Stat label="Income this month" value={money(s.income)} />
        <Stat label="Expenses this month" value={money(s.expense)} />
        <Stat label="Saved this month" value={money(s.balance)} note={rate === null ? 'No income recorded yet' : `${rate}% of income`} tone={s.balance < 0 ? 'bad' : ''} />
      </div>
      <div className="grid gap-5 lg:grid-cols-5">
        <Card name="Income and expenses" className="lg:col-span-3"><MoneyBars data={data.months} name="Income and expenses, last 6 months" /></Card>
        <Card name="Spending by category" action={more('reports')} className="lg:col-span-2">
          {s.expense ? <NameBars values={s.expense_by_category} icons={iconsOf(categories, 'expense')} limit={6} /> : <Empty text="No expenses this month." />}</Card>
      </div>
      <div className="grid gap-5 lg:grid-cols-5">
        <Card name="Recent transactions" action={more('transactions')} className="lg:col-span-3" flush>
          {data.recent.length ? <table className="w-full"><tbody>{data.recent.map((t) => <Row key={t.id} t={t} icons={iconsOf(categories, t.type)} />)}</tbody></table>
            : <Empty icon={ReceiptText} text="Nothing here yet. Add your first income or expense."><Button onClick={() => setAdding(true)}>Add transaction</Button></Empty>}</Card>
        <div className="space-y-5 lg:col-span-2">
          <Card name="Budgets" action={more('budgets')}>
            {budgets.length ? <ul className="space-y-4">{budgets.slice(0, 5).map((b) => (
              <li key={b.id}><div className="mb-1.5 flex justify-between gap-3"><span>{title(b.category)}{b.period !== 'month' && <span className="text-muted"> ({b.period})</span>}</span>
                <span className={`num ${b.over_by ? 'font-medium text-bad' : 'text-muted'}`}>{b.over_by ? `${money(b.over_by)} over` : `${money(b.remaining)} left`}</span></div>
                <Meter percent={b.percent_used} label={`${b.category} budget used`} /></li>))}</ul>
              : <p className="text-muted">No budgets yet. <a className="link" href="#/budgets">Set one</a></p>}</Card>
          <Card name="Savings goals" action={more('goals')}>
            {goals.length ? <ul className="space-y-4">{goals.slice(0, 3).map((g) => (
              <li key={g.id}><div className="mb-1.5 flex justify-between gap-3"><span className="truncate">{g.name}</span><span className="num text-muted">{g.percent}%</span></div><Meter plain percent={g.percent} label={g.name} /></li>))}</ul>
              : <p className="text-muted">No goals yet. <a className="link" href="#/goals">Add one</a></p>}</Card>
        </div>
      </div>
      {adding && <TransactionForm onClose={() => setAdding(false)} />}
    </Page>
  )
}
