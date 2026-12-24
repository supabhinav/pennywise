import { useState } from 'react'
import { ArrowLeftRight, Banknote, CreditCard, Landmark, Pencil, PiggyBank, Plus, Trash2 } from 'lucide-react'
import { del, post, put } from '../api'
import { Badge, Button, Card, Check, Confirm, dayText, Empty, Field, Form, IconButton, Input, Loading, Meter, Modal, Money, Page, Select, title, useApp, useData, useForm } from '../ui'

const ICONS = { cash: Banknote, bank: Landmark, savings: PiggyBank, 'credit card': CreditCard }

function AccountForm({ edit, onClose }) {
  const { session, save } = useApp()
  const { values: v, bind, set } = useForm({ name: '', kind: 'bank', opening: '', credit_limit: '', due_day: '', archived: false, ...edit })
  const card = v.kind === 'credit card'
  const submit = async () => {
    const body = { name: v.name, kind: v.kind, opening: v.opening || 0, credit_limit: v.credit_limit || null, due_day: v.due_day || null }
    await save(edit ? put(`accounts/${edit.id}`, { ...body, archived: v.archived }) : post('accounts', body), 'Saved.')
    onClose()
  }
  return (
    <Modal name={edit ? 'Edit account' : 'Add account'} onClose={onClose}><Form onSubmit={submit} onCancel={onClose}>
      <Field label="Name"><Input {...bind('name')} required maxLength={40} autoFocus /></Field>
      <Field label="Type"><Select {...bind('kind')} options={session.account_kinds} /></Field>
      <Field label="Starting balance" hint={card ? 'What you owed when you started, as a negative amount, like -2500' : 'The balance before your first record here'}><Money min={undefined} {...bind('opening')} /></Field>
      {card && <div className="grid grid-cols-2 gap-4"><Field label="Credit limit"><Money {...bind('credit_limit')} /></Field>
        <Field label="Bill due day" hint="1 to 31"><Input type="number" min="1" max="31" {...bind('due_day')} /></Field></div>}
      {edit && <Check label="Closed account (keeps its history)" checked={v.archived} onChange={(x) => set('archived', x)} />}
    </Form></Modal>
  )
}

function TransferForm({ accounts, onClose }) {
  const { today, save } = useApp()
  const { values: v, bind } = useForm({ from_id: accounts[0].id, to_id: accounts[1].id, amount: '', date: today, note: '' })
  const options = accounts.map((a) => ({ value: a.id, label: a.name }))
  const submit = async () => { await save(post('transfers', { ...v, from_id: +v.from_id, to_id: +v.to_id }), 'Transfer saved.'); onClose() }
  return (
    <Modal name="Transfer between accounts" onClose={onClose}><Form onSubmit={submit} onCancel={onClose} submit="Save transfer">
      <p className="text-muted">This records a move you made. It does not send any money.</p>
      <div className="grid grid-cols-2 gap-4">
        <Field label="From"><Select {...bind('from_id')} options={options} /></Field><Field label="To"><Select {...bind('to_id')} options={options} /></Field>
        <Field label="Amount"><Money {...bind('amount')} required /></Field><Field label="Date"><Input type="date" max={today} {...bind('date')} required /></Field>
        <Field label="Note" className="col-span-2"><Input {...bind('note')} maxLength={200} /></Field></div>
    </Form></Modal>
  )
}

export default function Accounts() {
  const { money, save } = useApp()
  const data = useData('accounts')
  const transfers = useData('transfers')?.transfers
  const [open, setOpen] = useState(null)
  if (!data || !transfers) return <Loading />
  const usable = data.accounts.filter((a) => !a.archived)
  return (
    <Page name="Accounts" about={`Total balance ${money(data.total_balance)}`} actions={<>
      <Button icon={ArrowLeftRight} disabled={usable.length < 2} onClick={() => setOpen({ transfer: true })}>Transfer</Button>
      <Button kind="main" icon={Plus} onClick={() => setOpen({ add: true })}>Add account</Button></>}>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {data.accounts.map((a) => { const Icon = ICONS[a.kind]; const used = a.credit_limit ? Math.max(0, Math.round((-100 * a.balance) / a.credit_limit)) : null; return (
          <Card key={a.id} className={a.archived ? 'opacity-70' : ''}>
            <div className="flex items-start gap-3"><span className="flex h-10 w-10 items-center justify-center rounded-lg bg-accent-soft text-accent-ink"><Icon size={19} aria-hidden /></span>
              <div className="min-w-0 flex-1"><div className="truncate font-medium">{a.name}</div><div className="text-xs text-muted">{title(a.kind)} {a.archived && <Badge>Closed</Badge>}</div></div>
              <IconButton icon={Pencil} label={`Edit ${a.name}`} onClick={() => setOpen({ edit: a })} /><IconButton icon={Trash2} label={`Delete ${a.name}`} onClick={() => setOpen({ remove: a })} /></div>
            <div className={`num mt-4 text-2xl font-semibold tracking-tight ${a.balance < 0 ? 'text-bad' : ''}`}>{money(a.balance)}</div>
            {used !== null && <div className="mt-3"><Meter percent={used} label="Credit used" /><div className="mt-1.5 text-xs text-muted">{used}% of {money(a.credit_limit)} used{a.due_day && ` · due on day ${a.due_day}`}</div></div>}
          </Card>) })}
      </div>
      <Card name="Transfers" flush>{transfers.length ? <table className="w-full"><tbody>{transfers.map((t) => (
        <tr key={t.id} className="border-t border-line"><td className="cell"><div className="font-medium">{t.from} → {t.to}</div><div className="text-xs text-muted">{dayText(t.date)}{t.note && ` · ${t.note}`}</div></td>
          <td className="cell num text-right font-medium">{money(t.amount)}</td><td className="cell w-12 pl-0"><IconButton icon={Trash2} label="Delete transfer" onClick={() => setOpen({ undo: t })} /></td></tr>))}</tbody></table>
        : <Empty icon={ArrowLeftRight} text="Moves between your own accounts appear here. They do not count as income or spending." />}</Card>
      {open?.add && <AccountForm onClose={() => setOpen(null)} />}{open?.edit && <AccountForm edit={open.edit} onClose={() => setOpen(null)} />}
      {open?.transfer && <TransferForm accounts={usable} onClose={() => setOpen(null)} />}
      {open?.remove && <Confirm name="Delete account" text={`Delete ${open.remove.name}? Only an account without records can be deleted.`} onClose={() => setOpen(null)} onConfirm={() => save(del(`accounts/${open.remove.id}`), 'Deleted.')} />}
      {open?.undo && <Confirm name="Delete transfer" text={`Delete this transfer of ${money(open.undo.amount)}? Both balances will change back.`} onClose={() => setOpen(null)} onConfirm={() => save(del(`transfers/${open.undo.id}`), 'Deleted.')} />}
    </Page>
  )
}
