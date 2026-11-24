-- -----------------------------------------------------------------------------
-- V010 — agent.llm_calls：一次模型调用一行
--
-- 为什么需要这张表：工具侧已经有 `agent.tool_executions`，模型侧一行都没有。于是
--   * "这条 run 花了多少 token" 只能估；
--   * "把上下文从全量改成选择性传之后省了多少" 无法证明；
--   * 模型调用的 P99 延迟无从计算。
--
-- 计量必须落在**产生点**：token 的真实值只有 provider 返回 `usage` 时才算数。事后按字符数
-- 估算，在中文 prompt 和工具形状的 JSON 上会偏到不可用；而一个"估算出来的成本"会被当真，
-- 比没有成本更糟。因此 `usage_source` 是必填列，不是可空列。
--
-- 为什么 token 两列与 `usage_source` 成对约束：让 token 列单独允许 NULL，会把"provider 没
-- 回 usage"和"回了 usage=0"混成一个值。前者要补测，后者是真实的零成本，在报表里含义相反。
--
-- 为什么没有 step_index：模型调用发生在节点内部，节点没有稳定的 step 语义（同一个节点可能
-- 调用多次，approval 与 write 路径尤其如此）。归属由 `run_id + purpose` 表达；等到真有按
-- step 聚合的消费方再加，而不是现在先造一个填不准的列。
--
-- 本表不参与授权：它记录成本，`agent_runs.status` 仍然是唯一的生命周期事实。
-- -----------------------------------------------------------------------------

CREATE TABLE agent.llm_calls (
    llm_call_id       BIGSERIAL   PRIMARY KEY,
    run_id            UUID        NOT NULL
                      REFERENCES agent.agent_runs (run_id) ON DELETE CASCADE,
    purpose           TEXT        NOT NULL
                      CHECK (purpose IN ('REQUEST_UNDERSTANDING', 'EVIDENCE_ROUTING')),
    model_name        TEXT        NOT NULL CHECK (length(model_name) BETWEEN 1 AND 128),
    prompt_tokens     INTEGER     CHECK (prompt_tokens IS NULL OR prompt_tokens >= 0),
    completion_tokens INTEGER     CHECK (completion_tokens IS NULL OR completion_tokens >= 0),
    latency_ms        BIGINT      NOT NULL CHECK (latency_ms >= 0),
    usage_source      TEXT        NOT NULL CHECK (usage_source IN ('PROVIDER', 'UNAVAILABLE')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_llm_calls_usage_pairing CHECK (
        (usage_source = 'UNAVAILABLE')
        = (prompt_tokens IS NULL AND completion_tokens IS NULL)
    )
);

-- 按 run 出成本，按时间做保留策略；两列方向相反，所以是两个索引而不是一个复合索引。
CREATE INDEX idx_llm_calls_run_created ON agent.llm_calls (run_id, created_at);
CREATE INDEX idx_llm_calls_created ON agent.llm_calls (created_at);
