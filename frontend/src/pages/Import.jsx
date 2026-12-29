import { useState } from 'react'
import { Camera, FileText } from 'lucide-react'
import { post } from '../api'
import { Badge, Button, Card, dayText, Field, Form, Input, Modal, Page, Select, title, useApp, useData, useForm } from '../ui'
import { TransactionForm } from './Transactions'

/** Shrink a photo so it uploads quickly and reads well. Returns a JPEG canvas. */
async function shrink(file) {
  const image = await createImageBitmap(file).catch(() => { throw new Error('That file is not a photo this browser can open.') })
  const scale = Math.min(1, 1800 / Math.max(image.width, image.height))
  const canvas = Object.assign(document.createElement('canvas'), { width: Math.round(image.width * scale), height: Math.round(image.height * scale) })
  const draw = canvas.getContext('2d')
  draw.fillStyle = '#fff'
  draw.fillRect(0, 0, canvas.width, canvas.height)
  draw.drawImage(image, 0, 0, canvas.width, canvas.height)
  return canvas
}

/** Read the text inside this browser. All files come from this app, so nothing goes online. */
async function readText(canvas, onProgress) {
  const { createWorker } = await import('tesseract.js')
  const worker = await createWorker('eng', 1, { workerPath: '/ocr/worker.min.js', corePath: '/ocr', langPath: '/ocr', gzip: false, workerBlobURL: false,
    logger: (m) => m.status === 'recognizing text' && onProgress(Math.round(m.progress * 100)) })
  try { return (await worker.recognize(canvas)).data.text } finally { await worker.terminate() }
}

const FilePick = ({ icon: Icon, label, accept, disabled, onFile, capture }) => (
  <label className={`flex flex-col items-center gap-2 rounded-xl border border-dashed border-line px-6 py-9 text-center focus-within:outline focus-within:outline-2 focus-within:outline-[var(--series-1)] ${disabled ? 'opacity-60' : 'cursor-pointer hover:bg-sunken'}`}>
    <Icon size={22} className="text-accent-ink" aria-hidden /><span className="font-medium">{label}</span>
    <input type="file" className="sr-only" accept={accept} capture={capture} disabled={disabled} onChange={(e) => { const file = e.target.files[0]; e.target.value = ''; if (file) onFile(file) }} />
  </label>
)

function ReceiptScan() {
  const { notify, today } = useApp()
  const [busy, setBusy] = useState('')
  const [found, setFound] = useState(null)
  const scan = async (file) => {
    setBusy('Opening the photo…')
    try {
      const canvas = await shrink(file)
      setBusy('Reading the text…')
      const guess = await post('receipts/read', { text: await readText(canvas, (p) => setBusy(`Reading the text… ${p}%`)) })
      setFound({ guess, image: canvas.toDataURL('image/jpeg', 0.8) })
    } catch (e) { notify(e.message || 'The photo could not be read.', 'bad') } finally { setBusy('') }
  }
  const use = async () => {
    try {
      const { id } = await post('receipts', { data: found.image.split(',')[1] })
      setFound({ ...found, start: { amount: found.guess.amount ?? '', date: found.guess.date || today, note: found.guess.note, category: found.guess.category || '', receipt_id: id } })
    } catch (e) { notify(e.message, 'bad') }
  }
  return (
    <Card name="Scan a receipt">
      <p className="mb-4 text-muted">The photo is read inside your browser and saved only in PennyWise. Clear, straight photos work best, and you check everything before saving.</p>
      {!found && <FilePick icon={Camera} label={busy || 'Choose or take a photo'} accept="image/jpeg,image/png,image/webp" disabled={!!busy} onFile={scan} />}
      {found && <div className="flex flex-wrap gap-5"><img src={found.image} alt="Your receipt" className="max-h-64 rounded-lg border border-line" />
        <div className="min-w-48 flex-1 space-y-4"><dl className="space-y-1.5">{[['Amount', found.guess.amount ?? 'Not found'], ['Date', found.guess.date || 'Not found'], ['Shop', found.guess.note || 'Not found'], ['Category', title(found.guess.category) || 'Not found']].map(([k, v]) => <div key={k} className="flex justify-between gap-4"><dt className="text-muted">{k}</dt><dd className="text-right font-medium">{v}</dd></div>)}</dl>
          <div className="flex gap-2"><Button kind="main" onClick={use}>Check and save</Button><Button onClick={() => setFound(null)}>Cancel</Button></div></div></div>}
      {found?.start && <TransactionForm start={found.start} onClose={(saved) => setFound(saved ? null : { ...found, start: undefined })} />}
    </Card>
  )
}

const toBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader()
  reader.onload = () => resolve(reader.result.split(',')[1] || '')
  reader.onerror = () => reject(new Error('That file could not be opened.'))
  reader.readAsDataURL(file)
})

function Statement({ onFound }) {
  const { notify } = useApp()
  const [busy, setBusy] = useState(false)
  const [locked, setLocked] = useState(null)
  const { values, bind } = useForm({ password: '' })
  const read = async (file) => {
    setBusy(true)
    try {
      if (file.size > 5 * 1024 * 1024) throw new Error('The file must be smaller than 5 MB.')
      const data = await toBase64(file)
      try {
        onFound(await post('statement/read', { data }))
      } catch (e) {
        if (!e.message.includes('needs its password')) throw e
        setLocked({ name: file.name, data })
      }
    } catch (e) { notify(e.message, 'bad') } finally { setBusy(false) }
  }
  return (
    <Card name="Import a statement">
      <p className="mb-4 text-muted">Download a statement from your bank or UPI app, such as Google Pay, PhonePe or Paytm, then choose it here. A bank statement covers every UPI app linked to that account.</p>
      <FilePick icon={FileText} label={busy ? 'Reading the statement…' : 'Choose a PDF, Excel or CSV file'} accept=".pdf,.xlsx,.xls,.csv,.txt" disabled={busy} onFile={read} />
      {locked && <Modal name="Password needed" onClose={() => setLocked(null)}>
        <Form submit="Open statement" onCancel={() => setLocked(null)} onSubmit={async () => onFound(await post('statement/read', { data: locked.data, password: values.password }))}>
          <p className="break-words"><b>{locked.name}</b> is locked. Your bank usually explains the password in the email or on the download page. It is used once and never saved.</p>
          <Field label="PDF password"><Input type="password" autoComplete="off" autoFocus required {...bind('password')} /></Field>
        </Form></Modal>}
    </Card>
  )
}

function Messages({ onFound }) {
  const { values, bind } = useForm({ text: '' })
  return (
    <Card name="Paste bank messages">
      <Form submit="Find payments" onSubmit={async () => onFound(await post('statement/messages', { text: values.text }))}>
        <p className="text-muted">Copy the SMS your bank sends after each payment. Paste one or many, with an empty line between them. Codes, reminders and payment requests are ignored.</p>
        <textarea className="input h-32 resize-y py-2" aria-label="Bank messages" required placeholder="Sent Rs.240.00 From HDFC Bank A/C *1234 To ZOMATO On 21/12/26…" {...bind('text')} />
      </Form>
    </Card>
  )
}

export function Review({ found, onDone }) {
  const { money, save, today } = useApp()
  const categories = useData('categories')
  const accounts = useData('accounts')?.accounts.filter((a) => !a.archived)
  const [rows, setRows] = useState(found.rows)
  const { values, bind } = useForm({ account_id: '' })
  if (!categories || !accounts) return null
  const account = +values.account_id || (accounts.find((a) => a.kind === 'bank') || accounts.find((a) => a.kind !== 'cash') || accounts[0]).id
  const change = (i, part) => setRows((old) => old.map((r, n) => (n === i ? { ...r, ...part } : r)))
  const flip = (i, r) => change(i, { type: r.type === 'income' ? 'expense' : 'income', category: 'other' })
  const chosen = rows.filter((r) => r.use)
  const total = (type) => money(chosen.filter((r) => r.type === type).reduce((sum, r) => sum + Math.round(r.amount * 100), 0) / 100)
  const submit = async () => {
    if (!chosen.length) throw new Error('Choose at least one row.')
    const body = chosen.map(({ date, type, amount, note, category, method }) => ({ date, type, amount, note, category, method }))
    await save(post('statement/import', { account_id: account, rows: body }), `Saved ${chosen.length} transaction${chosen.length > 1 ? 's' : ''}.`)
    onDone()
  }
  return (
    <Card name="Check before saving">
      <Form submit={`Save ${chosen.length} transaction${chosen.length === 1 ? '' : 's'}`} onCancel={onDone} onSubmit={submit}>
        <p className="text-muted">{rows.length} found{found.skipped > 0 && `, ${found.skipped} left out because they had no usable date or amount, or were not payments`}. Likely duplicates and moves between your own accounts are not selected.</p>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <Field label="Save into account" className="w-64 max-w-full"><Select {...bind('account_id')} value={account} options={accounts.map((a) => ({ value: a.id, label: a.name }))} /></Field>
          <span className="num text-muted">Selected: income {total('income')} · expenses {total('expense')}</span>
        </div>
        <ul className="max-h-[32rem] divide-y divide-line overflow-auto rounded-lg border border-line">{rows.map((r, i) => (
          <li key={i} className={`grid grid-cols-[auto_1fr_auto] items-center gap-x-3 gap-y-2 px-3 py-3 sm:grid-cols-[auto_1fr_10rem_9rem] sm:px-4 ${r.use ? '' : 'bg-sunken'}`}>
            <input type="checkbox" className="h-4 w-4 accent-[var(--accent)]" aria-label={`Save ${r.note || r.date}`} checked={r.use} onChange={(e) => change(i, { use: e.target.checked })} />
            <div className="min-w-0"><div className="break-words font-medium">{r.note || 'No description'}</div>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted">
                {r.warning.startsWith('No date') ? <input type="date" max={today} required aria-label="Date" className="input h-8 w-36 text-xs" value={r.date} onChange={(e) => change(i, { date: e.target.value })} /> : dayText(r.date)}
                {r.warning && <Badge tone="warn">{r.warning}</Badge>}</div></div>
            <select className="input col-span-3 row-start-2 h-9 sm:col-span-1 sm:row-start-auto" aria-label={`Category of ${r.note || r.date}`} value={r.category} onChange={(e) => change(i, { category: e.target.value })}>
              {categories[r.type].map((c) => <option key={c.id} value={c.name}>{c.icon} {title(c.name)}</option>)}</select>
            <button type="button" title="Switch between income and expense" aria-label={`${title(r.type)} ${money(r.amount)}, switch type`} onClick={() => flip(i, r)}
              className={`num whitespace-nowrap rounded-md px-2 py-1 text-right font-medium hover:bg-sunken ${r.type === 'income' ? 'text-good' : ''}`}>{r.type === 'income' ? '+' : '−'}{money(r.amount)}</button>
          </li>))}</ul>
        <p className="text-xs text-muted">Click an amount to switch it between income and expense.</p>
      </Form>
    </Card>
  )
}

export default function Import() {
  const [found, setFound] = useState(null)
  return (
    <Page name="Scan and import" about="Add records without typing them. Everything is read on this computer.">
      {found ? <Review found={found} onDone={() => setFound(null)} /> : <div className="grid items-start gap-5 xl:grid-cols-2">
        <Statement onFound={setFound} /><Messages onFound={setFound} /><ReceiptScan /></div>}
    </Page>
  )
}
