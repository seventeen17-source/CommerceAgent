"""The eval tool's single definition of a percentile.

Why this module exists
----------------------
Three places used to compute p95 for the same batch: ``report._percentile``,
``understanding.percentile``, and an inline expression in ``distributed._print_summary``. The first
two used ``round(q * (n - 1))``; the third used ``int(q * n)``. On a 20-sample batch that is the
19th value versus the 20th, so the console summary and the HTML report printed different numbers
under the same name for the same data. Two definitions of one metric is how "we have evidence"
quietly becomes "we have two numbers".

What this module deliberately does not do
-----------------------------------------
It does not interpolate. Nearest-rank returns a value that was actually observed, which is what a
latency report should quote; interpolation invents a latency nobody measured, and the report is then
undebuggable the first time someone tries to find that call. The trade-off is that quantiles are
coarse on small samples - which is why :func:`summary` withholds p99 below :data:`TAIL_MIN_N`
instead of printing a maximum wearing a percentile's name. That floor is 100 samples: with
nearest-rank, p99 collapses to the maximum for every n up to 51, so any smaller floor would print
the very number this module refuses to print.
"""

from __future__ import annotations

__all__ = ["TAIL_MIN_N", "format_ms", "percentile", "summary"]

#: Below this many samples, nearest-rank p99 *is* the maximum (for n <= 51 the index rounds to the
#: top observation), so the report says "n/a" rather than a number a reader would over-trust.
#: 100 is the floor the tail needs to quote an observation that is not simply the maximum.
TAIL_MIN_N = 100


def percentile(values: list[int], fraction: float) -> float | None:
    """Nearest-rank percentile of ``values``; ``None`` when there is nothing to rank.

    ``None`` rather than ``0`` because "no latency was recorded" and "the call took 0 ms" are
    different facts, and a report that prints 0 for the first one is lying quietly.
    """
    if not values:
        return None
    if not 0.0 <= fraction <= 1.0:
        raise ValueError(f"fraction must be within [0, 1], got {fraction}")
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))
    return float(ordered[index])


def summary(values: list[int], *, tail_min_n: int = TAIL_MIN_N) -> dict[str, float | int | None]:
    """``n`` plus the quantiles a latency report needs, with the tail withheld when it is noise.

    ``n`` is always present: the most common misreading of a p95 is to assume it summarises
    hundreds of calls when it summarises three.
    """
    n = len(values)
    return {
        "n": n,
        "p50": percentile(values, 0.50),
        "p90": percentile(values, 0.90),
        "p95": percentile(values, 0.95),
        "p99": percentile(values, 0.99) if n >= tail_min_n else None,
        "max": float(max(values)) if values else None,
    }


def format_ms(value: float | None) -> str:
    """Render a millisecond figure for a report cell, saying "n/a" instead of a fake "0 ms"."""
    return "n/a" if value is None else f"{value:.0f} ms"
