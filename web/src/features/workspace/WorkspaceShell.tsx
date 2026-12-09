/**
 * The workspace host: Sidebar + Header + Workspace, per `.specify/templates/ui/DESIGN.md`.
 *
 * Without a session it renders the login page instead of the workspace, so no screen is ever mounted
 * with an empty credential (an empty bearer is a 401 dressed up as a business answer).
 *
 * Screens are role-scoped navigation, not authorization: Java still decides what a token may read or
 * write, and the operator entries are hidden for a customer identity only so the navigation cannot
 * imply a permission the backend would refuse anyway.
 *
 * Migration notes (T087, T096 — both recorded in the devlog): `App.tsx` used to own a three-tab switch
 * and default to the internal Flow Playground; navigation and identity moved here, and the token-paste
 * box was replaced by the login page. The Playground became an internal debug entry and keeps its own
 * stylesheet and behaviour untouched.
 */

import { useMemo, useState } from 'react'

import { ApprovalCenter } from '../approval/ApprovalCenter'
import { LoginPage } from '../auth/LoginPage'
import { T016FlowPlayground } from '../validation/T016FlowPlayground'
import { CustomerWorkspace } from './CustomerWorkspace'
import { MyOrders, ServiceProgress } from './CustomerScreens'
import { MissionCenter, RunReplayScreen, SafetyCenterScreen } from './OperatorScreens'
import { useIdentity, type WorkspaceRole } from './identityContext'

type Screen =
  | 'orders'
  | 'chat'
  | 'progress'
  | 'mission'
  | 'replay'
  | 'safety'
  | 'human'
  | 'session'
  | 'playground'

const META: Record<Screen, { label: string; title: string; subtitle: string }> = {
  orders: {
    label: '我的订单',
    title: '我的订单',
    subtitle: '来自 Java 权威读模型：列表给商品摘要与状态，详情才给金额与类别，物流单独查。',
  },
  chat: {
    label: '发起售后',
    title: '发起售后',
    subtitle: '用一句话说明问题。一次响应一个结论：要么终态，要么需要你补充什么；没有轮询、没有假进度。',
  },
  progress: {
    label: '处理进度与结果',
    title: '处理进度与结果',
    subtitle: 'Run 的真实状态、核验结论与执行路径；尚未发布的结果投影与停止原因会明确标成未接入。',
  },
  mission: {
    label: 'Mission Center',
    title: 'Agent Mission Center',
    subtitle: '一个 Run 的全貌：状态、核验、六项安全边界、执行路径与证据来源。',
  },
  replay: {
    label: 'Run Replay',
    title: 'Run Replay',
    subtitle: '按真实节点回放一次执行：没走过的节点保持灰色，记录是回放而不是实时流。',
  },
  safety: {
    label: 'Safety Center',
    title: 'Safety Center',
    subtitle: '边界保护的可核对视图；跨 Run 的列表与统计在当前授权模型下不可得，页面会说明原因。',
  },
  human: {
    label: '人工协作',
    title: '人工协作（审批）',
    subtitle: 'Java 全局审批队列（APPROVER）。决策以 Java 返回为准，不做乐观更新；本页永不代客户退款。',
  },
  session: {
    label: '当前会话',
    title: '当前会话',
    subtitle: '已登录身份与退出登录。本项目没有会话持久化：凭据只在内存里，关闭标签页即失效。',
  },
  playground: {
    label: '内部调试 · Flow Playground',
    title: 'Flow Playground',
    subtitle: 'T016 起的累积调试链路，既有能力与样式保持不变。',
  },
}

const CUSTOMER_SCREENS: Screen[] = ['orders', 'chat', 'progress']
const OPERATOR_SCREENS: Screen[] = ['mission', 'replay', 'safety', 'human']

function defaultScreen(role: WorkspaceRole): Screen {
  return role === 'approver' ? 'mission' : 'chat'
}

export function WorkspaceShell() {
  const identity = useIdentity()
  const [screen, setScreen] = useState<Screen>(defaultScreen(identity.role))
  const [runId, setRunId] = useState('')

  const allowed = useMemo<Screen[]>(
    () => [
      ...(identity.role === 'approver' ? OPERATOR_SCREENS : CUSTOMER_SCREENS),
      'session',
      'playground',
    ],
    [identity.role],
  )

  // Derived during render: a customer identity must never be painted onto an operator screen first.
  const activeScreen: Screen = allowed.includes(screen) ? screen : defaultScreen(identity.role)

  if (!identity.configured) {
    return <LoginPage />
  }

  const meta = META[activeScreen]

  const renderScreen = () => {
    switch (activeScreen) {
      case 'orders':
        return <MyOrders token={identity.token} />
      case 'chat':
        return <CustomerWorkspace onOpenConfig={() => setScreen('session')} onRunChange={setRunId} />
      case 'progress':
        return <ServiceProgress token={identity.token} runId={runId} onRunIdChange={setRunId} />
      case 'mission':
        return <MissionCenter token={identity.token} runId={runId} onRunIdChange={setRunId} />
      case 'replay':
        return <RunReplayScreen token={identity.token} runId={runId} onRunIdChange={setRunId} />
      case 'safety':
        return <SafetyCenterScreen token={identity.token} runId={runId} onRunIdChange={setRunId} />
      case 'human':
        return <ApprovalCenter />
      case 'session':
        return <SessionScreen />
      case 'playground':
        return <T016FlowPlayground />
    }
  }

  return (
    <div className="ws-app">
      <aside className="ws-sidebar">
        <div className="ws-brand">
          <strong>CommerceAgent</strong>
          <span>可信售后工作台</span>
        </div>

        <nav className="ws-nav-section" aria-label="工作台导航">
          {identity.role === 'approver' ? (
            <>
              <span className="ws-nav-title">运营视角</span>
              {OPERATOR_SCREENS.map((id) => (
                <NavItem
                  key={id}
                  label={META[id].label}
                  active={id === activeScreen}
                  onClick={() => setScreen(id)}
                />
              ))}
            </>
          ) : (
            <>
              <span className="ws-nav-title">客户视角</span>
              {CUSTOMER_SCREENS.map((id) => (
                <NavItem
                  key={id}
                  label={META[id].label}
                  active={id === activeScreen}
                  onClick={() => setScreen(id)}
                />
              ))}
            </>
          )}

          <span className="ws-nav-title">通用</span>
          <NavItem
            label={META.session.label}
            active={activeScreen === 'session'}
            onClick={() => setScreen('session')}
          />
          <NavItem
            label={META.playground.label}
            active={activeScreen === 'playground'}
            onClick={() => setScreen('playground')}
          />
        </nav>

        <div className="ws-sidebar-foot">
          {identity.role === 'approver' ? '审批员' : '客户'}
          {identity.userId ? ` · ${identity.userId}` : ''}
          <br />
          入口可见性只是导航；权限由 Java 判定。
        </div>
      </aside>

      <div className="ws-main-area">
        <header className="ws-header">
          <div className="ws-header-title">
            <h1>{meta.title}</h1>
            <p>{meta.subtitle}</p>
          </div>
          <div className="ws-header-tools">
            <span className="ws-chip" data-testid="identity-chip">
              {identity.role === 'approver' ? '审批员' : '客户'}
              {identity.userId ? ` · ${identity.userId}` : ''}
            </span>
            <button type="button" className="ws-button" onClick={() => setScreen('session')}>
              当前会话
            </button>
          </div>
        </header>

        {/*
          Keyed by the identity generation: logging in as someone else remounts the surface, so a late
          response from the previous identity cannot repopulate a cleared panel.
        */}
        <main className="ws-content" key={identity.generation}>
          {renderScreen()}
        </main>
      </div>
    </div>
  )
}

function NavItem({
  label,
  active,
  onClick,
}: {
  label: string
  active: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      className={active ? 'ws-nav-item ws-nav-item-active' : 'ws-nav-item'}
      aria-current={active ? 'page' : undefined}
      onClick={onClick}
    >
      {label}
    </button>
  )
}

function SessionScreen() {
  const identity = useIdentity()

  return (
    <section className="ws-card">
      <header className="ws-card-head">
        <div className="ws-card-title">
          <span className="ws-card-kicker">SESSION</span>
          <span>当前会话</span>
        </div>
        <span className="ws-badge ws-badge-neutral">仅内存</span>
      </header>

      <div className="ws-field-grid">
        <div className="ws-field">
          <span className="ws-field-label">账号</span>
          <span className="ws-field-value">{identity.userId ?? '未知'}</span>
        </div>
        <div className="ws-field">
          <span className="ws-field-label">角色（来自数据库）</span>
          <span className="ws-field-value">
            {identity.role === 'approver' ? '审批员（APPROVER）' : '客户（CUSTOMER）'}
          </span>
        </div>
        <div className="ws-field">
          <span className="ws-field-label">凭据</span>
          <span className="ws-field-value">Bearer token（仅内存，不写入 localStorage）</span>
        </div>
      </div>

      <div className="ws-form-actions" style={{ marginTop: 14 }}>
        <button type="button" className="ws-button" onClick={() => identity.clearIdentity()}>
          退出登录
        </button>
      </div>

      <p className="ws-note">
        退出会清空当前任务、消息与草稿。身份与角色由 Java 数据库决定，权限在每次请求时重新解析；
        本项目没有会话、刷新令牌或「记住我」，真实部署的凭据应由外部身份提供方签发。
      </p>
    </section>
  )
}
