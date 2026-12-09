/**
 * Console 外壳：深色侧栏 + 密集头部 + 内容区（`design-system.md` 的 Sidebar + Header + Workspace）。
 *
 * 登录模型（2026-10-13 裁决）：**单一登录页** `#/login`，成功后按**后端返回的角色**分流 ——
 * `CUSTOMER` → `#/portal`，`APPROVER` → `#/console/mission`。页面里没有身份切换开关，换身份 = 退出后重登。
 *
 * 凭据只存内存。角色不是授权：每次请求仍由 Java 判定；本文件只决定"显示哪套导航"，
 * 越权深链显示明确文案，不静默跳转、不伪装可用。
 *
 * 开发入口刻意与产品导航分开标注：客户身份只能读**本人** Run（owner-scoped），
 * 跨 owner 的运营读取尚未实现（T098），因此 Run Replay 在客户身份下也放进「开发入口」组，而不是假装它是客户功能。
 */

import { useCallback, useEffect, useState } from 'react'

import { createRun } from './api'
import { Card, Icon } from './components'
import type { IconName } from './components'
import { RunReplay } from './pages/RunReplay'

type Role = 'CUSTOMER' | 'APPROVER' | 'UNKNOWN'
type Root = 'login' | 'portal' | 'console'
type Route = { root: Root; section: string; id: string | null }

const CONSOLE_NAV: { section: string; path: string; label: string; icon: IconName; task: string }[] = [
  { section: 'mission', path: '#/console/mission', label: 'Mission Center', icon: 'dashboard', task: 'T105' },
  { section: 'runs', path: '#/console/runs', label: 'Run Replay', icon: 'replay', task: 'T106' },
  { section: 'cases', path: '#/console/cases', label: 'Case Context', icon: 'case', task: 'T107' },
  {
    section: 'collaboration',
    path: '#/console/collaboration',
    label: 'Human Collaboration',
    icon: 'approval',
    task: 'T108',
  },
  { section: 'safety', path: '#/console/safety', label: 'Safety Center', icon: 'shield', task: 'T109' },
  {
    section: 'enterprise',
    path: '#/console/enterprise',
    label: 'Enterprise Dashboard',
    icon: 'chart',
    task: 'T105/T109',
  },
]

const PORTAL_NAV: { section: string; path: string; label: string; icon: IconName; task: string }[] = [
  { section: 'request', path: '#/portal', label: '发起售后', icon: 'portal', task: 'T088' },
  { section: 'runs', path: '#/portal/runs', label: '我的任务', icon: 'case', task: 'T089' },
]

const TITLES: Record<string, { title: string; subtitle: string }> = {
  login: { title: '登录', subtitle: '' },
  portal: { title: 'Customer Portal', subtitle: '客户提交入口：发起售后、澄清、查看处理进度与结果。' },
  mission: { title: 'Mission Center', subtitle: '企业侧运行总览；跨 owner 列表与指标由 T098 提供。' },
  runs: { title: 'Run Replay', subtitle: '一条 Run 的完整判断链：证据 → 判定 → 受控动作 → 核验。' },
  cases: { title: 'Case Context', subtitle: '业务对象与结果；执行过程回 Run Replay。' },
  collaboration: { title: 'Human Collaboration', subtitle: '人工审批队列与决策；批准不等于退款完成。' },
  safety: { title: 'Safety Center', subtitle: '失败、恢复与未知结果；未知不等于零写入。' },
  enterprise: { title: 'Enterprise Dashboard', subtitle: '可追溯运行统计；指标口径见 P07。' },
}

type Probe = 'unknown' | 'ok' | 'down'

function parseHash(): Route {
  const raw = window.location.hash.replace(/^#\/?/, '')
  const parts = raw.split('/').filter(Boolean)
  if (parts.length === 0 || parts[0] === 'login') return { root: 'login', section: 'login', id: null }
  if (parts[0] === 'portal') {
    return { root: 'portal', section: parts[1] ?? 'request', id: parts[2] ?? null }
  }
  return { root: 'console', section: parts[1] ?? 'mission', id: parts[2] ?? null }
}

function useHashRoute() {
  const [route, setRoute] = useState(parseHash)
  useEffect(() => {
    const onChange = () => setRoute(parseHash())
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}

/** 只探测"是否可达"：Java `/me` 期望 401（说明服务活着，只是没带 token）。 */
function useBackendProbe(reloadKey: number) {
  const [agent, setAgent] = useState<Probe>('unknown')
  const [java, setJava] = useState<Probe>('unknown')

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const probe = async (path: string): Promise<Probe> => {
        try {
          const response = await fetch(path)
          return response.status >= 500 || response.status === 404 ? 'down' : 'ok'
        } catch {
          return 'down'
        }
      }
      const [agentResult, javaResult] = await Promise.all([probe('/health'), probe('/commerce/me')])
      if (cancelled) return
      setAgent(agentResult)
      setJava(javaResult)
    })()
    return () => {
      cancelled = true
    }
  }, [reloadKey])

  return { agent, java }
}

function HealthChip({ label, state }: { label: string; state: Probe }) {
  const text = state === 'ok' ? '可达' : state === 'down' ? '未连接' : '探测中'
  return (
    <span className="health-chip">
      <span className={`health-dot ${state === 'ok' ? 'ok' : state === 'down' ? 'down' : ''}`} />
      {label} · {text}
    </span>
  )
}

function ForbiddenCard({ detail }: { detail: string }) {
  return (
    <Card icon="shield" kicker="FORBIDDEN" title="当前身份无此入口">
      <p className="note note-failure">{detail}</p>
      <p className="muted" style={{ marginTop: 8 }}>
        权限由 Java 每次请求判定；导航可见性只是导航。换身份请退出后重新登录。
      </p>
    </Card>
  )
}

function Placeholder({ title, task }: { title: string; task: string }) {
  return (
    <Card icon="case" kicker="NOT BUILT YET" title={title}>
      <p className="note">
        本页规格已冻结（`ui/pages.md` + `ui/console-ia.md`），实现任务为 <strong>{task}</strong>。
        这里刻意不摆假数据：没有接口就没有数字。
      </p>
    </Card>
  )
}

export function AppShell() {
  const route = useHashRoute()
  const [token, setToken] = useState('')
  const [role, setRole] = useState<Role>('UNKNOWN')
  const [account, setAccount] = useState('customer-001')
  const [password, setPassword] = useState('')
  const [tokenDraft, setTokenDraft] = useState('')
  const [loginNote, setLoginNote] = useState<string | null>(null)
  const [loggingIn, setLoggingIn] = useState(false)
  const [probeKey, setProbeKey] = useState(0)
  const [runIdDraft, setRunIdDraft] = useState(route.id ?? '')
  const [demoMessage, setDemoMessage] = useState('物流一直没有更新，希望退款')
  const [demoOrder, setDemoOrder] = useState('order-001')
  const [creating, setCreating] = useState(false)
  const [createNote, setCreateNote] = useState<string | null>(null)
  const { agent, java } = useBackendProbe(probeKey)

  const navigate = useCallback((path: string) => {
    window.location.hash = path
  }, [])

  function enter(newToken: string, newRole: Role) {
    setToken(newToken)
    setRole(newRole)
    setPassword('')
    setLoginNote(null)
    setProbeKey((value) => value + 1)
    if (newRole === 'APPROVER') navigate('#/console/mission')
    else if (newRole === 'CUSTOMER') navigate('#/portal')
    // 未知角色：停在登录页，不猜入口。
  }

  async function login() {
    setLoggingIn(true)
    setLoginNote(null)
    try {
      const response = await fetch('/commerce/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: account, password }),
      })
      if (!response.ok) {
        setLoginNote(
          response.status === 502
            ? 'Java :8080 未连接（502）。请先启动后端，或用手工 token 进入。'
            : response.status === 401 || response.status === 400
              ? '用户名或密码不正确。'
              : `登录失败（HTTP ${response.status}）。`,
        )
        return
      }
      const body = (await response.json()) as { token?: string; role?: string }
      if (!body.token) {
        setLoginNote('登录响应缺少 token 字段；请用手工 token 进入。')
        return
      }
      enter(body.token, (body.role as Role | undefined) ?? 'UNKNOWN')
      if (!body.role) setLoginNote('已拿到 token，但响应没有 role 字段，无法判定入口。')
    } catch {
      setLoginNote('无法连接后端服务，请确认 Java :8080 正在运行。')
    } finally {
      setLoggingIn(false)
    }
  }

  /** 手工 token 的退路：角色必须问 Java（`GET /api/v1/me`），不在前端硬编码。 */
  async function enterWithToken() {
    setLoginNote(null)
    const candidate = tokenDraft.trim()
    if (!candidate) return
    try {
      const response = await fetch('/commerce/me', {
        headers: { Authorization: `Bearer ${candidate}` },
      })
      if (!response.ok) {
        setLoginNote(`无法确认角色（HTTP ${response.status}）：请检查 token 与 Java :8080。`)
        return
      }
      const body = (await response.json()) as { role?: string }
      enter(candidate, (body.role as Role | undefined) ?? 'UNKNOWN')
    } catch {
      setLoginNote('无法连接后端服务，请确认 Java :8080 正在运行。')
    }
  }

  async function createDemoRun() {
    setCreating(true)
    setCreateNote(null)
    const message = demoOrder ? `关联订单：${demoOrder}\n问题：${demoMessage}` : demoMessage
    const result = await createRun(message, token)
    setCreating(false)
    if (!result.ok) {
      setCreateNote(`${result.errorCode}：${result.message}`)
      return
    }
    setCreateNote(`已创建 ${result.data.runId}（status=${result.data.status}）`)
    navigate(`#/console/runs/${result.data.runId}`)
  }

  const isOperator = role === 'APPROVER'
  const runId = route.id ?? ''

  /* ---------------- 登录页（单入口） ---------------- */
  if (!token || route.root === 'login') {
    return (
      <div className="gate">
        <div className="gate-card">
          <h1>CommerceAgent</h1>
          <p>一套登录，登录后按角色进入客户端口或企业 Console。</p>

          <div className="stack">
            <label>
              <div className="card-kicker">账号</div>
              <input
                className="input"
                style={{ width: '100%' }}
                value={account}
                onChange={(event) => setAccount(event.target.value)}
                autoComplete="username"
              />
            </label>
            <label>
              <div className="card-kicker">密码</div>
              <input
                className="input"
                style={{ width: '100%' }}
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && account.trim() && password) void login()
                }}
                autoComplete="current-password"
              />
            </label>
            <button
              type="button"
              className="btn btn-primary"
              disabled={loggingIn || !account.trim() || !password}
              onClick={() => void login()}
            >
              {loggingIn ? '登录中…' : '登录'}
            </button>
          </div>

          {loginNote && <p className="note note-failure">{loginNote}</p>}

          <p className="muted" style={{ marginTop: 16, fontSize: 12 }}>
            本地演示账号：<code>customer-001</code> / <code>approver-001</code>，密码 <code>demo1234</code>
            （由 dev fixture 播种）。角色由 Java 数据库决定；凭据只存内存，刷新即失效。
          </p>

          <details style={{ marginTop: 12 }}>
            <summary className="muted" style={{ cursor: 'pointer', fontSize: 12 }}>
              后端未起？用手工 token 进入（开发退路）
            </summary>
            <pre className="note mono" style={{ overflowX: 'auto' }}>
              cd agent-service{'\n'}
              .\.venv\Scripts\python.exe -m scripts.mint_dev_token customer-001
            </pre>
            <div className="row">
              <input
                className="input grow"
                placeholder="粘贴 Bearer token"
                value={tokenDraft}
                onChange={(event) => setTokenDraft(event.target.value)}
              />
              <button
                type="button"
                className="btn"
                disabled={!tokenDraft.trim()}
                onClick={() => void enterWithToken()}
              >
                进入
              </button>
            </div>
          </details>

          <div className="row" style={{ marginTop: 16 }}>
            <HealthChip label="Agent API :8700" state={agent} />
            <HealthChip label="Business Backend :8080" state={java} />
            <button type="button" className="btn btn-sm" onClick={() => setProbeKey((v) => v + 1)}>
              重新探测
            </button>
          </div>
        </div>
      </div>
    )
  }

  /* ---------------- 越权深链 ---------------- */
  if (route.root === 'portal' && isOperator) {
    return (
      <div className="content">
        <ForbiddenCard detail="审批员身份不能进入 Customer Portal：客户端口的写入口需要 CUSTOMER 身份。" />
      </div>
    )
  }
  if (route.root === 'console' && !isOperator && route.section !== 'runs') {
    return (
      <div className="content">
        <ForbiddenCard detail="客户身份不能进入企业 Console 的产品页面；跨 owner 读取属 T098，尚未实现。" />
      </div>
    )
  }

  const title =
    route.root === 'portal'
      ? TITLES.portal
      : (TITLES[route.section] ?? TITLES.mission)

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">CA</span>
          <span className="brand-text">
            <strong>CommerceAgent</strong>
            <span>{isOperator ? 'Agent Runtime Console' : 'Customer Portal'}</span>
          </span>
        </div>

        <nav className="nav-section" aria-label="产品导航">
          <span className="nav-title">{isOperator ? 'Console' : '客户'}</span>
          {(isOperator ? CONSOLE_NAV : PORTAL_NAV).map((item) => {
            const active = isOperator ? item.section === route.section : route.section === item.section
            return (
              <button
                key={item.path}
                type="button"
                className="nav-item"
                aria-current={active ? 'page' : undefined}
                onClick={() => {
                  if (item.section === 'runs' && runId) setRunIdDraft(runId)
                  navigate(item.path)
                }}
              >
                <Icon name={item.icon} />
                <span>{item.label}</span>
              </button>
            )
          })}
        </nav>

        <nav className="nav-section" aria-label="开发入口">
          <span className="nav-title">开发入口（非产品导航）</span>
          <button
            type="button"
            className="nav-item"
            aria-current={route.section === 'runs' ? 'page' : undefined}
            onClick={() => navigate(runId ? `#/console/runs/${runId}` : '#/console/runs')}
          >
            <Icon name="replay" />
            <span>Run Replay</span>
          </button>
          <a className="nav-item" href="/index.html">
            <Icon name="play" />
            <span>Flow Playground</span>
          </a>
        </nav>

        <div className="sidebar-foot">
          <strong>
            {role === 'APPROVER' ? '审批员' : role === 'CUSTOMER' ? '客户' : '角色未知'}
          </strong>
          <br />
          角色由 Java 判定；客户身份只能读本人 Run。
          <div className="row" style={{ marginTop: 8 }}>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setToken('')
                setRole('UNKNOWN')
                navigate('#/login')
              }}
            >
              退出
            </button>
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="header">
          <div className="header-top">
            <div>
              <h1>{title.title}</h1>
              <p>{title.subtitle}</p>
            </div>
            <div className="header-tools">
              <HealthChip label="Agent API" state={agent} />
              <HealthChip label="Business Backend" state={java} />
              <span className="badge badge-info">{role === 'UNKNOWN' ? '角色未知' : role}</span>
            </div>
          </div>
          <div className="meta-row">
            <div className="meta-item">
              <span>runId 深链</span>
              <span className="row">
                <input
                  className="input"
                  style={{ height: 32, minWidth: 240 }}
                  placeholder="粘贴 runId"
                  value={runIdDraft}
                  onChange={(event) => setRunIdDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && runIdDraft.trim()) {
                      navigate(`#/console/runs/${runIdDraft.trim()}`)
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!runIdDraft.trim()}
                  onClick={() => navigate(`#/console/runs/${runIdDraft.trim()}`)}
                >
                  打开
                </button>
              </span>
            </div>
            <div className="meta-item">
              <span>数据来源</span>
              <span>Agent /api/v1/agent + Java /api/v1</span>
            </div>
            <div className="meta-item" style={{ marginLeft: 'auto' }}>
              <span>凭据</span>
              <span>仅内存 · 关闭标签页即失效</span>
            </div>
          </div>
        </header>

        <main className="content">
          {route.section === 'runs' && (
            <Card icon="play" kicker="DEV HARNESS" title="取一条真实 Run">
              <div className="row">
                <select
                  className="input"
                  style={{ minWidth: 200 }}
                  value={demoOrder}
                  onChange={(event) => setDemoOrder(event.target.value)}
                >
                  <option value="">不带订单线索</option>
                  <option value="order-001">order-001（¥199 · 阈值内）</option>
                  <option value="order-004">order-004（¥399 · 越界）</option>
                </select>
                <input
                  className="input grow"
                  value={demoMessage}
                  onChange={(event) => setDemoMessage(event.target.value)}
                />
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={creating || !demoMessage.trim()}
                  onClick={() => void createDemoRun()}
                >
                  {creating ? '创建中…' : '创建 Run'}
                </button>
              </div>
              <p className="muted" style={{ marginTop: 8, fontSize: 12 }}>
                请求体只有 <code>message</code>，订单线索只能写在文本里。
                {!isOperator && ' 当前是客户身份：只能创建并读取**本人** Run（owner-scoped）；跨 owner 运营读取属 T098。'}
                {createNote && <strong> {createNote}</strong>}
              </p>
            </Card>
          )}

          {route.root === 'portal' ? (
            <Placeholder
              title={route.section === 'runs' ? '我的任务' : '发起售后'}
              task={route.section === 'runs' ? 'T089' : 'T088'}
            />
          ) : route.section === 'runs' ? (
            runId ? (
              <RunReplay runId={runId} token={token} />
            ) : (
              <Placeholder title="Run Replay" task="T106（在开发入口里输入 runId 或创建一条 Run）" />
            )
          ) : (
            <Placeholder
              title={TITLES[route.section]?.title ?? route.section}
              task={CONSOLE_NAV.find((item) => item.section === route.section)?.task ?? 'T105–T109'}
            />
          )}
        </main>
      </div>
    </div>
  )
}
