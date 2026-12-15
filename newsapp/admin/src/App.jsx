import { useCallback, useEffect, useState } from 'react'
import { api, fmt, pct, token } from './api.js'

const TABS = ['Overview', 'Users', 'Signals', 'Calendar', 'Errors', 'Settings', 'Audit', 'Account']

export default function App() {
  const [me, setMe] = useState(null)
  const [tab, setTab] = useState('Overview')

  useEffect(() => {
    const out = () => setMe(null)
    window.addEventListener('gna-logout', out)
    if (token.get()) api('/me').then((u) => (u.role === 'ADMIN' ? setMe(u) : token.clear())).catch(() => {})
    return () => window.removeEventListener('gna-logout', out)
  }, [])

  if (!me) return <Login onLogin={setMe} />
  return (
    <div className="shell">
      <header>
        <strong>GOLD NEWS AI</strong> <span className="muted">Admin</span>
        <nav>{TABS.map((t) => <button key={t} className={t === tab ? 'on' : ''} onClick={() => setTab(t)}>{t}</button>)}</nav>
        <span className="muted small">{me.email}</span>
        <button onClick={() => { token.clear(); setMe(null) }}>Sign out</button>
      </header>
      <main>
        {tab === 'Overview' && <Overview />}
        {tab === 'Users' && <Users />}
        {tab === 'Signals' && <Signals />}
        {tab === 'Calendar' && <Calendar />}
        {tab === 'Errors' && <Errors />}
        {tab === 'Settings' && <Settings />}
        {tab === 'Audit' && <Audit />}
        {tab === 'Account' && <Account />}
      </main>
    </div>
  )
}

function useLoad(path, deps = []) {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const reload = useCallback(() => { api(path).then(setData).catch((e) => setErr(e.message)) }, [path])
  useEffect(() => { reload() }, [reload, ...deps])
  return [data, reload, err]
}

function Login({ onLogin }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState(null)
  const submit = async (e) => {
    e.preventDefault()
    setErr(null)
    try {
      const r = await api('/auth/login', { method: 'POST', body: { email, password } })
      if (r.user.role !== 'ADMIN') throw new Error('This account is not an administrator.')
      token.set(r.token)
      onLogin(r.user)
    } catch (e2) { setErr(e2.message) }
  }
  return (
    <form className="login card" onSubmit={submit}>
      <h1>Gold News AI</h1>
      <p className="muted">Administrator sign-in</p>
      <input placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" />
      <PasswordInput placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
      <button className="primary">Sign in</button>
      {err && <p className="error">{err}</p>}
    </form>
  )
}

function Overview() {
  const [s] = useLoad('/admin/status')
  if (!s) return <p>Loading…</p>
  return (
    <>
      <div className="grid">
        <Stat label="Pending approval" value={s.users.PENDING} warn={s.users.PENDING > 0} />
        <Stat label="Approved users" value={s.users.APPROVED} />
        <Stat label="Suspended" value={s.users.SUSPENDED} />
        <Stat label="Engine errors (24h)" value={s.errors_24h} warn={s.errors_24h > 0} />
      </div>
      <div className="card">
        <p><b>Next event:</b> {s.next_event ? `${s.next_event.key} at ${fmt(s.next_event.release_utc)}` : '—'}</p>
        <p><b>Last successful research run:</b> {fmt(s.last_successful_run)}</p>
        <p><b>Push notifications:</b> {s.push_mode === 'fcm' ? 'Firebase' : 'phones check every hour (no Firebase configured)'}</p>
      </div>
      {s.validation && (
        <div className="card">
          <h3>Signal track record (study run {fmt(s.validation.generated_at)})</h3>
          {s.validation.rule && <p>Direction rule: right on {pct(s.validation.rule.hit_rate)} of {s.validation.rule.n} release days since 2010
            ({pct(s.validation.rule_since_2018)} since 2018).</p>}
          {s.validation.trader_1h && <p>At the trader's entry (just before the release), 1 hour later: right {pct(s.validation.trader_1h.hit_rate)} of {s.validation.trader_1h.n} releases. <b>Close to a coin flip: users must use stops.</b></p>}
          <p className="muted small">Research model alone, out of sample: {pct(s.validation.overall_accuracy)} on {s.validation.n} releases. It is tracked but does not decide signals.</p>
        </div>
      )}
    </>
  )
}

const Stat = ({ label, value, warn }) => <div className={`card stat ${warn ? 'warn' : ''}`}><div className="big">{value ?? '—'}</div><div className="muted">{label}</div></div>

function Users() {
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const path = `/admin/users?${new URLSearchParams({ ...(q && { q }), ...(status && { status }) })}`
  const [users, reload] = useLoad(path)
  const [msg, setMsg] = useState(null)
  const [logins, setLogins] = useState(null)
  const act = async (u, action) => {
    if (['delete', 'deactivate', 'suspend', 'reset-access'].includes(action) && !confirm(`${action} ${u.email}?`)) return
    try {
      const r = await api(`/admin/users/${u.id}/${action}`, { method: 'POST' })
      setMsg(r.temporary_password ? `Temporary password for ${u.email}: ${r.temporary_password}. Give it to them privately; they should change it after signing in.` : `${u.email}: ${action} done`)
      reload()
    } catch (e) { setMsg(e.message) }
  }
  const BUTTONS = { PENDING: ['approve', 'reject'], APPROVED: ['suspend', 'reset-access'], SUSPENDED: ['reactivate'], REJECTED: ['approve'], DEACTIVATED: ['reactivate'] }
  return (
    <>
      <div className="row">
        <input placeholder="Search email or name" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>{['PENDING', 'APPROVED', 'SUSPENDED', 'REJECTED', 'DEACTIVATED'].map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      {msg && <p className="note">{msg}</p>}
      <table>
        <thead><tr><th>Email</th><th>Name</th><th>Status</th><th>Registered</th><th>Last login</th><th></th></tr></thead>
        <tbody>
          {(users || []).map((u) => (
            <tr key={u.id}>
              <td>{u.email}{u.role === 'ADMIN' && <span className="tag">ADMIN</span>}</td><td>{u.name}</td>
              <td><span className={`pill ${u.status}`}>{u.status}</span></td>
              <td>{fmt(u.created_at)}</td><td>{fmt(u.last_login_at)}</td>
              <td className="actions">
                {u.role !== 'ADMIN' && (BUTTONS[u.status] || []).map((a) => <button key={a} onClick={() => act(u, a)}>{a}</button>)}
                {u.role !== 'ADMIN' && u.status !== 'DEACTIVATED' && <button onClick={() => act(u, 'deactivate')}>deactivate</button>}
                {u.role !== 'ADMIN' && <button className="danger" onClick={() => act(u, 'delete')}>delete</button>}
                <button onClick={() => api(`/admin/logins?user_id=${u.id}`).then((l) => setLogins({ u, l }))}>logins</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {logins && (
        <div className="card">
          <h3>Login activity: {logins.u.email} <button onClick={() => setLogins(null)}>close</button></h3>
          {logins.l.length === 0 ? <p className="muted">No logins.</p> : logins.l.map((x, i) => <div key={i}>{fmt(x.at)} · {x.success ? 'success' : 'FAILED'} · {x.ip}</div>)}
        </div>
      )}
    </>
  )
}

function Signals() {
  const [rows, reload] = useLoad('/admin/signals')
  const [open, setOpen] = useState(null)
  const act = async (id, a) => { await api(`/admin/signals/${id}/${a}`, { method: 'POST' }).catch((e) => alert(e.message)); reload() }
  return (
    <>
      <table>
        <thead><tr><th>Event</th><th>Run</th><th>State</th><th>Decision</th><th>Conf.</th><th>Model lean</th><th>Outcome</th><th></th></tr></thead>
        <tbody>
          {(rows || []).map((s) => (
            <tr key={s.id}>
              <td>{s.event_key}<div className="muted small">{fmt(s.started_at)} · {s.trigger}</div></td>
              <td>{s.run_no}</td><td><span className={`pill ${s.state}`}>{s.state}</span></td>
              <td>{s.decision || '—'}</td><td>{pct(s.confidence)}</td>
              <td>{s.model_p_up == null ? '—' : `${s.model_p_up >= 0.5 ? 'up' : 'down'} (${pct(s.model_p_up)})`}</td>
              <td>{s.outcome ? `${(s.outcome.gold_return * 100).toFixed(2)}%` : '—'}</td>
              <td className="actions">
                <button onClick={() => api(`/admin/signals/${s.id}`).then(setOpen)}>view</button>
                {s.state === 'WITHHELD' && s.decision && <button onClick={() => act(s.id, 'publish')}>publish</button>}
                {s.state === 'PUBLISHED' && <button onClick={() => act(s.id, 'withhold')}>withhold</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {open && <Report s={open} onClose={() => setOpen(null)} />}
    </>
  )
}

function Report({ s, onClose }) {
  const r = s.report
  return (
    <div className="card">
      <h3>{s.event_key}: {s.headline || s.error} <button onClick={onClose}>close</button></h3>
      {!r ? <p className="error">{s.error}</p> : (
        <>
          <p>{r.summary}</p>
          {r.sections.map((sec) => <details key={sec.id} open><summary>{sec.title}</summary><ul>{sec.lines.map((l, i) => <li key={i}>{l}</li>)}</ul></details>)}
          <details><summary>Scenarios</summary><ul>{r.scenarios.map((x) => <li key={x.name}><b>{x.name}:</b> {x.condition}. {x.reaction}</li>)}</ul></details>
          <details><summary>Sources</summary><ul>{r.sources.map((x, i) => <li key={i}>{x.name}: {x.status}, data as of {x.data_as_of || '—'}, retrieved {fmt(x.retrieved_at)} {x.note}</li>)}</ul></details>
        </>
      )}
    </div>
  )
}

function Calendar() {
  const [rows, reload] = useLoad('/admin/events')
  const [form, setForm] = useState({ type: 'CPI', release_utc: '', reference_month: '' })
  const [msg, setMsg] = useState(null)
  const run = (key) => api(`/admin/research/${key}`, { method: 'POST' }).then(() => setMsg(`Research queued for ${key}. See the Signals tab in about a minute.`)).catch((e) => setMsg(e.message))
  const sync = () => api('/admin/calendar/sync', { method: 'POST' }).then((r) => { setMsg(`Calendar synced: ${JSON.stringify(r)}`); reload() })
  const save = async (e) => {
    e.preventDefault()
    try {
      const body = { type: form.type, release_utc: new Date(form.release_utc).toISOString(), reference_month: form.reference_month || null }
      const r = await api('/admin/events', { method: 'PUT', body })
      setMsg(`Saved ${r.key}`); reload()
    } catch (e2) { setMsg(e2.message) }
  }
  return (
    <>
      <div className="row"><button onClick={sync}>Sync calendar now</button>{msg && <span className="note">{msg}</span>}</div>
      <table>
        <thead><tr><th>Event</th><th>Release (your time)</th><th>Ref. month</th><th>Consensus</th><th>Source</th><th></th></tr></thead>
        <tbody>{(rows || []).map((e) => (
          <tr key={e.key}><td>{e.key}</td><td>{fmt(e.release_utc)}</td><td>{e.reference_month || '—'}</td>
            <td className="small">{e.forecast ? Object.entries(e.forecast).map(([k, v]) => `${k}: ${v}`).join(', ') : '—'}</td>
            <td className="small">{e.source}</td>
            <td><button onClick={() => run(e.key)}>Run research now</button></td></tr>
        ))}</tbody>
      </table>
      <form className="card row" onSubmit={save}>
        <b>Correct / add an event:</b>
        <select value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>{['NFP', 'CPI', 'PPI', 'FOMC'].map((t) => <option key={t}>{t}</option>)}</select>
        <input type="datetime-local" value={form.release_utc} onChange={(e) => setForm({ ...form, release_utc: e.target.value })} required />
        <input placeholder="Ref. month YYYY-MM" value={form.reference_month} onChange={(e) => setForm({ ...form, reference_month: e.target.value })} />
        <button className="primary">Save</button>
        <span className="muted small">Time is in your browser's time zone.</span>
      </form>
    </>
  )
}

function Errors() {
  const [rows] = useLoad('/admin/errors')
  return <table><thead><tr><th>When</th><th>Where</th><th>Message</th><th>Signal</th></tr></thead>
    <tbody>{(rows || []).map((e) => <tr key={e.id}><td>{fmt(e.at)}</td><td>{e.where}</td><td className="mono">{e.message}</td><td>{e.signal_id || ''}</td></tr>)}</tbody></table>
}

function Settings() {
  const [s, reload] = useLoad('/admin/settings')
  const [msg, setMsg] = useState(null)
  if (!s) return <p>Loading…</p>
  const put = (body) => api('/admin/settings', { method: 'PUT', body }).then(() => { setMsg('Saved'); reload() }).catch((e) => setMsg(e.message))
  return (
    <div className="card">
      <p className="muted small">Every signal is BUY or SELL. Its confidence is the measured hit rate of that call on past releases of the same type, shown even when below 50%.</p>
      <Toggle label="Publish signals automatically (off = every signal waits for you in the Signals tab)" v={s.auto_publish} on={(v) => put({ auto_publish: v })} />
      <Toggle label="Notify users when research starts (6 hours before)" v={s.notify_research_started} on={(v) => put({ notify_research_started: v })} />
      <Toggle label="Notify users when a signal is published" v={s.notify_new_signal} on={(v) => put({ notify_new_signal: v })} />
      <Toggle label="Session signals: scan gold, silver, Nasdaq, oil and Bitcoin around the London / New York windows" v={s.sessions_enabled} on={(v) => put({ sessions_enabled: v })} />
      <Toggle label="Push session signals (Firebase only; phones also check every 15 minutes)" v={s.notify_session_signal} on={(v) => put({ notify_session_signal: v })} />
      {msg && <p className="note">{msg}</p>}
    </div>
  )
}

function PasswordInput(props) {
  const [show, setShow] = useState(false)
  return (
    <span className="pw">
      <input {...props} type={show ? 'text' : 'password'} />
      <button type="button" className="eye" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'} title={show ? 'Hide password' : 'Show password'}>
        {show ? '🙈' : '👁'}
      </button>
    </span>
  )
}

const Toggle = ({ label, v, on }) => <label className="toggle"><input type="checkbox" checked={!!v} onChange={(e) => on(e.target.checked)} /> {label}</label>

function Audit() {
  const [rows] = useLoad('/admin/audit')
  return <table><thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead>
    <tbody>{(rows || []).map((a, i) => <tr key={i}><td>{fmt(a.at)}</td><td>{a.actor_id ?? 'system'}</td><td>{a.action}</td><td>{a.target}</td><td className="mono small">{a.detail ? JSON.stringify(a.detail) : ''}</td></tr>)}</tbody></table>
}

function Account() {
  const [cur, setCur] = useState('')
  const [nw, setNw] = useState('')
  const [msg, setMsg] = useState(null)
  const submit = async (e) => {
    e.preventDefault()
    try {
      const r = await api('/me/password', { method: 'POST', body: { current_password: cur, new_password: nw } })
      token.set(r.token); setMsg('Password changed. Other sessions were signed out.'); setCur(''); setNw('')
    } catch (e2) { setMsg(e2.message) }
  }
  return (
    <form className="card login" onSubmit={submit}>
      <h3>Change password</h3>
      <p className="muted small">At least 10 characters, not only digits.</p>
      <PasswordInput placeholder="Current password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" />
      <PasswordInput placeholder="New password" value={nw} onChange={(e) => setNw(e.target.value)} autoComplete="new-password" />
      <button className="primary">Change password</button>
      {msg && <p className="note">{msg}</p>}
    </form>
  )
}
