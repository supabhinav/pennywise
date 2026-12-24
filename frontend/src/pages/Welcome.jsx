import { useState } from 'react'
import { Copy } from 'lucide-react'
import { post } from '../api'
import { Button, Field, Form, Input, Tabs, useApp, useForm } from '../ui'

const Frame = ({ children }) => (
  <div className="grid min-h-screen lg:grid-cols-2">
    <div className="hidden flex-col justify-between bg-[#102a4c] p-12 text-white lg:flex">
      <span className="flex items-center gap-3 text-lg font-semibold"><img src="/icon.svg" alt="" className="h-8 w-8" />PennyWise</span>
      <div className="max-w-md">
        <p className="text-3xl font-semibold leading-snug tracking-tight">Know where your money goes, and decide where it goes next.</p>
        <p className="mt-4 text-[15px] leading-relaxed text-[#b9cbe4]">Accounts, budgets, bills, goals and shared expenses in one place. Free, and stored on the computer that runs it.</p>
      </div>
      <p className="text-[13px] text-[#b9cbe4]">Each person has their own login and sees only their own records.</p>
    </div>
    <main className="flex items-center justify-center p-6"><div className="w-full max-w-sm">
      <span className="mb-8 flex items-center gap-2.5 text-base font-semibold lg:hidden"><img src="/icon.svg" alt="" className="h-8 w-8" />PennyWise</span>
      {children}</div></main>
  </div>
)

function Code({ code, onDone }) {
  const { notify } = useApp()
  const [kept, setKept] = useState(false)
  const copy = () => navigator.clipboard?.writeText(code).then(() => notify('Copied.'), () => notify('Copy it by hand, please.', 'bad'))
  return (
    <Frame>
      <h1 className="text-2xl">Save your recovery code</h1>
      <p className="mt-2 text-muted">It is the only way back in if you forget your password. It is shown once.</p>
      <div className="num my-5 flex items-center justify-between gap-2 rounded-lg bg-sunken px-4 py-3 text-base font-semibold">{code}
        <Button icon={Copy} onClick={copy}>Copy</Button></div>
      <label className="mb-5 flex gap-2.5"><input type="checkbox" className="mt-0.5 h-4 w-4" checked={kept} onChange={(e) => setKept(e.target.checked)} />I have saved it somewhere safe</label>
      <Button kind="main" className="w-full" disabled={!kept} onClick={onDone}>Continue</Button>
    </Frame>
  )
}

export function Welcome() {
  const { reload, session } = useApp()
  const [mode, setMode] = useState('login')
  const [code, setCode] = useState('')
  const { values, bind } = useForm({ username: '', password: '', name: '', code: '', invite: '' })
  if (code) return <Code code={code} onDone={() => { setCode(''); setMode('login'); reload() }} />
  const { username, password } = values
  const submit = async () => {
    if (mode === 'login') { await post('login', { username, password }); return reload() }
    const body = mode === 'register' ? { username, password, name: values.name, invite: values.invite } : { username, password, code: values.code }
    setCode((await post(mode, body)).recovery_code)
  }
  const words = { login: ['Welcome back', 'Log in'], register: ['Create your account', 'Create account'], recover: ['Reset your password', 'Set new password'] }[mode]
  return (
    <Frame>
      <h1 className="mb-5 text-2xl">{words[0]}</h1>
      {mode !== 'recover' && <div className="mb-6"><Tabs label="Log in or create an account" value={mode} onChange={setMode} options={[['login', 'Log in'], ['register', 'Create account']]} /></div>}
      <Form key={mode} submit={words[1]} onSubmit={submit}>
        {mode === 'register' && session.invite && <Field label="Invite code" hint="From the person who runs this PennyWise"><Input {...bind('invite')} required autoComplete="off" autoCapitalize="characters" /></Field>}
        {mode === 'register' && <Field label="Your name"><Input {...bind('name')} required maxLength={40} autoComplete="name" /></Field>}
        <Field label="Username"><Input {...bind('username')} required autoComplete="username" autoCapitalize="none" spellCheck={false} /></Field>
        {mode === 'recover' && <Field label="Recovery code"><Input {...bind('code')} required autoComplete="off" /></Field>}
        <Field label={mode === 'recover' ? 'New password' : 'Password'} hint={mode !== 'login' ? 'At least 8 characters' : ''}>
          <Input type="password" {...bind('password')} required autoComplete={mode === 'login' ? 'current-password' : 'new-password'} /></Field>
      </Form>
      {mode !== 'register' && <button type="button" className="link mt-4" onClick={() => setMode(mode === 'login' ? 'recover' : 'login')}>{mode === 'login' ? 'Forgot your password?' : 'Back to log in'}</button>}
    </Frame>
  )
}

export function LockScreen({ name }) {
  const { reload, logout } = useApp()
  const { values, bind } = useForm({ pin: '' })
  return (
    <Frame>
      <h1 className="mb-1 text-2xl">Locked</h1><p className="mb-6 text-muted">Enter your PIN to continue, {name}. Five wrong tries log you out.</p>
      <Form submit="Unlock" onSubmit={async () => { await post('unlock', { pin: values.pin }); reload() }}>
        <Field label="PIN"><Input type="password" inputMode="numeric" autoComplete="off" maxLength={6} autoFocus required {...bind('pin')} /></Field>
      </Form>
      <button type="button" className="link mt-4" onClick={logout}>Log out instead</button>
    </Frame>
  )
}
