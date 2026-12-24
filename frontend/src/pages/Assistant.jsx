import { useEffect, useRef, useState } from 'react'
import { SendHorizontal } from 'lucide-react'
import { chat, post } from '../api'
import { Button, Page, useApp } from '../ui'

const IDEAS = ['How much did I spend this month?', 'Where am I spending the most?', 'Compare my spending with last month', 'Which bills are due?', 'Can I save 5,000 next month?']

const ABOUT = {
  free: 'Free, and runs on this computer. It understands common money questions, not everything.',
  local: 'A free AI model on this computer. Nothing is sent to the internet. It can make mistakes, so check what it saves.',
  claude: 'Uses the Claude API: your message and the records it looks up are sent to it.',
}

export default function Assistant() {
  const { session, refresh } = useApp()
  const mode = session.assistant
  const [items, setItems] = useState([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [ask, setAsk] = useState(null)
  const end = useRef(null)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; if (mode !== 'free') post('chat/reset').catch(() => {}); return () => { alive.current = false } }, [mode])
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }) }, [items, ask])
  const add = (item) => alive.current && setItems((old) => [...old, item])
  const send = async (message) => {
    if (!message.trim() || busy) return
    setText(''); setBusy(true); add({ who: 'me', text: message })
    try {
      await chat(message, (e) => {
        if (e.type === 'confirm') setAsk(e)
        if (e.type === 'answer' || e.type === 'error') { setAsk(null); add({ who: e.type, text: e.text }) }
      })
      refresh()
    } catch (e) { add({ who: 'error', text: e.message }) }
    setBusy(false)
  }
  const reply = async (yes) => { const id = ask.id; setAsk(null); await post('chat/confirm', { id, yes }).catch((e) => add({ who: 'error', text: e.message })) }
  const style = { me: 'ml-auto bg-accent text-white', answer: 'bg-sunken', error: 'bg-bad-soft text-bad' }
  return (
    <Page name="Assistant" about={ABOUT[mode]}>
      <div className="card flex h-[calc(100vh-13rem)] min-h-96 flex-col">
        <div className="flex-1 space-y-3 overflow-y-auto p-5" aria-live="polite">
          {!items.length && <div className="flex h-full flex-col items-center justify-center gap-4 text-center"><p className="text-muted">Ask about your money, or say what you spent: “I spent 450 on lunch”.</p>
            <div className="flex max-w-xl flex-wrap justify-center gap-2">{IDEAS.map((i) => <Button key={i} onClick={() => send(i)}>{i}</Button>)}</div></div>}
          {items.map((m, i) => <div key={i} className={`w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-4 py-2.5 leading-relaxed ${style[m.who]}`}>{m.text}</div>)}
          {ask && <div role="alertdialog" aria-label={ask.reason} className="w-fit max-w-[85%] rounded-2xl border border-line p-4"><p className="font-medium">{ask.reason}</p>{ask.details.map((d, i) => <p key={i} className="mt-1 text-muted">{d}</p>)}
            <div className="mt-3 flex gap-2"><Button kind="danger" onClick={() => reply(true)}>Yes, do it</Button><Button autoFocus onClick={() => reply(false)}>No</Button></div></div>}
          {busy && !ask && <div className="text-muted">{mode === 'local' ? 'Working… this can take a minute or more.' : 'Working…'}</div>}
          <div ref={end} />
        </div>
        <form className="flex gap-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); send(text) }}>
          <input className="input" aria-label="Message" placeholder="Type a message" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} />
          <Button kind="main" type="submit" icon={SendHorizontal} disabled={busy || !text.trim()}>Send</Button></form>
      </div>
    </Page>
  )
}
