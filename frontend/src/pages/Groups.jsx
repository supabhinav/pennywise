import { useState } from 'react'
import { Plus, Trash2, UserPlus, Users } from 'lucide-react'
import { del, post } from '../api'
import { Badge, Button, Card, Confirm, dayText, Empty, Field, Form, IconButton, Input, Loading, Modal, Money, Page, Select, Tabs, useApp, useData, useForm } from '../ui'

function NewGroup({ onClose }) {
  const { save } = useApp()
  const { values: v, bind } = useForm({ name: '', members: '' })
  const submit = async () => { await save(post('groups', { name: v.name, members: v.members.split(',').map((m) => m.trim()).filter(Boolean) }), 'Group created.'); onClose() }
  return <Modal name="New group" onClose={onClose}><Form onSubmit={submit} onCancel={onClose} submit="Create group">
    <Field label="Group name"><Input {...bind('name')} required maxLength={40} autoFocus placeholder="Goa trip, flat 302…" /></Field>
    <Field label="Friends" hint="Names with commas between them. They do not need an account."><Input {...bind('members')} placeholder="Ravi, Mina" /></Field></Form></Modal>
}

function Join({ onClose }) {
  const { save } = useApp()
  const { values: v, bind } = useForm({ code: '', member: '' })
  const [found, setFound] = useState(null)
  const submit = async () => {
    if (!found) return setFound(await post('groups/preview', { code: v.code }))
    await save(post('groups/join', { code: v.code, member_id: +v.member || null }), `You joined ${found.name}.`); onClose()
  }
  return <Modal name="Join a group" onClose={onClose}><Form onSubmit={submit} onCancel={onClose} submit={found ? 'Join' : 'Next'}>
    {!found ? <Field label="Group code" hint="Someone in the group can give you this"><Input {...bind('code')} required autoFocus autoComplete="off" /></Field>
      : <><p>You are joining <b>{found.name}</b>. People in it will see your name and the expenses you add there, and nothing else.</p>
        <Field label="Which one are you?"><Select {...bind('member')} options={[{ value: '', label: 'Not in the list, add me' }, ...found.free.map((m) => ({ value: m.id, label: m.name }))]} /></Field></>}</Form></Modal>
}

function Expense({ group, onClose }) {
  const { today, save } = useApp()
  const { values: v, bind } = useForm({ payer: group.me, amount: '', note: '', date: today })
  const [mode, setMode] = useState('equal')
  const [chosen, setChosen] = useState(() => group.members.map((m) => m.id))
  const [parts, setParts] = useState({})
  const submit = async () => {
    if (mode === 'equal' && !chosen.length) throw new Error('Choose at least one person.')
    await save(post(`groups/${group.id}/entries`, { payer_id: +v.payer, amount: v.amount, note: v.note, date: v.date, split: mode === 'equal' ? chosen : Object.fromEntries(Object.entries(parts).filter(([, a]) => +a)) }), 'Expense added.'); onClose()
  }
  return <Modal name="Add shared expense" onClose={onClose}><Form onSubmit={submit} onCancel={onClose}>
    <div className="grid grid-cols-2 gap-4"><Field label="What for" className="col-span-2"><Input {...bind('note')} required maxLength={100} autoFocus /></Field><Field label="Amount"><Money {...bind('amount')} required /></Field><Field label="Date"><Input type="date" max={today} {...bind('date')} required /></Field>
      <Field label="Paid by" className="col-span-2"><Select {...bind('payer')} options={group.members.map((m) => ({ value: m.id, label: m.name }))} /></Field></div>
    <Tabs label="Split" value={mode} onChange={setMode} options={[['equal', 'Split equally'], ['exact', 'Exact amounts']]} />
    <ul className="space-y-2">{group.members.map((m) => <li key={m.id} className="flex h-10 items-center justify-between gap-4">{mode === 'equal'
      ? <label className="flex items-center gap-2.5"><input type="checkbox" className="h-4 w-4" checked={chosen.includes(m.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, m.id] : chosen.filter((x) => x !== m.id))} />{m.name}</label>
      : <><span>{m.name}</span><span className="w-36"><Money min="0" aria-label={`Share of ${m.name}`} value={parts[m.id] || ''} onChange={(e) => setParts({ ...parts, [m.id]: e.target.value })} /></span></>}</li>)}</ul>
    <p className="text-xs text-muted">Group expenses stay in the group. Add your own share to Transactions if you want it in your reports.</p></Form></Modal>
}

function AddPerson({ group, onClose }) {
  const { save } = useApp()
  const { values, bind } = useForm({ name: '' })
  return <Modal name="Add a person" onClose={onClose}><Form onCancel={onClose} onSubmit={async () => { await save(post(`groups/${group.id}/members`, values), 'Added.'); onClose() }}><Field label="Name"><Input {...bind('name')} required maxLength={40} autoFocus /></Field></Form></Modal>
}

function Group({ group: g }) {
  const { money, save, notify } = useApp()
  const [open, setOpen] = useState(null)
  const close = () => setOpen(null)
  return (
    <Card name={g.name} action={<div className="flex flex-wrap justify-end gap-2"><Button icon={UserPlus} onClick={() => setOpen({ person: true })}>Add person</Button><Button kind="main" icon={Plus} onClick={() => setOpen({ expense: true })}>Add expense</Button></div>}>
      <p className={`mb-4 ${g.my_balance < 0 ? 'text-bad' : g.my_balance > 0 ? 'text-good' : 'text-muted'}`}>{g.my_balance < 0 ? `You owe ${money(-g.my_balance)}` : g.my_balance > 0 ? `You are owed ${money(g.my_balance)}` : 'You are settled up'}</p>
      <div className="grid gap-6 lg:grid-cols-2">
        <div><h2 className="mb-2">People</h2><ul className="space-y-2">{g.members.map((m) => <li key={m.id} className="flex justify-between gap-3"><span>{m.name} {m.id === g.me ? <Badge>You</Badge> : m.joined && <Badge tone="good">Joined</Badge>}</span><span className="num">{m.balance > 0 ? '+' : m.balance < 0 ? '−' : ''}{money(Math.abs(m.balance))}</span></li>)}</ul>
          <p className="mt-4 text-xs text-muted">Friends with a PennyWise login here can join with code <b className="num select-all text-ink">{g.code}</b></p>
          {g.settle_up.length > 0 && <><h2 className="mb-2 mt-5">Settle up</h2><ul className="space-y-2">{g.settle_up.map((p) => <li key={`${p.from_id}-${p.to_id}`} className="flex items-center justify-between gap-3"><span>{p.from} pays {p.to} <b className="num">{money(p.amount)}</b></span><Button onClick={() => setOpen({ settle: p })}>Mark paid</Button></li>)}</ul></>}</div>
        <div><h2 className="mb-2">Expenses</h2>{g.entries.length ? <ul className="max-h-80 divide-y divide-line overflow-auto">{g.entries.map((e) => <li key={e.id} className="flex items-center gap-3 py-2"><div className="min-w-0 flex-1"><div className="truncate font-medium">{e.note}</div><div className="text-xs text-muted">{e.payer} paid · {dayText(e.date)}</div></div><span className="num">{money(e.amount)}</span>{e.can_delete && <IconButton icon={Trash2} label={`Delete ${e.note}`} onClick={() => setOpen({ entry: e })} />}</li>)}</ul> : <p className="text-muted">No expenses yet.</p>}</div>
      </div>
      <div className="mt-5 border-t border-line pt-3"><button type="button" className="text-xs font-medium text-muted hover:text-bad" onClick={() => setOpen({ end: true })}>{g.owner ? 'Delete group' : 'Leave group'}</button></div>
      {open?.person && <AddPerson group={g} onClose={close} />}{open?.expense && <Expense group={g} onClose={close} />}
      {open?.settle && <Confirm name="Mark as paid" submit="Mark paid" text={`Record that ${open.settle.from} paid ${open.settle.to} ${money(open.settle.amount)}? No money is sent.`} onClose={close} onConfirm={() => save(post(`groups/${g.id}/settle`, { from_id: open.settle.from_id, to_id: open.settle.to_id, amount: open.settle.amount }), 'Recorded.')} />}
      {open?.entry && <Confirm name="Delete entry" text={`Delete ${open.entry.note}, ${money(open.entry.amount)}? Everyone's balance changes.`} onClose={close} onConfirm={() => save(del(`groups/${g.id}/entries/${open.entry.id}`), 'Deleted.')} />}
      {open?.end && <Confirm name={g.owner ? 'Delete group' : 'Leave group'} submit={g.owner ? 'Delete for everyone' : 'Leave'} text={g.owner ? `Delete ${g.name} and all its expenses for everyone? This cannot be undone.` : `Leave ${g.name}? Your name and expenses stay in the group.`} onClose={close} onConfirm={() => save(g.owner ? del(`groups/${g.id}`) : post(`groups/${g.id}/leave`), 'Done.')} />}
    </Card>
  )
}

export default function Groups() {
  const groups = useData('groups')?.groups
  const [open, setOpen] = useState('')
  if (!groups) return <Loading />
  return (
    <Page name="Groups" about="Split expenses with friends" actions={<><Button onClick={() => setOpen('join')}>Join with a code</Button><Button kind="main" icon={Plus} onClick={() => setOpen('new')}>New group</Button></>}>
      {groups.length ? groups.map((g) => <Group key={g.id} group={g} />) : <Card><Empty icon={Users} text="Create a group for a trip or a shared flat, and see who owes whom." /></Card>}
      {open === 'new' && <NewGroup onClose={() => setOpen('')} />}{open === 'join' && <Join onClose={() => setOpen('')} />}
    </Page>
  )
}
