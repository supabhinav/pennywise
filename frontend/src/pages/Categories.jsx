import { useState } from 'react'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { del, post, put } from '../api'
import { Button, Card, CategoryIcon, Confirm, Field, Form, IconButton, Input, Loading, Modal, Page, Tabs, title, useApp, useData, useForm } from '../ui'

const COLORS = ['#e8590c', '#f08c00', '#2f9e44', '#0c8599', '#1971c2', '#3b5bdb', '#6741d9', '#9c36b5', '#c2255c', '#e03131', '#868e96']
const ICONS = ['🍽️', '🛒', '🚕', '🏠', '💡', '🛍️', '💊', '🎬', '📚', '✈️', '🐶', '👶', '💇', '🏋️', '☕', '🎮', '🔧', '🙏', '💼', '🏪', '🎁', '🏦', '📈', '🏷️']

function CategoryForm({ edit, type: first, onClose }) {
  const { save } = useApp()
  const { values: v, bind, set } = useForm({ type: first, name: '', icon: '🏷️', color: COLORS[4], ...edit })
  const submit = async () => {
    const { type, name, icon, color } = v
    await save(edit ? put(`categories/${edit.id}`, { name, icon, color }) : post('categories', { type, name, icon, color }), 'Saved.')
    onClose()
  }
  const pick = (on) => `flex h-9 w-9 items-center justify-center rounded-lg ${on ? 'ring-2 ring-[var(--series-1)]' : 'hover:bg-sunken'}`
  return (
    <Modal name={edit ? 'Edit category' : 'Add category'} onClose={onClose}><Form onSubmit={submit} onCancel={onClose}>
      {!edit && <Tabs label="Type" value={v.type} onChange={(t) => set('type', t)} options={[['expense', 'Expense'], ['income', 'Income']]} />}
      <Field label="Name" hint={edit ? 'Renaming also updates your old records' : ''}><Input {...bind('name')} required maxLength={24} autoFocus /></Field>
      <div role="group" aria-label="Icon"><div className="mb-1.5 text-[13px] font-medium">Icon</div><div className="flex flex-wrap gap-1">{[...new Set([v.icon, ...ICONS])].map((i) => <button key={i} type="button" aria-pressed={v.icon === i} className={pick(v.icon === i)} onClick={() => set('icon', i)}>{i}</button>)}</div></div>
      <div role="group" aria-label="Color"><div className="mb-1.5 text-[13px] font-medium">Color</div><div className="flex flex-wrap gap-1">{COLORS.map((c) => <button key={c} type="button" aria-label={c} aria-pressed={v.color === c} className={pick(v.color === c)} onClick={() => set('color', c)}><span className="h-6 w-6 rounded-md" style={{ background: c }} /></button>)}</div></div>
    </Form></Modal>
  )
}

export default function Categories() {
  const { money, save } = useApp()
  const data = useData('categories')
  const month = useData('report')
  const [type, setType] = useState('expense')
  const [open, setOpen] = useState(null)
  if (!data || !month) return <Loading />
  const totals = month[`${type}_by_category`]
  return (
    <Page name="Categories" about="With totals for this month" actions={<Button kind="main" icon={Plus} onClick={() => setOpen({ add: true })}>Add category</Button>}>
      <Tabs label="Type" value={type} onChange={setType} options={[['expense', 'Expenses'], ['income', 'Income']]} />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{data[type].map((c) => (
        <div key={c.id} className="card flex items-center gap-3 p-4"><CategoryIcon category={c} />
          <div className="min-w-0 flex-1"><div className="truncate font-medium">{title(c.name)}</div><div className="num text-xs text-muted">{money(totals[c.name] || 0)}</div></div>
          <IconButton icon={Pencil} label={`Edit ${c.name}`} onClick={() => setOpen({ edit: c })} /><IconButton icon={Trash2} label={`Delete ${c.name}`} onClick={() => setOpen({ remove: c })} /></div>))}</div>
      {open?.add && <CategoryForm type={type} onClose={() => setOpen(null)} />}{open?.edit && <CategoryForm edit={open.edit} onClose={() => setOpen(null)} />}
      {open?.remove && <Confirm name="Delete category" text={`Delete ${open.remove.name}? Its budgets are deleted too. A category that has records cannot be deleted; rename it instead.`} onClose={() => setOpen(null)} onConfirm={() => save(del(`categories/${open.remove.id}`), 'Deleted.')} />}
    </Page>
  )
}
