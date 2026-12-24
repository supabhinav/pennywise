import { useState } from 'react'
import { ChevronLeft, ChevronRight, Pencil, PiggyBank, Plus, Trash2 } from 'lucide-react'
import { post, query } from '../api'
import { Badge, Button, Card, Check, Confirm, dayText, Empty, Field, Form, IconButton, Loading, Meter, Modal, Money, monthText, Page, Select, title, useApp, useData, useForm } from '../ui'

function BudgetForm({ edit, onClose }) {
  const { save } = useApp()
  const categories = useData('categories')
  const { values: v, bind, set } = useForm(edit ? { category: edit.category === 'all spending' ? '' : edit.category, period: edit.period, amount: edit.limit, carry: edit.carry } : { category: '', period: 'month', amount: '', carry: false })
  if (!categories) return null
  const submit = async () => { await save(post('budgets', { ...v, category: v.category || null }), 'Budget saved.'); onClose() }
  return (
    <Modal name={edit ? 'Edit budget' : 'Add budget'} onClose={onClose}><Form onSubmit={submit} onCancel={onClose}>
      <div className="grid grid-cols-2 gap-4">
        <Field label="For"><Select disabled={!!edit} {...bind('category')} options={[{ value: '', label: 'All spending' }, ...categories.expense.map((c) => ({ value: c.name, label: `${c.icon} ${title(c.name)}` }))]} /></Field>
        <Field label="Every"><Select disabled={!!edit} {...bind('period')} options={['week', 'month', 'year']} /></Field></div>
      <Field label="Limit"><Money {...bind('amount')} required /></Field>
      <Check label="Carry unused money into the next period" checked={v.carry} onChange={(x) => set('carry', x)} />
    </Form></Modal>
  )
}

const shift = (key, by) => { const [y, m] = key.split('-').map(Number); const n = y * 12 + m - 1 + by; return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, '0')}` }

export default function Budgets() {
  const { money, save, today } = useApp()
  const now = today.slice(0, 7)
  const [month, setMonth] = useState(now)
  const data = useData('budgets' + query({ month }))
  const history = useData('budget-history')
  const [open, setOpen] = useState(null)
  if (!data || !history) return <Loading />
  return (
    <Page name="Budgets" about="You are warned at 80%, 90% and 100%" actions={<Button kind="main" icon={Plus} onClick={() => setOpen({ add: true })}>Add budget</Button>}>
      <div className="flex items-center gap-1"><IconButton icon={ChevronLeft} label="Earlier month" onClick={() => setMonth(shift(month, -1))} /><span className="min-w-36 text-center font-medium">{monthText(month, true)}</span>
        <IconButton icon={ChevronRight} label="Later month" disabled={month >= now} onClick={() => setMonth(shift(month, 1))} /></div>
      {data.budgets.length ? <div className="grid gap-4 md:grid-cols-2">{data.budgets.map((b) => (
        <Card key={b.id}><div className="flex items-start justify-between gap-2"><div><div className="font-medium">{title(b.category)}</div><div className="text-xs text-muted">{dayText(b.start)} to {dayText(b.end)}</div></div>
          <div className="flex items-center">{b.percent_used >= 80 && <Badge tone={b.percent_used >= 100 ? 'bad' : 'warn'}>{b.percent_used}% used</Badge>}
            <IconButton icon={Pencil} label={`Edit ${b.category}`} onClick={() => setOpen({ edit: b })} /><IconButton icon={Trash2} label={`Delete ${b.category}`} onClick={() => setOpen({ remove: b })} /></div></div>
          <div className="my-4"><Meter percent={b.percent_used} label={`${b.category} budget used`} /></div>
          <dl className="grid grid-cols-3 gap-2">{[['Budget', money(b.limit + b.carried)], ['Spent', money(b.spent)], b.over_by ? ['Over by', money(b.over_by)] : ['Remaining', money(b.remaining)]].map(([k, x]) => <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className={`num font-medium ${k === 'Over by' ? 'text-bad' : ''}`}>{x}</dd></div>)}</dl>
          {b.carry && <p className="mt-3 text-xs text-muted">Includes {money(b.carried)} carried forward</p>}</Card>))}</div>
        : <Card><Empty icon={PiggyBank} text="Set a limit for one category or for all spending."><Button onClick={() => setOpen({ add: true })}>Add budget</Button></Empty></Card>}
      {history.budgets.length > 0 && <Card name="Monthly budgets over time" flush><div className="relative overflow-x-auto"><table className="w-full">
        <thead><tr><th className="head">Category</th><th className="head text-right">Budget now</th>{history.budgets[0].months.map((m) => <th key={m.key} className="head whitespace-nowrap text-right">{monthText(m.key)}</th>)}</tr></thead>
        <tbody>{history.budgets.map((b) => <tr key={b.category} className="border-t border-line"><td className="cell font-medium">{title(b.category)}</td><td className="cell num text-right">{money(b.limit)}</td>
          {b.months.map((m) => <td key={m.key} className={`cell num whitespace-nowrap text-right ${m.over ? 'font-medium text-bad' : ''}`}>{money(m.spent)}{m.over && <span className="sr-only"> over budget</span>}</td>)}</tr>)}</tbody></table></div>
        <p className="px-5 pb-2 pt-3 text-xs text-muted">Red means the spending was above today's budget.</p></Card>}
      {open?.add && <BudgetForm onClose={() => setOpen(null)} />}{open?.edit && <BudgetForm edit={open.edit} onClose={() => setOpen(null)} />}
      {open?.remove && <Confirm name="Delete budget" text={`Delete the ${open.remove.category} budget? Your transactions stay.`} onClose={() => setOpen(null)}
        onConfirm={() => save(post('budgets', { category: open.remove.category === 'all spending' ? null : open.remove.category, period: open.remove.period, amount: 0 }), 'Deleted.')} />}
    </Page>
  )
}
