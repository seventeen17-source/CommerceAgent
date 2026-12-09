/**
 * The after-sales request screen (`docs/ui/ui.md` Screen 03): welcome/examples, the conversation,
 * and the evidence column.
 *
 * `CustomerConsole` keeps its behaviour: one response per run, no polling, customer-only vocabulary,
 * no invented progress. It receives the shared credential so the workspace has exactly one place to
 * paste one, and it reports the active run id upward so the progress screen can follow the same run.
 */

import { useCallback, useRef, useState } from 'react'

import { CustomerConsole } from '../chat/CustomerConsole'
import { EvidenceDrawer } from './EvidenceDrawer'
import { useIdentity } from './identityContext'
import { EmptyState } from './states'

const EXAMPLES = [
  '我的包裹物流三天没动了，我要退款',
  '东西收到了但是坏的，我要退货',
  '我要退款',
  '帮我看看我的订单',
]

export function CustomerWorkspace({
  onOpenConfig,
  onRunChange,
}: {
  onOpenConfig: () => void
  onRunChange: (runId: string) => void
}) {
  const identity = useIdentity()
  const [preset, setPreset] = useState<{ text: string; seq: number } | undefined>(undefined)
  const [busy, setBusy] = useState(false)
  const seq = useRef(0)

  const fill = useCallback((text: string) => {
    seq.current += 1
    // A fresh object per click, so clicking the same example twice still refills the box.
    setPreset({ text, seq: seq.current })
  }, [])

  return (
    <div className="ws-columns">
      <section className="ws-card">
        <div className="ws-welcome">
          <h3>说说你遇到的问题</h3>
          <p>
            用一句话描述即可。示例诉求只会填进输入框，由你确认后再发送；页面不会替你自动发起处理，
            也不会用计时器假装进度。
          </p>
          <div className="ws-examples">
            {EXAMPLES.map((example) => (
              <button key={example} type="button" className="ws-example" onClick={() => fill(example)}>
                {example}
              </button>
            ))}
          </div>
        </div>

        {identity.configured ? (
          <CustomerConsole
            token={identity.token}
            preset={preset}
            onBusyChange={setBusy}
            onRunChange={onRunChange}
          />
        ) : (
          <EmptyState
            title="还没有配置访问凭证"
            hint="打开「身份与配置」粘贴凭证后再开始。凭证只保存在当前页面内存里，本项目按设计没有登录端点。"
            action={
              <button type="button" className="ws-button ws-button-primary" onClick={onOpenConfig}>
                打开身份与配置
              </button>
            }
          />
        )}
      </section>

      <EvidenceDrawer busy={busy} />
    </div>
  )
}
