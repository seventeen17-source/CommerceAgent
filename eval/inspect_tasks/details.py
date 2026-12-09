"""Read-only Agent diagnostics and readable Inspect transcript sections.

Never drives a run, resets fixtures, calls a model, or changes a business grade.
The existing /trace API exposes state transitions and tool summaries, not model prompts.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

VIEW_FIELDS = (
    "runId",
    "status",
    "intent",
    "resolvedOrderId",
    "currentNode",
    "nextAction",
    "stepCount",
    "finalMessage",
    "errorCode",
    "version",
    "verificationStatus",
    "verifiedRefundRequestId",
)
TRACE_FIELDS = (
    "eventType",
    "node",
    "toolName",
    "status",
    "errorCode",
    "latencyMs",
    "summary",
    "timestamp",
)
DETAILS_KEY = "commerce_agent_details"
SOURCE_PREFIX = "CommerceAgent / "


def collect_details(case: dict[str, Any], run_ids: tuple[str, ...]) -> dict[str, Any]:
    """Read existing owner-scoped runs; partial failures remain diagnostic data."""
    import runner

    result: dict[str, Any] = {
        "observed_at": datetime.now(UTC).isoformat(),
        "runs": [],
        "errors": [],
        "source": "GET existing Agent Run and Trace; read-time snapshots",
    }
    if not run_ids:
        return result
    try:
        token = runner.mint_token(case["user"])
        with httpx.Client(timeout=10, trust_env=False) as client:
            for run_id in dict.fromkeys(run_ids):
                item: dict[str, Any] = {"run_id": run_id, "view": None, "events": [], "errors": []}
                result["runs"].append(item)
                url = f"{runner.AGENT_BASE}/runs/{quote(run_id, safe='')}"
                for suffix, key in (("", "view"), ("/trace", "events")):
                    try:
                        response = client.get(
                            url + suffix, headers={"Authorization": f"Bearer {token}"}
                        )
                        if response.status_code != 200:
                            item["errors"].append(f"{key}: HTTP {response.status_code}")
                            continue
                        data = response.json()
                        if key == "view":
                            if not isinstance(data, dict) or data.get("runId") != run_id:
                                raise ValueError("unexpected Run response")
                            view = {field: data[field] for field in VIEW_FIELDS if field in data}
                            clarification = data.get("clarification")
                            if isinstance(clarification, dict):
                                view["clarification"] = {
                                    field: clarification[field]
                                    for field in ("kind", "candidateOrderIds")
                                    if field in clarification
                                }
                            item[key] = view
                        else:
                            if not isinstance(data, list) or any(
                                not isinstance(e, dict) for e in data
                            ):
                                raise ValueError("unexpected Trace response")
                            item[key] = [
                                {field: event[field] for field in TRACE_FIELDS if field in event}
                                for event in data
                            ]
                    except Exception as exc:
                        item["errors"].append(f"{key}: {type(exc).__name__}")
    except Exception as exc:
        # Never persist credential/provider exception messages or let diagnostics alter grading.
        result["errors"].append(type(exc).__name__)
    return result


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def detail_sections(
    case: dict[str, Any], observed: dict[str, Any], details: dict[str, Any]
) -> list[tuple[str, str]]:
    """Use Info events so the evidence appears in TRANSCRIPT, not only in hidden metadata."""
    case_info = {
        "caseId": case.get("scenarioId") or case.get("caseId"),
        "request": case.get("request"),
        "turns": case.get("turns", []),
        "expected": case.get("expect", {}),
        "asserted_order_id": case.get("orderId"),
    }
    sections = [
        (
            "01 测试用例与预期",
            "asserted_order_id 是核对对象，不代表发给 Agent 的输入。\n" + _json(case_info),
        ),
        (
            "02 执行时的实际结果",
            _json(
                {
                    "business_result": observed.get("kind"),
                    "failure_or_pass_reason": observed.get("detail"),
                    "status": observed.get("status"),
                    "agent_reply": observed.get("reply"),
                    "agent_tokens": observed.get("usage"),
                    "observed_business_facts": observed.get("judge_facts"),
                }
            ),
        ),
    ]
    note = (
        f"读取时间：{details.get('observed_at', '未采集')}。以下是 Run 查询时的快照，"
        "旧 Run 若已继续执行，可能与上方评测时结果不同。\n"
        "Trace 仅含节点流转与工具摘要；未采集模型原始响应、工具参数或完整多轮对话。\n"
    )
    sections.append(
        (
            "03 Agent 意图与追问原因",
            note
            + _json(
                [
                    {
                        "run_id": run.get("run_id"),
                        "view": run.get("view"),
                        "errors": run.get("errors", []),
                    }
                    for run in details.get("runs", [])
                ]
            ),
        )
    )
    lines = ["来自 Agent /trace 的历史记录；下列时间是原事件时间，非本次导入耗时。"]
    for run in details.get("runs", []):
        lines.append(f"\nRun {run.get('run_id')}")
        events = run.get("events", [])
        if not events:
            lines.append("未取得轨迹事件；不能据此断言 Agent 没有执行。")
        for index, event in enumerate(events, 1):
            lines.append(
                f"{index}. "
                + " | ".join(
                    f"{field}={event[field]}"
                    for field in TRACE_FIELDS
                    if event.get(field) is not None
                )
            )
        if run.get("errors"):
            lines.append("读取问题：" + "; ".join(run["errors"]))
    if details.get("errors"):
        lines.append("详情缺失：" + "; ".join(details["errors"]))
    sections.append(("04 Agent 节点与工具轨迹", "\n".join(lines)))
    return sections
