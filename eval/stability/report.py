"""Turn eval results into a page someone will actually look at.

The markdown report is for diffing in a terminal; this is for the question a person asks while
watching a batch run: which cases are red, how slow is the slow one, and what did the model actually
say. It is generated from the same in-memory results as the markdown, so the two cannot disagree.

No template engine and no build step: one string, inline styles, no external assets. A report that
needs npm to open is a report nobody opens.
"""

from __future__ import annotations

import html
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from metrics import format_ms, summary

__all__ = ["build_cases", "build_cases_from_records", "write_report"]

_STYLE = """
:root { --ink:#1f2328; --muted:#656d76; --line:#d0d7de; --bg:#f6f8fa; --ok:#1a7f37; --bad:#cf222e; }
* { box-sizing: border-box; }
body { margin:0; padding:32px; font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
       color:var(--ink); background:#fff; max-width:1120px; margin:0 auto; }
h1 { font-size:20px; margin:0 0 4px; }
h2 { font-size:15px; margin:32px 0 8px; padding-left:8px; border-left:3px solid #2f81f7; }
.meta { color:var(--muted); font-size:12px; }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
         gap:12px; margin-top:20px; }
.card { border:1px solid var(--line); border-radius:8px; padding:12px 14px; }
.card .label { color:var(--muted); font-size:12px; }
.card .value { font-size:22px; font-weight:600; font-variant-numeric:tabular-nums; }
table { border-collapse:collapse; width:100%; font-size:13px; }
th,td { border-bottom:1px solid var(--line); padding:8px 10px; text-align:left;
        vertical-align:top; }
th { background:var(--bg); font-weight:600; position:sticky; top:0; }
td.num { font-variant-numeric:tabular-nums; white-space:nowrap; }
.bar { height:6px; background:#2f81f7; border-radius:3px; min-width:2px; }
.bar-wrap { width:120px; background:#eaeef2; border-radius:3px; }
.pass { color:var(--ok); font-weight:600; }
.fail { color:var(--bad); font-weight:600; }
code { background:var(--bg); padding:1px 4px; border-radius:4px; font-size:12px; }
pre { background:var(--bg); padding:10px; border-radius:6px; overflow:auto; font-size:12px; }
.failure { border:1px solid var(--line); border-left:3px solid var(--bad); border-radius:6px;
           padding:12px 14px; margin-bottom:12px; }
.failure h3 { margin:0 0 8px; font-size:14px; }
.kv { color:var(--muted); font-size:12px; }
"""

_AUTO_REFRESH = '<meta http-equiv="refresh" content="{seconds}">'


def _case_dict(
    *,
    scenario_id: str,
    request: str,
    expect: dict[str, Any],
    passed: int,
    total: int,
    latencies: list[int],
    failures: list[dict[str, Any]],
) -> dict[str, Any]:
    stats = summary(latencies)
    return {
        "scenarioId": scenario_id,
        "request": request,
        "expect": expect,
        "passed": passed,
        "total": total,
        "rate": (passed / total) if total else 0.0,
        "n": stats["n"],
        "p50": stats["p50"],
        "p90": stats["p90"],
        "p95": stats["p95"],
        "p99": stats["p99"],
        "max": stats["max"],
        "failures": failures,
    }


def build_cases(results: list[Any]) -> list[dict[str, Any]]:
    """Normalise the runner's ``CaseResult`` objects into a report-friendly shape.

    Accepts objects with ``scenario_id`` / ``request`` / ``expect`` / ``passed`` / ``total`` /
    ``rate`` / ``latencies()`` / ``failures()`` so both runners can feed the same renderer.
    """
    cases: list[dict[str, Any]] = []
    for result in results:
        failures = [
            {
                "output": observation.output,
                "error": observation.error,
                "raw": observation.usage.raw_content if observation.usage else None,
            }
            for observation in result.failures()
        ]
        cases.append(
            _case_dict(
                scenario_id=result.scenario_id,
                request=result.request,
                expect=result.expect,
                passed=result.passed,
                total=result.total,
                latencies=result.latencies(),
                failures=failures,
            )
        )
    return cases


def build_cases_from_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same shape, built from the queue workers' result records.

    The queue stores one record per attempt, so grouping and counting happen here - which is exactly
    why both runners must feed the same renderer: the counting has to be defined once.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(record["scenarioId"], []).append(record)

    cases: list[dict[str, Any]] = []
    for scenario_id, items in sorted(grouped.items()):
        first = items[0]
        failures = [
            {
                "output": item["output"],
                "error": item["error"],
                "raw": (item.get("usage") or {}).get("raw"),
            }
            for item in items
            if not item["passed"]
        ]
        latencies = [
            item["usage"]["latencyMs"]
            for item in items
            if item.get("usage") and item["usage"].get("latencyMs") is not None
        ]
        cases.append(
            _case_dict(
                scenario_id=scenario_id,
                request=first["request"],
                expect=first["expect"],
                passed=sum(1 for item in items if item["passed"]),
                total=len(items),
                latencies=latencies,
                failures=failures,
            )
        )
    return cases


def _card(label: str, value: str) -> str:
    return (
        f'<div class="card"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{html.escape(value)}</div></div>'
    )


def write_report(
    path: Path,
    *,
    cases: list[dict[str, Any]],
    model: str,
    dataset: str,
    detail: str,
    refresh_seconds: int = 0,
) -> None:
    """Write the page. Rewritten on every run, so it always matches the run it describes."""
    total = sum(case["total"] for case in cases)
    passed = sum(case["passed"] for case in cases)
    samples = sum(case["n"] for case in cases)
    rate = (passed / total * 100) if total else 0.0
    worst_p95 = max((case["p95"] for case in cases if case["p95"] is not None), default=None)
    slowest = max((case["p95"] or 0) for case in cases) or 1
    generated = datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")

    refresh = _AUTO_REFRESH.format(seconds=refresh_seconds) if refresh_seconds > 0 else ""
    rows = []
    for index, case in enumerate(cases, start=1):
        ok = case["rate"] == 1.0
        mark = "pass" if ok else "fail"
        bar = int((case["p95"] or 0) / slowest * 100)
        rows.append(
            f"<tr><td class='num'>{index}</td>"
            f"<td><code>{html.escape(case['scenarioId'])}</code></td>"
            f"<td>{html.escape(case['request'])}</td>"
            f"<td><code>{html.escape(json.dumps(case['expect'], ensure_ascii=False))}</code></td>"
            f"<td class='num {mark}'>{case['passed']}/{case['total']}</td>"
            f"<td class='num'>{case['n']}</td>"
            f"<td><div class='bar-wrap'><div class='bar' style='width:{bar}%'></div></div></td>"
            f"<td class='num'>{format_ms(case['p50'])} / {format_ms(case['p95'])}</td>"
            f"<td class='num'>{format_ms(case['p99'])}</td>"
            f"</tr>"
        )

    failures = [case for case in cases if case["failures"]]
    failure_blocks = []
    for case in failures:
        for failure in case["failures"]:
            raw = (
                f"<div class='kv'>模型原话</div><pre>{html.escape(failure['raw'])}</pre>"
                if failure.get("raw")
                else ""
            )
            error = (
                f"<div class='kv'>错误</div><pre>{html.escape(failure['error'])}</pre>"
                if failure.get("error")
                else ""
            )
            expected = html.escape(json.dumps(case["expect"], ensure_ascii=False))
            actual = html.escape(json.dumps(failure["output"], ensure_ascii=False))
            failure_blocks.append(
                f"<div class='failure'><h3>{html.escape(case['scenarioId'])}"
                f"（{case['passed']}/{case['total']}）</h3>"
                f"<div class='kv'>请求</div><div>{html.escape(case['request'])}</div>"
                f"<div class='kv'>期望</div><pre>{expected}</pre>"
                f"<div class='kv'>实际</div><pre>{actual}</pre>"
                f"{raw}{error}</div>"
            )

    cards = "".join(
        [
            _card("通过率", f"{rate:.1f}%"),
            _card("通过 / 总数", f"{passed}/{total}"),
            _card("用例数", str(len(cases))),
            _card("样本数（每用例次数）", str(samples)),
            _card("最慢用例 p95", format_ms(worst_p95)),
        ]
    )

    document = f"""<!doctype html>
<html lang="zh"><head><meta charset="utf-8">{refresh}
<title>意图识别评测 · CommerceAgent</title><style>{_STYLE}</style></head><body>
<h1>意图识别评测</h1>
<div class="meta">{html.escape(generated)} · 模型 <code>{html.escape(model)}</code> ·
{html.escape(detail)} · 数据集 <code>{html.escape(dataset)}</code></div>

<div class="cards">
{cards}
</div>

<h2>用例明细</h2>
<table><thead><tr><th>#</th><th>case</th><th>请求</th><th>期望</th><th>通过</th><th>n</th>
<th>延迟</th><th>p50 / p95</th><th>p99</th></tr></thead><tbody>
{"".join(rows)}
</tbody></table>
<p class="meta">p99 在 n &lt; 100 时显示 n/a：nearest-rank 下它接近最大值，印出来会误导。</p>

<h2>失败明细（{len(failure_blocks)} 条）</h2>
{"".join(failure_blocks) or '<p class="meta">本次运行没有失败用例。</p>'}
</body></html>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding="utf-8")
