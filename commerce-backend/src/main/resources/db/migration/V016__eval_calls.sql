-- -----------------------------------------------------------------------------
-- V016 — 评测调用单独一张表
--
-- 评测跑批的模型调用目前**不落库**：它们在内存里算完就没了。于是"这两天延迟为什么高"
-- 这种问题只能靠手动跑两次来对比，给不出曲线；而 app 的 `agent.llm_calls` 里只有真实
-- run，样本太少（18 条）。
--
-- 为什么不复用 `llm_calls`：那张表挂在 `run_id` 上，而评测没有 run、没有 checkpoint、
-- 没有用户。硬塞进去要么造一个假 run（外键逼着造假数据），要么让以后每条查询都加
-- `where source = 'APP'`——两种都是把两件不同的东西塞进一个模型。
--
-- 字段刻意与 `llm_calls` 对齐（token / 延迟 / 传输错误 / 请求字节），这样两张表可以
-- 用同一套分析思路，但生命周期互不干扰。
-- -----------------------------------------------------------------------------

CREATE TABLE agent.eval_calls (
    eval_call_id      BIGSERIAL   PRIMARY KEY,
    batch_id          TEXT        NOT NULL,
    dataset           TEXT        NOT NULL,
    scenario_id       TEXT        NOT NULL,
    attempt           INTEGER     NOT NULL CHECK (attempt >= 1),
    model_name        TEXT        NOT NULL,
    prompt_tokens     INTEGER     CHECK (prompt_tokens IS NULL OR prompt_tokens >= 0),
    completion_tokens INTEGER     CHECK (completion_tokens IS NULL OR completion_tokens >= 0),
    latency_ms        BIGINT      NOT NULL CHECK (latency_ms >= 0),
    usage_source      TEXT        NOT NULL CHECK (usage_source IN ('PROVIDER', 'UNAVAILABLE')),
    transport_error   TEXT,
    http_status       INTEGER     CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    parse_error       TEXT,
    raw_content       TEXT,
    request_sha256    TEXT,
    request_chars     INTEGER,
    request_utf8_bytes INTEGER,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 按时间看趋势；按批次排障；按场景比较。
CREATE INDEX idx_eval_calls_created ON agent.eval_calls (created_at);
CREATE INDEX idx_eval_calls_batch ON agent.eval_calls (batch_id);
CREATE INDEX idx_eval_calls_scenario ON agent.eval_calls (dataset, scenario_id);
