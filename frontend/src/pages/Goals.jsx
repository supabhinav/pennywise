import { useState } from 'react'
import { Pencil, Plus, Target, Trash2 } from 'lucide-react'
import { del, post, put } from '../api'
import { Badge, Button, Card, Confirm, dayText, Empty, Field, Form, IconButton, Input, Loading, Meter, Modal, Money, Page, Tabs, useApp, useData, useForm } from '../ui'

function GoalForm({ edit, onClose }) {
  const { save, today } = useApp()
  const { values: v, bind } = useForm({ name: '', target: '', deadline: '', ...edit })
  const submit = async () => {
    const body = { name: v.name, target: v.target, deadline: v.deadline || null }
    await save(edit ? put(`goals/${edit.id}`, body) : post('goals', body), edit ? 'Goal saved.' : 'Goal added.')
    onClose()
  }
  return (
    <Modal name={edit ? `Edit ${edit.name}` : 'Add savings goal'} onClose={onClose}><Form onCancel={onClose} onSubmit={submit}>
      <Field label="Name"><Input {...bind('name')} required maxLength={40} autoFocus placeholder="Emergency fund, new phone…" /></Field>
      <div className="grid grid-cols-2 gap-4"><Field label="Target"><Money {...bind('target')} required /></Field><Field label="Deadline" hint="Optional"><Input type="date" min={edit ? undefined : today} {...bind('deadline')} /></Field></div>
    </Form></Modal>
  )
}

function Move({ goal, onClose }) {
  const { save, money } = useApp()
  const [way, setWay] = useState('add')
  const { values, bind } = useForm({ amount: '' })
  return (
    <Modal name={goal.name} onClose={onClose}><Form onCancel={onClose} onSubmit={async () => { await save(post(`goals/${goal.id}/add`, { amount: way === 'add' ? values.amount : `-${values.amount}` }), 'Goal updated.'); onClose() }}>
      <Tabs label="Action" value={way} onChange={setWay} options={[['add', 'Add money'], ['take', 'Take money out']]} />
      <Field label="Amount" hint={`Saved so far: ${money(goal.saved)}. This only marks money for the goal; account balances do not change.`}><Money {...bind('amount')} required autoFocus /></Field>
    </Form></Modal>
  )
}

export default function Goals() {
  const { money, save } = useApp()
  const goals = useData('goals')?.goals
  const [open, setOpen] = useState(null)
  if (!goals) return <Loading />
  return (
    <Page name="Savings goals" actions={<Button kind="main" icon={Plus} onClick={() => setOpen({ add: true })}>Add goal</Button>}>
      {goals.length ? <div className="grid gap-4 md:grid-cols-2">{goals.map((g) => (
        <Card key={g.id}><div className="flex items-start justify-between gap-2"><div className="min-w-0"><div className="truncate font-medium">{g.name}</div><div className="text-xs text-muted">{g.deadline ? `By ${dayText(g.deadline)}` : 'No deadline'}</div></div>
          <div className="flex items-center">{g.done ? <Badge tone="good">Reached</Badge> : g.late && <Badge tone="warn">Past deadline</Badge>}<IconButton icon={Pencil} label={`Edit ${g.name}`} onClick={() => setOpen({ edit: g })} /><IconButton icon={Trash2} label={`Delete ${g.name}`} onClick={() => setOpen({ remove: g })} /></div></div>
          <div className="num mt-3 text-2xl font-semibold tracking-tight">{money(g.saved)} <span className="text-sm font-normal text-muted">of {money(g.target)}</span></div>
          <div className="my-3"><Meter plain percent={g.percent} label={g.name} /></div>
          <div className="flex items-center justify-between gap-3"><span className="text-xs text-muted">{g.percent}%{!g.done && ` · ${money(g.remaining)} to go`}{g.monthly_needed && !g.late && ` · ${money(g.monthly_needed)} a month`}</span><Button onClick={() => setOpen({ move: g })}>Update</Button></div></Card>))}</div>
        : <Card><Empty icon={Target} text="Pick something to save for, and track how close you are."><Button onClick={() => setOpen({ add: true })}>Add goal</Button></Empty></Card>}
      {open?.add && <GoalForm onClose={() => setOpen(null)} />}{open?.edit && <GoalForm edit={open.edit} onClose={() => setOpen(null)} />}{open?.move && <Move goal={open.move} onClose={() => setOpen(null)} />}
      {open?.remove && <Confirm name="Delete goal" text={`Delete ${open.remove.name} and its progress? This cannot be undone.`} onClose={() => setOpen(null)} onConfirm={() => save(del(`goals/${open.remove.id}`), 'Deleted.')} />}
    </Page>
  )
}
