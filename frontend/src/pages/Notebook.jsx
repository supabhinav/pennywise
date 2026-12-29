import { useEffect, useRef, useState } from 'react'
import { BookOpen, ClipboardList, NotebookPen, PiggyBank, Plus, Save, Trash2 } from 'lucide-react'
import { del, get, post, put } from '../api'
import { Badge, Button, Card, Confirm, Empty, Field, Form, Input, Loading, Meter, Modal, monthText, Page, Tabs, title, useApp, useData, useForm } from '../ui'
import { Review } from './Import'

const KINDS = [['log', 'Expense log'], ['plan', 'Budget plan']]
const STARTERS = {
  log: '# Today\nMilk 60\nAuto to office 120\nLunch 250\n',
  plan: '# Monthly plan\nFood 6000\nGroceries 7000\nTransport 3000\nShopping 4000\n',
}
const HELP = {
  log: 'Write one item per line, like Milk 60 or Rent 12,000. Amounts like 1.2k work. Put + before money you received. Lines starting with # are headings.',
  plan: 'Write one category and its monthly limit per line, like Food 6000. Start the line with the category name so it is matched.',
}

function NewNote({ onClose, onMade }) {
  const { save } = useApp()
  const { values: v, bind, set } = useForm({ title: '', kind: 'log' })
  const submit = async () => {
    const { id } = await save(post('notes', { title: v.title, kind: v.kind, body: STARTERS[v.kind] }), 'Note added.')
    onMade(id); onClose()
  }
  return (
    <Modal name="New note" onClose={onClose}><Form submit="Create" onCancel={onClose} onSubmit={submit}>
      <Field label="Title"><Input {...bind('title')} required maxLength={60} autoFocus placeholder="March expenses, Trip to Goa, Budget for April…" /></Field>
      <Tabs label="Kind of note" value={v.kind} onChange={(k) => set('kind', k)} options={KINDS} />
      <p className="text-xs text-muted">{HELP[v.kind]}</p>
    </Form></Modal>
  )
}

function Lines({ note }) {
  const { money } = useApp()
  if (!note.lines.length) return <p className="text-muted">No line has an amount yet.</p>
  return (
    <ul className="divide-y divide-line">{note.lines.map((l) => (
      <li key={l.line} className="flex items-center justify-between gap-3 py-2">
        <span className="min-w-0 truncate">{l.label}{l.category && <span className="ml-2 text-xs text-muted">{title(l.category)}</span>}</span>
        <span className={`num whitespace-nowrap font-medium ${l.type === 'income' ? 'text-good' : ''}`}>{l.type === 'income' ? '+' : ''}{money(l.amount)}</span>
      </li>))}</ul>
  )
}

function Plan({ note }) {
  const { money } = useApp()
  const { plan } = note
  return (
    <div className="space-y-4">
      {plan.categories.length ? plan.categories.map((c) => (
        <div key={c.category}>
          <div className="mb-1.5 flex items-baseline justify-between gap-2"><span className="font-medium">{title(c.category)}</span>
            <span className="num text-[13px] text-muted">{money(c.spent)} of {money(c.planned)}</span></div>
          <Meter percent={c.percent} label={`${c.category} spent against plan`} />
          <div className="mt-1 flex justify-between text-xs text-muted">
            <span>{c.left >= 0 ? `${money(c.left)} left` : <span className="text-bad">{money(-c.left)} over</span>}</span>
            <span>{c.budget == null ? 'No budget set' : c.budget === c.planned ? 'Budget matches' : `Budget now ${money(c.budget)}`}</span></div>
        </div>)) : <p className="text-muted">No line names a category yet. Try Food 6000.</p>}
      {plan.unmatched.length > 0 && <p className="text-xs text-muted">Not matched to a category: {plan.unmatched.join(', ')}</p>}
    </div>
  )
}

function Editor({ note, onReview, onDelete }) {
  const { money, save, notify, refresh } = useApp()
  const [draft, setDraft] = useState({ title: note.title, kind: note.kind, body: note.body })
  const [shown, setShown] = useState(note)
  const [state, setState] = useState('saved')
  const timer = useRef()
  const latest = useRef(draft)
  latest.current = draft

  const store = async () => {
    clearTimeout(timer.current)
    const body = latest.current
    if (!body.title.trim()) return setState('error')
    setState('saving')
    try {
      await put(`notes/${note.id}`, body)
      setShown(await get(`notes/${note.id}`))
      setState('saved')
      refresh()
    } catch (e) { setState('error'); notify(e.message, 'bad') }
  }
  const change = (part) => {
    setDraft((old) => ({ ...old, ...part })); setState('unsaved')
    clearTimeout(timer.current); timer.current = setTimeout(store, 1200)
  }
  useEffect(() => () => clearTimeout(timer.current), [])

  const makeBudgets = async () => {
    await store()
    const r = await save(post(`notes/${note.id}/budgets`), 'Budgets saved.')
    setShown(await get(`notes/${note.id}`))
    if (r.skipped.length) notify(`Saved ${r.budgets} budgets. Not matched: ${r.skipped.join(', ')}`)
  }
  const review = async () => { await store(); try { onReview(await post(`notes/${note.id}/rows`)) } catch (e) { notify(e.message, 'bad') } }
  const word = { saved: 'Saved', saving: 'Saving…', unsaved: 'Unsaved changes', error: 'Not saved' }

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_22rem]">
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <input className="input h-11 min-w-0 flex-1 text-lg font-semibold" aria-label="Note title" maxLength={60} value={draft.title} onChange={(e) => change({ title: e.target.value })} />
          <Tabs label="Kind of note" value={draft.kind} onChange={(kind) => change({ kind })} options={KINDS} />
        </div>
        <p className="mt-3 text-xs text-muted">{HELP[draft.kind]}</p>
        <textarea aria-label="Note" spellCheck={false} value={draft.body} onChange={(e) => change({ body: e.target.value })}
          className="input mt-3 h-[26rem] resize-y py-3 font-mono leading-7"
          style={{ backgroundImage: 'repeating-linear-gradient(transparent 0 calc(1.75rem - 1px), var(--line) calc(1.75rem - 1px) 1.75rem)', backgroundPositionY: '0.75rem', backgroundAttachment: 'local' }} />
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <span className={`text-xs ${state === 'error' ? 'text-bad' : 'text-muted'}`} role="status">{word[state]}</span>
          <div className="flex flex-wrap gap-2">
            <Button icon={Trash2} onClick={onDelete}>Delete</Button>
            <Button icon={Save} disabled={state === 'saved' || state === 'saving'} onClick={store}>Save</Button>
            {draft.kind === 'log'
              ? <Button kind="main" icon={ClipboardList} onClick={review}>Save as transactions</Button>
              : <Button kind="main" icon={PiggyBank} onClick={makeBudgets}>Make these my budgets</Button>}
          </div>
        </div>
      </Card>
      <Card name={shown.kind === 'plan' ? `Plan vs spent · ${monthText(shown.plan.month, true)}` : 'Totals'}>
        {shown.kind === 'plan'
          ? <><div className="mb-4 flex justify-between"><span className="text-muted">Planned</span><span className="num font-semibold">{money(shown.expense)}</span></div><Plan note={shown} /></>
          : <><dl className="mb-4 grid grid-cols-3 gap-2">{[['Spent', shown.expense], ['Received', shown.income], ['Net', shown.net]].map(([k, x]) => (
              <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className={`num font-semibold ${k === 'Net' && x < 0 ? 'text-bad' : ''}`}>{money(x)}</dd></div>))}</dl><Lines note={shown} /></>}
        {state !== 'saved' && <p className="mt-4 text-xs text-muted">Totals update once the note is saved.</p>}
      </Card>
    </div>
  )
}

export default function Notebook() {
  const { money, save } = useApp()
  const notes = useData('notes')?.notes
  const [picked, setPicked] = useState(null)
  const [open, setOpen] = useState(null)
  const note = notes?.find((n) => n.id === picked) || notes?.[0]
  // Hold on to the first note once shown, so a reorder after saving does not switch notes.
  // A just-made note is not in the list until it reloads, so an unknown id is kept, not replaced.
  useEffect(() => { if (picked == null && note) setPicked(note.id) }, [note, picked])
  if (!notes) return <Loading />
  if (open?.review) return <Page name="Notebook"><Review found={open.review} onDone={() => setOpen(null)} /></Page>
  return (
    <Page name="Notebook" about="Jot down spending and plan budgets like on paper. Nothing counts until you save it."
      actions={<Button kind="main" icon={Plus} onClick={() => setOpen({ add: true })}>New note</Button>}>
      {notes.length ? (
        <div className="grid items-start gap-5 lg:grid-cols-[16rem_minmax(0,1fr)]">
          <nav aria-label="Notes" className="card divide-y divide-line overflow-hidden">{notes.map((n) => (
            <button key={n.id} type="button" aria-current={n.id === note.id ? 'true' : undefined} onClick={() => setPicked(n.id)}
              className={`block w-full px-4 py-3 text-left ${n.id === note.id ? 'bg-accent-soft' : 'hover:bg-sunken'}`}>
              <div className="flex items-center justify-between gap-2"><span className="truncate font-medium">{n.title}</span><Badge tone={n.kind === 'plan' ? 'good' : 'plain'}>{n.kind === 'plan' ? 'Plan' : 'Log'}</Badge></div>
              <div className="num mt-0.5 text-xs text-muted">{n.lines.length} item{n.lines.length === 1 ? '' : 's'} · {money(n.expense)}</div>
            </button>))}</nav>
          <Editor key={note.id} note={note} onReview={(found) => setOpen({ review: found })} onDelete={() => setOpen({ remove: note })} />
        </div>
      ) : (
        <Card><Empty icon={NotebookPen} text="Write down expenses as they happen, or plan next month's budget, one line at a time.">
          <Button icon={BookOpen} onClick={() => setOpen({ add: true })}>Start a note</Button></Empty></Card>
      )}
      {open?.add && <NewNote onClose={() => setOpen(null)} onMade={setPicked} />}
      {open?.remove && <Confirm name="Delete note" text={`Delete ${open.remove.title}? Transactions and budgets you saved from it stay.`} onClose={() => setOpen(null)}
        onConfirm={() => save(del(`notes/${open.remove.id}`), 'Deleted.')} />}
    </Page>
  )
}
