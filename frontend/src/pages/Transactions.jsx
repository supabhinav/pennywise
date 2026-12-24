import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Download, Paperclip, Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { del, download, get, post, put, query } from '../api'
import { Button, Card, CategoryIcon, Confirm, dayText, Empty, Field, Form, IconButton, Input, Loading, Modal, Money, Page, Select, Tabs, title, useApp, useData, useForm } from '../ui'

export const iconsOf = (categories, type) => Object.fromEntries((categories?.[type] || []).map((c) => [c.name, c]))

export function Row({ t, icons, children }) {
  const { money } = useApp()
  const income = t.type === 'income'
  return (
    <tr className="border-t border-line first:border-0">
      <td className="cell w-full max-w-0"><div className="flex items-center gap-3"><CategoryIcon category={icons[t.category]} />
        <div className="min-w-0"><div className="break-words font-medium sm:truncate">{t.note || title(t.category)}</div>
          <div className="text-xs text-muted sm:truncate">{dayText(t.date)} · {title(t.category)} · {t.account}{children && ` · ${t.method === 'upi' ? 'UPI' : title(t.method)}`}{t.original && ` · ${t.original}`}</div></div></div></td>
      <td className={`cell num whitespace-nowrap pl-0 text-right font-medium ${income ? 'text-good' : ''}`}>{income ? '+' : '−'}{money(t.amount)}</td>
      {children && <td className="cell pl-0 text-right sm:whitespace-nowrap">{children}</td>}
    </tr>
  )
}

/** Add or edit one record. `start` pre-fills it, for example from a receipt. */
export function TransactionForm({ edit, start, onClose }) {
  const { me, session, today, save } = useApp()
  const accounts = useData('accounts')?.accounts.filter((a) => !a.archived || a.id === edit?.account_id)
  const categories = useData('categories')
  const { values: v, bind, set } = useForm({
    type: 'expense', amount: '', category: '', note: '', date: today, account_id: '', method: '', gst: '', currency: me.currency, rate: '', ...start, ...edit })
  const [more, setMore] = useState(Boolean(edit?.gst))
  const touched = useRef(Boolean(edit || start?.category))
  useEffect(() => {  // suggest a category while typing, until the user picks one
    if (touched.current || !v.note.trim()) return
    const timer = setTimeout(() => get('suggest' + query({ note: v.note, type: v.type })).then((s) => { if (!touched.current && s.category) set('category', s.category) }).catch(() => {}), 300)
    return () => clearTimeout(timer)
  }, [v.note, v.type, set])
  if (!accounts || !categories) return null
  const names = categories[v.type].map((c) => c.name)
  const category = names.includes(v.category) ? v.category : 'other'
  const foreign = v.currency !== me.currency
  const submit = async () => {
    const body = { amount: v.amount, category: names.includes(category) ? category : names[0], note: v.note, date: v.date,
      account_id: +v.account_id || accounts[0].id, method: v.method || null, gst: v.gst || 0 }
    if (edit) await save(put(`transactions/${edit.id}`, body), 'Saved.')
    else await save(post('transactions', { ...body, type: v.type, currency: v.currency, rate: foreign ? v.rate : null, receipt_id: start?.receipt_id }), 'Saved.')
    onClose(true)
  }
  return (
    <Modal name={edit ? 'Edit transaction' : 'Add transaction'} onClose={() => onClose(false)}>
      <Form onSubmit={submit} onCancel={() => onClose(false)}>
        {!edit && <Tabs label="Type" value={v.type} onChange={(t) => { set('type', t); touched.current = false; set('category', '') }} options={[['expense', 'Expense'], ['income', 'Income']]} />}
        <div className="grid grid-cols-2 gap-4">
          <Field label={`Amount (${v.currency})`}><Money {...bind('amount')} required autoFocus /></Field>
          <Field label="Date"><Input type="date" max={today} {...bind('date')} required /></Field>
          <Field label="Description" className="col-span-2"><Input {...bind('note')} maxLength={200} placeholder="Lunch, Uber, rent…" /></Field>
          <Field label="Category"><Select value={category} onChange={(e) => { touched.current = true; set('category', e.target.value) }} options={categories[v.type].map((c) => ({ value: c.name, label: `${c.icon} ${title(c.name)}` }))} /></Field>
          <Field label="Account"><Select {...bind('account_id')} options={accounts.map((a) => ({ value: a.id, label: a.name }))} /></Field>
        </div>
        <button type="button" className="link" aria-expanded={more} onClick={() => setMore(!more)}>{more ? 'Fewer details' : 'More details'}</button>
        {more && <div className="grid grid-cols-2 gap-4">
          <Field label="Payment method"><Select {...bind('method')} options={[...(edit ? [] : [{ value: '', label: 'Automatic' }]), ...session.methods.map((m) => ({ value: m, label: m === 'upi' ? 'UPI' : title(m) }))]} /></Field>
          <Field label="GST included" hint={`In ${me.currency}`}><Money min="0" {...bind('gst')} /></Field>
          {!edit && <Field label="Currency"><Select {...bind('currency')} options={Object.keys(session.currencies)} /></Field>}
          {!edit && foreign && <Field label={`${me.currency} for 1 ${v.currency}`}><Money step="any" min="0" {...bind('rate')} required /></Field>}
        </div>}
      </Form>
    </Modal>
  )
}

const PER_PAGE = 50
const CLEAR = { search: '', type: '', category: '', account_id: '', method: '', start: '', end: '', min_amount: '', max_amount: '', order: 'newest' }

export default function Transactions() {
  const { money, save, session, notify } = useApp()
  const categories = useData('categories')
  const accounts = useData('accounts')?.accounts
  const { values: f, set, setValues } = useForm(CLEAR)
  const [offset, setOffset] = useState(0)
  const [open, setOpen] = useState(null)
  const [more, setMore] = useState(false)
  const data = useData('transactions' + query({ ...f, limit: PER_PAGE, offset }))
  const pick = (name) => ({ value: f[name], onChange: (e) => { set(name, e.target.value); setOffset(0) } })
  if (!data || !categories || !accounts) return <Loading />
  const names = [...new Set([...categories.expense, ...categories.income].map((c) => c.name))]
  const filtered = Object.keys(CLEAR).some((k) => f[k] !== CLEAR[k])
  return (
    <Page name="Transactions" about="Everything you earned and spent" actions={<>
      <Button icon={Download} onClick={() => download('export/csv' + query({ start: '2000-01-01' })).catch((e) => notify(e.message, 'bad'))}>Export all</Button>
      <Button kind="main" icon={Plus} onClick={() => setOpen({ add: true })}>Add transaction</Button></>}>
      <Card>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <div className="relative col-span-2"><Search size={16} aria-hidden className="absolute left-3 top-3 text-muted" /><input className="input pl-9" type="search" aria-label="Search descriptions" placeholder="Search descriptions" {...pick('search')} /></div>
          <Select aria-label="Type" {...pick('type')} options={[{ value: '', label: 'All types' }, 'expense', 'income']} />
          <Select aria-label="Category" {...pick('category')} options={[{ value: '', label: 'All categories' }, ...names]} />
          <Button className="col-span-2 lg:col-span-1" aria-expanded={more} onClick={() => setMore(!more)}>{more ? 'Fewer filters' : 'More filters'}</Button>
        </div>
        {more && <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Field label="From"><Input type="date" {...pick('start')} /></Field><Field label="To"><Input type="date" {...pick('end')} /></Field>
          <Field label="Lowest amount"><Money {...pick('min_amount')} /></Field><Field label="Highest amount"><Money {...pick('max_amount')} /></Field>
          <Field label="Account"><Select {...pick('account_id')} options={[{ value: '', label: 'All accounts' }, ...accounts.map((a) => ({ value: a.id, label: a.name }))]} /></Field>
          <Field label="Payment method"><Select {...pick('method')} options={[{ value: '', label: 'All methods' }, ...session.methods]} /></Field>
          <Field label="Order"><Select {...pick('order')} options={[{ value: 'newest', label: 'Newest first' }, { value: 'largest', label: 'Largest first' }]} /></Field>
        </div>}
        {filtered && <button type="button" className="link mt-3" onClick={() => { setValues(CLEAR); setOffset(0) }}>Clear filters</button>}
      </Card>
      <Card flush>
        <div className="flex flex-wrap justify-between gap-2 border-b border-line px-5 py-3 text-muted"><span>{data.count} transaction{data.count === 1 ? '' : 's'}</span>
          <span className="num">Income {money(data.total_income)} · Expenses {money(data.total_expense)}</span></div>
        {data.count ? <table className="w-full"><tbody>{data.transactions.map((t) => (
          <Row key={t.id} t={t} icons={iconsOf(categories, t.type)}>
            {t.receipt_id && <a className="btn-icon" aria-label="Open receipt" title="Open receipt" href={`/api/receipts/${t.receipt_id}`} target="_blank" rel="noreferrer"><Paperclip size={17} /></a>}
            <IconButton icon={Pencil} label={`Edit ${t.note || t.category}`} onClick={() => setOpen({ edit: t })} />
            <IconButton icon={Trash2} label={`Delete ${t.note || t.category}`} onClick={() => setOpen({ remove: t })} />
          </Row>))}</tbody></table> : <Empty icon={Search} text={filtered ? 'Nothing matches these filters.' : 'No transactions yet.'} />}
        {data.count > PER_PAGE && <div className="flex items-center justify-between border-t border-line px-5 pt-3 text-muted">
          <span>{offset + 1} to {Math.min(offset + PER_PAGE, data.count)} of {data.count}</span>
          <span className="flex gap-2"><Button icon={ChevronLeft} disabled={!offset} onClick={() => setOffset(offset - PER_PAGE)}>Previous</Button>
            <Button disabled={offset + PER_PAGE >= data.count} onClick={() => setOffset(offset + PER_PAGE)}>Next<ChevronRight size={16} /></Button></span></div>}
      </Card>
      {open?.add && <TransactionForm onClose={() => setOpen(null)} />}
      {open?.edit && <TransactionForm edit={open.edit} onClose={() => setOpen(null)} />}
      {open?.remove && <Confirm name="Delete transaction" onClose={() => setOpen(null)} text={`Delete ${open.remove.note || open.remove.category}, ${money(open.remove.amount)}, from ${dayText(open.remove.date)}? This cannot be undone.`}
        onConfirm={() => save(del(`transactions/${open.remove.id}`), 'Deleted.')} />}
    </Page>
  )
}
