import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, X } from 'lucide-react'
import { get } from './api'

export const App = createContext(null)
export const useApp = () => useContext(App)

/** Load data, and load it again after any change made in the app. */
export function useData(path) {
  const { version, notify } = useApp()
  const [state, setState] = useState({ path: null, data: null })
  useEffect(() => {
    let current = true
    if (path) get(path).then((data) => current && setState({ path, data })).catch((e) => current && notify(e.message, 'bad'))
    return () => { current = false }
  }, [path, version, notify])
  return state.data
}

export function useForm(initial) {
  const [values, setValues] = useState(initial)
  const set = useCallback((name, value) => setValues((old) => ({ ...old, [name]: value })), [])
  const bind = (name) => ({ value: values[name] ?? '', onChange: (e) => set(name, e.target.value) })
  return { values, set, bind, setValues }
}

export const title = (text) => (text ? text[0].toUpperCase() + text.slice(1) : '')
export const dayText = (iso) =>
  new Date(iso + 'T00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
export const monthText = (key, long) =>
  new Date(key + '-01T00:00').toLocaleDateString('en-IN', { month: long ? 'long' : 'short', year: long ? 'numeric' : '2-digit' })

// Whole class names, because Tailwind only keeps classes it can find in the source.
const BUTTONS = { main: 'btn-main', plain: 'btn-plain', danger: 'btn-danger' }
export const Button = ({ kind = 'plain', icon: Icon, children, className = '', ...rest }) => (
  <button type="button" className={`btn ${BUTTONS[kind]} ${className}`} {...rest}>{Icon && <Icon size={16} aria-hidden />}{children}</button>
)
export const IconButton = ({ icon: Icon, label, ...rest }) => (
  <button type="button" className="btn-icon" aria-label={label} title={label} {...rest}><Icon size={17} aria-hidden /></button>
)

export function Field({ label, hint, children, className = '' }) {
  return (
    <label className={`block ${className}`}>
      <span className="mb-1.5 block text-[13px] font-medium">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
    </label>
  )
}
export const Input = (props) => <input className="input" {...props} />
export const Money = (props) => <input className="input num" type="number" inputMode="decimal" step="0.01" min="0.01" {...props} />
export const Select = ({ options, ...rest }) => (
  <select className="input" {...rest}>
    {options.map((o) => (typeof o === 'object' ? <option key={o.value} value={o.value}>{o.label}</option> : <option key={o} value={o}>{title(o)}</option>))}
  </select>
)
export const Check = ({ label, checked, onChange }) => (
  <label className="flex cursor-pointer items-center gap-2.5 text-sm">
    <input type="checkbox" className="h-4 w-4 accent-[var(--accent)]" checked={checked} onChange={(e) => onChange(e.target.checked)} />{label}
  </label>
)

export const Page = ({ name, about, actions, children }) => (
  <div className="mx-auto max-w-6xl space-y-5">
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div><h1>{name}</h1>{about && <p className="mt-1 text-muted">{about}</p>}</div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
    {children}
  </div>
)
export const Card = ({ name, action, children, className = '', flush }) => (
  <section className={`card min-w-0 ${className}`}>
    {name && <div className="flex min-h-[52px] items-center justify-between gap-3 px-5 pt-3"><h2>{name}</h2>{action}</div>}
    <div className={flush ? 'pb-2 pt-1' : name ? 'px-5 pb-5 pt-2' : 'p-5'}>{children}</div>
  </section>
)
export const Stat = ({ label, value, note, tone }) => (
  <div className="card min-w-0 p-5">
    <div className="text-[13px] text-muted">{label}</div>
    <div className={`num mt-1.5 truncate text-2xl font-semibold tracking-tight ${tone === 'bad' ? 'text-bad' : ''}`} title={value}>{value}</div>
    {note && <div className="mt-1 text-xs text-muted">{note}</div>}
  </div>
)
export const Empty = ({ icon: Icon, text, children }) => (
  <div className="flex flex-col items-center gap-3 px-6 py-10 text-center text-muted">
    {Icon && <span className="flex h-11 w-11 items-center justify-center rounded-full bg-sunken"><Icon size={20} aria-hidden /></span>}
    <p className="max-w-sm">{text}</p>{children}
  </div>
)
export const Loading = () => <div className="py-20 text-center text-muted" role="status">Loading…</div>

const TONES = { good: 'bg-good-soft text-good', bad: 'bg-bad-soft text-bad', warn: 'bg-warn-soft text-warn', plain: 'bg-sunken text-muted' }
export const Badge = ({ tone = 'plain', children }) => (
  <span className={`inline-flex whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>{children}</span>
)
export const Meter = ({ percent, label, plain }) => (
  <div className="h-2 overflow-hidden rounded-full bg-sunken" role="meter" aria-valuenow={Math.min(percent, 100)} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
    <div className="h-full rounded-full" style={{ width: `${Math.min(percent, 100)}%`, background: plain || percent < 80 ? 'var(--series-1)' : percent < 100 ? 'var(--meter-warn)' : 'var(--meter-bad)' }} />
  </div>
)
export const CategoryIcon = ({ category }) => (
  <span aria-hidden className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-base"
    style={{ background: `color-mix(in srgb, ${category?.color || '#868e96'} 16%, var(--surface))` }}>{category?.icon || '📦'}</span>
)
export const Tabs = ({ value, onChange, options, label }) => (
  <div role="group" aria-label={label} className="inline-flex flex-wrap gap-1 rounded-lg bg-sunken p-1">
    {options.map(([key, text]) => (
      <button key={key} type="button" aria-pressed={value === key} onClick={() => onChange(key)}
        className={`rounded-md px-3 py-1.5 text-[13px] font-medium ${value === key ? 'bg-surface text-ink shadow-card' : 'text-muted hover:text-ink'}`}>{text}</button>
    ))}
  </div>
)

export function Modal({ name, onClose, children, wide }) {
  const ref = useRef(null)
  const id = useId()
  useEffect(() => { ref.current.showModal() }, [])
  return (
    <dialog ref={ref} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose() }}
      className={`m-auto w-[calc(100%-2rem)] rounded-2xl border border-line bg-surface p-0 text-ink shadow-pop ${wide ? 'max-w-3xl' : 'max-w-lg'}`}>
      <div className="flex items-center justify-between border-b border-line px-6 py-4">
        <h2 id={id} className="text-base">{name}</h2><IconButton icon={X} label="Close" onClick={onClose} />
      </div>
      <div className="px-6 py-5">{children}</div>
    </dialog>
  )
}

/** A form that shows server errors next to its buttons and cannot be sent twice. */
export function Form({ onSubmit, submit = 'Save', onCancel, children, danger }) {
  const [state, setState] = useState({ busy: false, error: '' })
  const send = async (event) => {
    event.preventDefault()
    if (state.busy) return
    setState({ busy: true, error: '' })
    try {
      await onSubmit()
      setState({ busy: false, error: '' })
    } catch (e) {
      setState({ busy: false, error: e.message })
    }
  }
  return (
    <form onSubmit={send} className="space-y-4">
      {children}
      {state.error && <p role="alert" className="rounded-lg bg-bad-soft px-3 py-2 text-bad">{state.error}</p>}
      <div className="flex justify-end gap-2 pt-1">
        {onCancel && <Button onClick={onCancel}>Cancel</Button>}
        <Button kind={danger ? 'danger' : 'main'} type="submit" disabled={state.busy}>{state.busy ? 'Please wait…' : submit}</Button>
      </div>
    </form>
  )
}

export function Confirm({ name, text, submit = 'Delete', onConfirm, onClose }) {
  return (
    <Modal name={name} onClose={onClose}>
      <Form submit={submit} danger onCancel={onClose} onSubmit={async () => { await onConfirm(); onClose() }}><p>{text}</p></Form>
    </Modal>
  )
}

export const Toast = ({ text, tone }) => {
  const Icon = tone === 'bad' ? AlertCircle : CheckCircle2
  return (
    <div role="status" className="fixed bottom-5 left-1/2 z-50 flex w-max max-w-[calc(100vw-2rem)] -translate-x-1/2 items-center gap-2.5 rounded-xl border border-line bg-surface px-4 py-3 font-medium shadow-pop">
      <Icon size={18} className={`shrink-0 ${tone === 'bad' ? 'text-bad' : 'text-good'}`} aria-hidden />{text}
    </div>
  )
}
