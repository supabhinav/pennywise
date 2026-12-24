import { StrictMode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { get, post, whenSignedOut } from './api'
import { App, Loading, Toast } from './ui'
import { applyTheme } from './theme'
import { LockScreen, Welcome } from './pages/Welcome'
import Shell from './Shell'

applyTheme()

function Root() {
  const [session, setSession] = useState(null)
  const [version, setVersion] = useState(0)
  const [toast, setToast] = useState(null)
  const [error, setError] = useState('')
  const timer = useRef()

  const refresh = useCallback(() => setVersion((v) => v + 1), [])
  const reload = useCallback(() => get('session').then((s) => { setSession(s); setError('') }).catch((e) => setError(e.message)), [])
  const notify = useCallback((text, tone = 'good') => {
    clearTimeout(timer.current)
    setToast({ text, tone })
    timer.current = setTimeout(() => setToast(null), 4000)
  }, [])
  useEffect(() => { reload(); whenSignedOut(reload) }, [reload])

  const app = useMemo(() => {
    const currency = session?.user?.currency || 'INR'
    const style = { style: 'currency', currency }
    const whole = new Intl.NumberFormat('en-IN', { ...style, maximumFractionDigits: 0 })
    const exact = new Intl.NumberFormat('en-IN', { ...style, minimumFractionDigits: 2 })
    return {
      session, me: session?.user, today: session?.today, version, refresh, reload, notify,
      money: (v) => (Number.isInteger(v) ? whole : exact).format(v ?? 0),
      /** Run a change, then refresh every open view. Errors go to the caller. */
      save: async (work, message) => { const result = await work; refresh(); if (message) notify(message); return result },
      logout: async () => { await post('logout'); location.hash = ''; reload() },
    }
  }, [session, version, refresh, reload, notify])

  let page
  if (error) page = <div className="p-20 text-center" role="alert">{error}</div>
  else if (!session) page = <Loading />
  else if (session.user) page = <Shell key={session.user.id} />
  else if (session.locked) page = <LockScreen name={session.name} />
  else page = <Welcome />
  return <App.Provider value={app}>{page}{toast && <Toast {...toast} />}</App.Provider>
}

createRoot(document.getElementById('root')).render(<StrictMode><Root /></StrictMode>)
