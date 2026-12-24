import { useState } from 'react'
import { Download, Upload } from 'lucide-react'
import { download, post } from '../api'
import { applyTheme, currentTheme } from '../theme'
import { Button, Card, Field, Form, Input, Modal, Page, Select, Tabs, useApp, useForm } from '../ui'

function Section({ name, text, fields, submit, onSubmit, initial, danger }) {
  const { values, bind, setValues } = useForm(initial)
  return <Card name={name}>{text && <p className="mb-4 text-muted">{text}</p>}<Form submit={submit} danger={danger} onSubmit={async () => { await onSubmit(values); setValues(initial) }}>{fields(bind)}</Form></Card>
}
const Secret = (props) => <Input type="password" required {...props} />

export default function Settings() {
  const { me, session, save, reload, notify } = useApp()
  const [theme, setTheme] = useState(currentTheme)
  const [file, setFile] = useState(null)
  const [remove, setRemove] = useState(false)
  const profile = useForm({ name: me.name, currency: me.currency })
  const secret = useForm({ password: '' })
  const update = async (path, body, message) => { await save(post(path, body), message); await reload() }
  const choose = async (e) => {
    const chosen = e.target.files[0]
    e.target.value = ''
    if (!chosen) return
    try { setFile({ name: chosen.name, data: JSON.parse(await chosen.text()) }) } catch { notify('That is not a PennyWise backup file.', 'bad') }
  }
  return (
    <Page name="Settings" about={`Signed in as ${me.username} (user number ${me.id})`}>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card name="Profile"><Form submit="Save profile" onSubmit={() => update('profile', profile.values, 'Profile saved.')}>
          <Field label="Name"><Input {...profile.bind('name')} required maxLength={40} /></Field>
          <Field label="Main currency" hint="This changes the symbol only. Saved amounts are not converted."><Select {...profile.bind('currency')} options={Object.keys(session.currencies)} /></Field></Form></Card>
        <div className="space-y-5"><Card name="Appearance"><Tabs label="Theme" value={theme} onChange={(t) => { setTheme(t); applyTheme(t) }} options={[['light', 'Light'], ['dark', 'Dark'], ['system', 'Same as device']]} /></Card>
          <Card name="Backup"><p className="mb-4 text-muted">A backup holds all your own records and receipts, but not groups or your password. It is not encrypted, so keep it private.</p>
            <div className="flex flex-wrap gap-2"><Button icon={Download} onClick={() => download('backup').catch((e) => notify(e.message, 'bad'))}>Download backup</Button>
              <label className="btn btn-plain cursor-pointer focus-within:outline focus-within:outline-2"><Upload size={16} aria-hidden />Restore<input type="file" accept=".json" className="sr-only" onChange={choose} /></label></div></Card></div>
        <Section name="PIN lock" submit={me.has_pin ? 'Change PIN' : 'Set PIN'} initial={{ password: '', pin: '' }} text="Locks the app after 5 minutes without activity, on every device you use. Leave the PIN empty to turn it off."
          fields={(bind) => <><Field label="New PIN" hint="4 to 6 digits"><Input type="password" inputMode="numeric" maxLength={6} autoComplete="off" {...bind('pin')} /></Field><Field label="Your password"><Secret autoComplete="current-password" {...bind('password')} /></Field></>}
          onSubmit={(v) => update('pin', v, v.pin ? 'PIN set.' : 'PIN turned off.')} />
        <Section name="Change password" submit="Change password" initial={{ old: '', new: '' }} text="This logs you out on every other device."
          fields={(bind) => <><Field label="Current password"><Secret autoComplete="current-password" {...bind('old')} /></Field><Field label="New password" hint="At least 8 characters"><Secret autoComplete="new-password" minLength={8} {...bind('new')} /></Field></>}
          onSubmit={(v) => update('password', v, 'Password changed.')} />
        <Card name="Delete account" className="lg:col-span-2"><p className="mb-4 text-muted">Permanently deletes your login and all your records. Download a backup first if you may want them again.</p><Button kind="danger" onClick={() => setRemove(true)}>Delete my account</Button></Card>
      </div>
      {file && <Modal name="Restore backup" onClose={() => setFile(null)}><Form danger submit="Replace my data" onCancel={() => setFile(null)} onSubmit={async () => { await update('restore', { data: file.data, password: secret.values.password }, 'Backup restored.'); secret.set('password', ''); setFile(null) }}>
        <p>All your current records will be replaced with <b>{file.name}</b>. This cannot be undone.</p><Field label="Your password"><Secret autoComplete="current-password" {...secret.bind('password')} /></Field></Form></Modal>}
      {remove && <Modal name="Delete my account" onClose={() => setRemove(false)}><Form danger submit="Delete everything" onCancel={() => setRemove(false)} onSubmit={async () => { await post('delete-user', { password: secret.values.password }); location.hash = ''; reload() }}>
        <p>Your login, transactions, budgets, bills, goals and receipts will be gone for good.</p><Field label="Your password"><Secret autoComplete="current-password" {...secret.bind('password')} /></Field></Form></Modal>}
    </Page>
  )
}
