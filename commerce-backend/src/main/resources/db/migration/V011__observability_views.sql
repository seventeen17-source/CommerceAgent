-- -----------------------------------------------------------------------------
-- V011 — 可观测视图：把 B1 落的两张表变成能加总的事实
--
-- 为什么是视图而不是让 Python 拉原始行：`agent.llm_calls` 每 run 只有几行，但
-- `agent.tool_executions` 已经在 30+ 条量级，以后是每条 run 十几条。分位数必须在库里算
-- （`percentile_cont`），否则就是把这些行全搬进 Python 再排序。
--
-- 为什么三个视图而不是一个宽表：它们的分组维度不同（run / purpose / tool），
-- 硬拼成一张会让每次新增维度都要重建整张宽表，而视图是零成本的。
--
-- 这里只放**事实**（能不能按这个维度加总），不放**口径**（哪些行算数、样本多少才能报 P99）。
-- 口径在 `app/trace/metrics.py`：视图一旦被第二个消费方直接查，口径就会分裂成两份。
-- -----------------------------------------------------------------------------

-- 单 run 的总账：模型侧 + 工具侧。LEFT JOIN 是刻意的——只有工具没有模型、或只有模型没有
-- 工具（比如 SAFE_STOP 在第一次模型调用前就停了）都是真实存在的 run，不能被内连接吃掉。
CREATE OR REPLACE VIEW agent.v_run_cost AS
WITH llm AS (
    SELECT run_id,
           count(*)                                        AS llm_calls,
           coalesce(sum(prompt_tokens), 0)                 AS prompt_tokens,
           coalesce(sum(completion_tokens), 0)             AS completion_tokens,
           coalesce(sum(latency_ms), 0)                    AS llm_latency_ms,
           coalesce(max(latency_ms), 0)                    AS llm_max_ms,
           count(*) FILTER (WHERE usage_source = 'UNAVAILABLE') AS unknown_usage_calls
    FROM agent.llm_calls
    GROUP BY run_id
),
tools AS (
    SELECT run_id,
           count(*)                                             AS tool_calls,
           count(*) FILTER (WHERE status <> 'SUCCESS')           AS tool_failures,
           coalesce(sum(latency_ms), 0)                          AS tool_latency_ms
    FROM agent.tool_executions
    GROUP BY run_id
)
SELECT r.run_id,
       r.status,
       coalesce(llm.llm_calls, 0)        AS llm_calls,
       coalesce(llm.prompt_tokens, 0)    AS prompt_tokens,
       coalesce(llm.completion_tokens, 0) AS completion_tokens,
       coalesce(llm.llm_latency_ms, 0)   AS llm_latency_ms,
       coalesce(llm.llm_max_ms, 0)       AS llm_max_ms,
       coalesce(llm.unknown_usage_calls, 0) AS unknown_usage_calls,
       coalesce(tools.tool_calls, 0)     AS tool_calls,
       coalesce(tools.tool_failures, 0)  AS tool_failures,
       coalesce(tools.tool_latency_ms, 0) AS tool_latency_ms
FROM agent.agent_runs r
LEFT JOIN llm ON llm.run_id = r.run_id
LEFT JOIN tools ON tools.run_id = r.run_id;

-- 按 purpose 的模型侧健康度。分位数跨全部调用，不按 run 分——"退款场景的意图识别 P99"
-- 才是能用来说话的数字，单 run 的 P99 只是那一次调用本身。
CREATE OR REPLACE VIEW agent.v_llm_purpose_health AS
SELECT purpose,
       count(*)                                                  AS calls,
       sum(prompt_tokens)                                        AS prompt_tokens,
       sum(completion_tokens)                                    AS completion_tokens,
       round(avg(prompt_tokens)::numeric, 1)                     AS avg_prompt_tokens,
       round(avg(completion_tokens)::numeric, 1)                 AS avg_completion_tokens,
       count(*) FILTER (WHERE usage_source = 'UNAVAILABLE')      AS unknown_usage_calls,
       min(latency_ms)                                           AS min_ms,
       max(latency_ms)                                           AS max_ms,
       percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms)  AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)  AS p95_ms,
       percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms)  AS p99_ms
FROM agent.llm_calls
GROUP BY purpose;

-- 工具侧健康度。失败计入分母（一次 3 秒才超时的调用也是 3 秒的成本），
-- 但单独给出 successes / failures，避免"成功率"被平均延迟盖过去。
CREATE OR REPLACE VIEW agent.v_tool_health AS
SELECT tool_name,
       count(*)                                                        AS calls,
       count(*) FILTER (WHERE status = 'SUCCESS')                      AS successes,
       count(*) FILTER (WHERE status <> 'SUCCESS')                     AS failures,
       round(avg(latency_ms)::numeric, 1)                              AS avg_ms,
       min(latency_ms)                                                 AS min_ms,
       max(latency_ms)                                                 AS max_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)        AS p95_ms,
       percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms)        AS p99_ms,
       max(created_at)                                                 AS last_seen
FROM agent.tool_executions
GROUP BY tool_name;
