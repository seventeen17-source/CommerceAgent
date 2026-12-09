/**
 * Login page (T096). The product surface no longer asks anyone to paste a token.
 *
 * Design: the split layout and field styling come from the design-system tokens in `workspace.css`
 * (`ws-login*` classes), matching the enterprise direction in
 * `.specify/templates/ui/DESIGN.md` — light neutral surfaces, one blue primary action, no sci-fi
 * chrome. The left panel states what the platform does; the right panel is the only thing a user
 * interacts with.
 *
 * Deliberate choices:
 *  - One message for every credential failure. The backend already refuses to distinguish them; the
 *    page must not invent a nicer explanation ("no such user") in the browser.
 *  - No "remember me". There is no session and no persistent token store in this project: the
 *    credential lives in memory and dies with the tab. Offering the checkbox would be a lie.
 *  - The demo credential is printed on the page *as a local demo credential*, because that is what it
 *    is (seeded by the dev fixture loader). It is not presented as a product feature.
 */

import { useState } from 'react'

import { useIdentity, type WorkspaceRole } from '../workspace/identityContext'
import { login } from './api'

function roleOf(wireRole: string): WorkspaceRole {
  // Only two navigations exist. Anything else keeps the customer workspace, and Java still decides
  // what the token may actually read — a mapping mistake here cannot grant a permission.
  return wireRole === 'APPROVER' ? 'approver' : 'customer'
}

export function LoginPage() {
  const identity = useIdentity()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit() {
    if (busy) return
    if (!username.trim() || !password) {
      setError('请填写用户名和密码。')
      return
    }
    setBusy(true)
    setError('')
    const result = await login(username.trim(), password)
    if (result.ok) {
      identity.setIdentity({
        role: roleOf(result.data.role),
        token: result.data.token,
        userId: result.data.userId,
      })
    } else {
      setError(result.message)
    }
    setBusy(false)
  }

  return (
    <div className="ws-login">
      <aside className="ws-login-aside">
        <div className="ws-login-brand">
          <strong>CommerceAgent</strong>
          <span>可信售后工作台</span>
        </div>
        <ul className="ws-login-points">
          <li>
            <strong>Agent 执行过程可见</strong>
            <span>真实节点、工具调用与耗时，来自 Run 的持久化记录。</span>
          </li>
          <li>
            <strong>安全边界可核对</strong>
            <span>归属、资格、金额、审批、重复写防护、写后核验逐项给出结论或「未检查」。</span>
          </li>
          <li>
            <strong>结果以权威确认为准</strong>
            <span>流程结束不等于写入成功；是否成功看核验结论。</span>
          </li>
        </ul>
      </aside>

      <main className="ws-login-main">
        <form
          className="ws-login-card"
          onSubmit={(event) => {
            event.preventDefault()
            void submit()
          }}
        >
          <h1>登录</h1>
          <p className="ws-login-intro">使用后端权威账号登录；身份与角色由 Java 数据库决定。</p>

          <label htmlFor="ws-login-username">用户名</label>
          <input
            id="ws-login-username"
            value={username}
            autoComplete="username"
            autoFocus
            onChange={(event) => setUsername(event.target.value)}
          />

          <label htmlFor="ws-login-password">密码</label>
          <div className="ws-login-password">
            <input
              id="ws-login-password"
              type={showPassword ? 'text' : 'password'}
              value={password}
              autoComplete="current-password"
              onChange={(event) => setPassword(event.target.value)}
            />
            <button
              type="button"
              className="ws-login-toggle"
              aria-pressed={showPassword}
              onClick={() => setShowPassword((value) => !value)}
            >
              {showPassword ? '隐藏' : '显示'}
            </button>
          </div>

          {error ? (
            <p className="ws-login-error" role="alert">
              {error}
            </p>
          ) : null}

          <button type="submit" className="ws-login-submit" disabled={busy}>
            {busy ? '正在登录…' : '登录'}
          </button>

          <p className="ws-login-note">
            本项目没有注册、找回密码、会话或「记住我」：凭据只保存在当前页面内存里，关闭标签页即失效。
            真实部署的凭据应由外部身份提供方签发。
          </p>

          <p className="ws-login-demo">
            本地演示账号（由 dev fixture 播种）：<code>customer-001</code> / <code>approver-001</code>
            ，密码 <code>demo1234</code>
          </p>
        </form>
      </main>
    </div>
  )
}
