import { useState } from 'react'
import { CalendarClock, ChevronDown, Pause, Pencil, Play, Plus, Trash2 } from 'lucide-react'
import { del, post, put } from '../api'
import { Badge, Button, Card, Check, Confirm, dayText, Empty, Field, Form, IconButton, Input, Loading, Modal, Money, Page, Select, Tabs, title, useApp, useData, useForm } from '../ui'

function BillForm({ edit, onClose }) {
  const { today, save, money } = useApp()
  const accounts = useData('accounts')?.accounts.filter((a) => !a.archived || a.id === edit?.account_id)
  const categories = useData('categories')
  const [loan, setLoan] = useState(edit?.principal ? 'loan' : 'bill')
  const { values: v, bind, set } = useForm({ name: '', type: 'expense', amount: '', category: 'bills', frequency: 'month', next_date: today, account_id: '', auto: false, payments: '', principal: '', rate: '', ...edit })
  if (!accounts || !categories) return null
  const isLoan = loan === 'loan'
  const names = categories[v.type].map((c) => c.name)
  // Changed loan terms need a new EMI, unless one is typed in.
  const term = (name) => ({ value: v[name] ?? '', onChange: (e) => { set(name, e.target.value); if (edit && +v.amount === edit.amount) set('amount', '') } })
  const submit = async () => {
    if (edit) {
      const made = await save(put(`bills/${edit.id}`, { name: v.name, category: names.includes(v.category) ? v.category : names[0], amount: v.amount || null, frequency: v.frequency,
        next_date: v.next_date === edit.next_date ? null : v.next_date, account_id: +v.account_id, auto: v.auto, payments: v.payments || null, principal: isLoan ? v.principal : null, rate: isLoan ? v.rate || 0 : null }))
      await save(Promise.resolve(), `Saved: ${money(made.amount)} each time.`)
      return onClose()
    }
    const made = await save(post('bills', { name: v.name, type: isLoan ? 'expense' : v.type, category: names.includes(v.category) ? v.category : names[0], amount: v.amount || null, frequency: isLoan ? 'month' : v.frequency,
      next_date: v.next_date, account_id: +v.account_id || accounts[0].id, method: 'bank transfer', auto: v.auto, payments: v.payments || null, principal: isLoan ? v.principal : null, rate: isLoan ? v.rate || 0 : null }))
    await save(Promise.resolve(), `Saved: ${money(made.amount)} each time.`)
    onClose()
  }
  return (
    <Modal name={edit ? `Edit ${edit.name}` : 'Add recurring payment'} onClose={onClose}><Form onSubmit={submit} onCancel={onClose}>
      {edit ? <p className="text-muted">Changes apply from the next payment. Payments already recorded stay the same.</p> : <Tabs label="Kind" value={loan} onChange={(k) => { setLoan(k); set('type', 'expense') }} options={[['bill', 'Bill or income'], ['loan', 'Loan or EMI']]} />}
      <div className="grid grid-cols-2 gap-4">
        <Field label="Name" className="col-span-2"><Input {...bind('name')} required maxLength={40} autoFocus placeholder={isLoan ? 'Car loan' : 'Rent, electricity, Netflix, salary…'} /></Field>
        {isLoan ? <><Field label="Loan amount"><Money {...term('principal')} required /></Field><Field label="Interest (% a year)"><Money min="0" max="100" {...term('rate')} required /></Field>
          <Field label={edit ? 'Total months' : 'Months left'} hint={edit ? `${edit.paid_count} already paid` : ''}><Input type="number" min={edit?.paid_count || 1} max="600" {...term('payments')} required /></Field><Field label="EMI" hint="Empty: calculated for you"><Money {...bind('amount')} /></Field></>
          : <><Field label="Type"><Select disabled={!!edit} {...bind('type')} options={['expense', 'income']} /></Field><Field label="Amount"><Money {...bind('amount')} required /></Field>
            <Field label="Repeats every"><Select {...bind('frequency')} options={['day', 'week', 'month', 'year']} /></Field><Field label="Ends after" hint={edit?.paid_count ? `Total payments, ${edit.paid_count} already made` : 'Number of payments, optional'}><Input type="number" min={edit?.paid_count || 1} max="600" {...bind('payments')} /></Field></>}
        <Field label="Next date"><Input type="date" {...bind('next_date')} required /></Field>
        <Field label="Category"><Select value={names.includes(v.category) ? v.category : names[0]} onChange={(e) => set('category', e.target.value)} options={names} /></Field>
        <Field label="Account"><Select {...bind('account_id')} options={accounts.map((a) => ({ value: a.id, label: a.name }))} /></Field></div>
      <Check label="Record it automatically on its date" checked={v.auto} onChange={(x) => set('auto', x)} />
      {v.auto && v.next_date < today && <p className="rounded-lg bg-warn-soft px-3 py-2 text-warn">The next date has passed, so payments due since then are recorded as soon as you save.</p>}
      {edit && isLoan && <p className="text-xs text-muted">The amount left is worked out as if the loan always had these terms. If your bank changed the rate partway, add the remaining loan as a new one.</p>}
      <p className="text-xs text-muted">PennyWise only keeps records. It never pays anything for you.</p>
    </Form></Modal>
  )
}

const TONE = { overdue: 'bad', 'due soon': 'warn', upcoming: 'plain', finished: 'good', paused: 'plain' }

export default function Bills() {
  const { money, save, notify } = useApp()
  const bills = useData('bills')?.bills
  const [open, setOpen] = useState(null)
  const [shown, setShown] = useState(null)
  if (!bills) return <Loading />
  const act = (work, message) => save(work, message).catch((e) => notify(e.message, 'bad'))
  return (
    <Page name="Bills and loans" about="Repeating payments, subscriptions, income and EMIs" actions={<Button kind="main" icon={Plus} onClick={() => setOpen({ add: true })}>Add</Button>}>
      {bills.length ? <div className="space-y-3">{bills.map((b) => (
        <section key={b.id} className="card"><div className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:px-5">
          <div className="min-w-48 flex-1"><div className="flex flex-wrap items-center gap-2 font-medium">{b.name}<Badge tone={TONE[b.status]}>{title(b.status)}</Badge>{b.auto && <Badge>Automatic</Badge>}</div>
            <div className="mt-0.5 text-xs text-muted">{b.status === 'finished' ? 'All payments done' : `${title(b.type)} every ${b.frequency}, next ${dayText(b.next_date)}`} · {b.account}{b.payments && ` · ${b.paid_count} of ${b.payments} paid`}</div></div>
          <div className="num text-right text-base font-semibold">{money(b.amount)}</div>
          <div className="flex items-center gap-1">
            {['overdue', 'due soon', 'upcoming'].includes(b.status) && !b.auto && <Button onClick={() => setOpen({ pay: b })}>{b.type === 'income' ? 'Mark received' : 'Mark paid'}</Button>}
            {b.status !== 'finished' && <IconButton icon={b.status === 'paused' ? Play : Pause} label={`${b.status === 'paused' ? 'Resume' : 'Pause'} ${b.name}`} onClick={() => act(post(`bills/${b.id}/active`, { active: b.status === 'paused' }))} />}
            <IconButton icon={Pencil} label={`Edit ${b.name}`} onClick={() => setOpen({ edit: b })} />
            <IconButton icon={Trash2} label={`Delete ${b.name}`} onClick={() => setOpen({ remove: b })} />
            <button type="button" className="btn-icon" aria-expanded={shown === b.id} aria-label={`Details of ${b.name}`} onClick={() => setShown(shown === b.id ? null : b.id)}><ChevronDown size={17} className={shown === b.id ? 'rotate-180' : ''} /></button></div></div>
          {shown === b.id && <div className="grid gap-5 border-t border-line p-5 sm:grid-cols-2">
            {b.principal && <dl className="space-y-1.5">{[['Loan', money(b.principal)], ['Interest rate', `${b.rate}% a year`], ['Left to repay', money(b.loan_left)], ['Total interest', money(b.total_interest)]].map(([k, x]) => <div key={k} className="flex justify-between"><dt className="text-muted">{k}</dt><dd className="num font-medium">{x}</dd></div>)}</dl>}
            <div><h2 className="mb-2">Payment history</h2>{b.history.length ? <ul className="space-y-1.5">{b.history.map((h) => <li key={h.id} className="flex justify-between"><span className="text-muted">{dayText(h.date)}</span><span className="num">{money(h.amount)}</span></li>)}</ul> : <p className="text-muted">No payments yet.</p>}</div></div>}
        </section>))}</div>
        : <Card><Empty icon={CalendarClock} text="Add rent, electricity, subscriptions, salary or an EMI, and see what is due."><Button onClick={() => setOpen({ add: true })}>Add the first one</Button></Empty></Card>}
      {open?.add && <BillForm onClose={() => setOpen(null)} />}
      {open?.edit && <BillForm edit={open.edit} onClose={() => setOpen(null)} />}
      {open?.pay && <Pay bill={open.pay} onClose={() => setOpen(null)} />}
      {open?.remove && <Confirm name="Delete recurring payment" text={`Delete ${open.remove.name}? Payments already recorded stay in your transactions.`} onClose={() => setOpen(null)} onConfirm={() => save(del(`bills/${open.remove.id}`), 'Deleted.')} />}
    </Page>
  )
}

function Pay({ bill, onClose }) {
  const { today, save, money } = useApp()
  const { values, bind } = useForm({ date: today })
  return (
    <Modal name={bill.name} onClose={onClose}><Form submit="Save" onCancel={onClose} onSubmit={async () => { await save(post(`bills/${bill.id}/pay`, values), 'Payment recorded.'); onClose() }}>
      <p>Record {money(bill.amount)} {bill.type === 'income' ? 'into' : 'from'} {bill.account}. PennyWise only records it; no money moves.</p>
      <Field label="Date"><Input type="date" max={today} required {...bind('date')} /></Field></Form></Modal>
  )
}
