import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeftRight, BarChart3, Bell, CalendarClock, LayoutDashboard, Lightbulb, Lock, LogOut, Menu, MessageCircle, NotebookPen, PiggyBank,
  Receipt, Settings as Cog, Tags, Target, Users, Wallet, X,
} from 'lucide-react'
import { post } from './api'
import { IconButton, useApp, useData } from './ui'
import Dashboard from './pages/Dashboard'
import Transactions from './pages/Transactions'
import Accounts from './pages/Accounts'
import Categories from './pages/Categories'
import Budgets from './pages/Budgets'
import Bills from './pages/Bills'
import Goals from './pages/Goals'
import Notebook from './pages/Notebook'
import Reports from './pages/Reports'
import Insights from './pages/Insights'
import Import from './pages/Import'
import Assistant from './pages/Assistant'
import Groups from './pages/Groups'
import Settings from './pages/Settings'
import Onboarding from './pages/Onboarding'

const MENU = [
  ['', [['dashboard', 'Dashboard', LayoutDashboard, Dashboard], ['transactions', 'Transactions', ArrowLeftRight, Transactions], ['accounts', 'Accounts', Wallet, Accounts], ['categories', 'Categories', Tags, Categories]]],
  ['Plan', [['budgets', 'Budgets', PiggyBank, Budgets], ['bills', 'Bills and loans', CalendarClock, Bills], ['goals', 'Savings goals', Target, Goals], ['notebook', 'Notebook', NotebookPen, Notebook], ['groups', 'Groups', Users, Groups]]],
  ['Understand', [['reports', 'Reports', BarChart3, Reports], ['insights', 'Insights', Lightbulb, Insights], ['assistant', 'Assistant', MessageCircle, Assistant], ['import', 'Scan and import', Receipt, Import]]],
]
const PAGES = Object.fromEntries([...MENU.flatMap(([, items]) => items), ['settings', 'Settings', Cog, Settings]].map((p) => [p[0], p]))
const here = () => { const key = location.hash.slice(2); return PAGES[key] ? key : 'dashboard' }
const LOCK_AFTER = 5 * 60 * 1000

const Logo = () => (
  <span className="flex items-center gap-2.5 text-base font-semibold tracking-tight"><img src="/icon.svg" alt="" className="h-7 w-7" />PennyWise</span>
)

function Alerts() {
  const { me } = useApp()
  const data = useData('alerts')
  const store = `seen-${me.id}`
  const [seen, setSeen] = useState(() => JSON.parse(localStorage.getItem(store) || '[]'))
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  useEffect(() => {
    if (!open) return
    const close = (e) => { if (e.key === 'Escape' || (e.type === 'pointerdown' && !box.current.contains(e.target))) setOpen(false) }
    addEventListener('pointerdown', close); addEventListener('keydown', close)
    return () => { removeEventListener('pointerdown', close); removeEventListener('keydown', close) }
  }, [open])
  const fresh = (data?.alerts || []).filter((a) => !seen.includes(a.id))
  const hide = (ids) => { const next = [...seen, ...ids].slice(-200); setSeen(next); localStorage.setItem(store, JSON.stringify(next)) }
  const dot = { critical: 'bg-[var(--meter-bad)]', warning: 'bg-[var(--meter-warn)]', good: 'bg-good' }
  const word = { critical: 'Urgent', warning: 'Soon', good: 'Good news' }
  return (
    <div className="relative" ref={box}>
      <button type="button" className="btn-icon relative" aria-expanded={open} aria-label={`Notifications: ${fresh.length} new`} onClick={() => setOpen(!open)}>
        <Bell size={18} aria-hidden />
        {fresh.length > 0 && <span className="absolute -right-0.5 -top-0.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-[#c92a2b] px-1 text-[11px] font-semibold text-white">{fresh.length}</span>}
      </button>
      {open && (
        <div className="absolute right-0 top-11 z-30 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-line bg-surface shadow-pop">
          <div className="flex items-center justify-between border-b border-line px-4 py-3"><h2>Notifications</h2>
            {fresh.length > 0 && <button type="button" className="link text-xs" onClick={() => hide(fresh.map((a) => a.id))}>Clear all</button>}</div>
          {!fresh.length && <p className="px-4 py-8 text-center text-muted">Nothing needs your attention.</p>}
          <ul className="max-h-96 overflow-auto">{fresh.map((a) => (
            <li key={a.id} className="flex items-start gap-3 border-b border-line px-4 py-3 last:border-0">
              <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${dot[a.level]}`} />
              <a className="min-w-0 flex-1 hover:underline" href={`#/${a.page}`} onClick={() => setOpen(false)}><span className="block text-xs text-muted">{word[a.level]}</span>{a.text}</a>
              <button type="button" aria-label="Dismiss" className="text-muted hover:text-ink" onClick={() => hide([a.id])}><X size={15} /></button>
            </li>))}</ul>
        </div>
      )}
    </div>
  )
}

export default function Shell() {
  const { me, reload, refresh, logout } = useApp()
  const [page, setPage] = useState(here)
  const [menu, setMenu] = useState(false)
  useEffect(() => {
    const go = () => { setPage(here()); setMenu(false); scrollTo(0, 0) }
    addEventListener('hashchange', go)
    return () => removeEventListener('hashchange', go)
  }, [])
  useEffect(() => { document.title = `${PAGES[page][1]} · PennyWise` }, [page])
  useEffect(() => {  // bills and automatic payments can become due while the page is open
    const timer = setInterval(() => document.visibilityState === 'visible' && refresh(), 10 * 60 * 1000)
    return () => clearInterval(timer)
  }, [refresh])

  const lock = async () => { await post('lock'); reload() }
  useEffect(() => {
    if (!me.has_pin) return
    let timer
    const active = () => { clearTimeout(timer); timer = setTimeout(lock, LOCK_AFTER) }
    const events = ['pointerdown', 'keydown', 'scroll']
    events.forEach((e) => addEventListener(e, active, { passive: true }))
    active()
    return () => { clearTimeout(timer); events.forEach((e) => removeEventListener(e, active)) }
  }, [me.has_pin])

  const Item = ([key, name, Icon]) => (
    <a key={key} href={`#/${key}`} aria-current={page === key ? 'page' : undefined}
      className={`flex h-9 items-center gap-3 rounded-lg px-3 font-medium ${page === key ? 'bg-accent-soft text-accent-ink' : 'text-muted hover:bg-sunken hover:text-ink'}`}>
      <Icon size={17} aria-hidden />{name}
    </a>
  )
  const Current = PAGES[page][3]
  return (
    <div className="min-h-screen lg:pl-60">
      {menu && <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={() => setMenu(false)} />}
      <aside className={`fixed inset-y-0 left-0 z-40 flex w-60 flex-col border-r border-line bg-surface lg:visible lg:translate-x-0 ${menu ? '' : 'invisible -translate-x-full'}`}>
        <div className="flex h-16 items-center justify-between px-5"><Logo /><span className="lg:hidden"><IconButton icon={X} label="Close menu" onClick={() => setMenu(false)} /></span></div>
        <nav aria-label="Main" className="flex-1 space-y-5 overflow-y-auto px-3 py-2">
          {MENU.map(([group, items]) => <div key={group} className="space-y-0.5">{group && <div className="px-3 pb-1 text-xs text-muted">{group}</div>}{items.map(Item)}</div>)}
        </nav>
        <div className="space-y-0.5 border-t border-line p-3">
          {Item(PAGES.settings)}
          {me.has_pin && <button type="button" onClick={lock} className="flex h-9 w-full items-center gap-3 rounded-lg px-3 font-medium text-muted hover:bg-sunken hover:text-ink"><Lock size={17} aria-hidden />Lock</button>}
          <button type="button" onClick={logout} className="flex h-9 w-full items-center gap-3 rounded-lg px-3 font-medium text-muted hover:bg-sunken hover:text-ink"><LogOut size={17} aria-hidden />Log out</button>
        </div>
      </aside>
      <div className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-line bg-surface px-4 sm:px-8">
        <span className="lg:hidden"><IconButton icon={Menu} label="Open menu" onClick={() => setMenu(true)} /></span>
        <span className="lg:hidden"><Logo /></span>
        <div className="ml-auto flex items-center gap-3"><Alerts />
          <a href="#/settings" className="flex items-center gap-2.5 font-medium" aria-label={`${me.name}, settings`}>
            <span aria-hidden className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-soft font-semibold text-accent-ink">{[...me.name][0].toUpperCase()}</span>
            <span className="hidden max-w-40 truncate sm:block">{me.name}</span></a></div>
      </div>
      <main className="px-4 py-6 sm:px-8"><Current /></main>
      {!me.onboarded && <Onboarding />}
    </div>
  )
}
