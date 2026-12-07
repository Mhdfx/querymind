"""Result comparison for Execution Accuracy (CONTRACT §7).

Rules (strict EX):
- values are normalised: numbers (and numeric strings such as ``'2024'``) are rounded to 2 decimals
  (half-up), booleans become 0/1, ``None`` stays ``None``, other values are compared as text;
- column names and column order are ignored, but the number of columns must match: each row is
  compared as the *sorted tuple* of its normalised values;
- rows are compared as a multiset, or as an ordered list when ``order_matters`` is true.

Relaxed EX (reported separately, not the headline metric): the prediction may contain *extra*
columns (e.g. a count next to the requested revenue) — it matches if some subset of its columns,
one per gold column, reproduces the gold result exactly.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

_NUMERIC_STR = re.compile(r"^[+-]?\d+(\.\d+)?$")
_CENT = Decimal("0.01")
MAX_ASSIGNMENTS = 5000

NormValue = tuple  # (rank, value) — rank keeps mixed types sortable


def _num(value: Decimal) -> NormValue:
    q = value.quantize(_CENT, rounding=ROUND_HALF_UP)
    if q == 0:
        q = Decimal("0.00")  # no negative zero
    return (1, q)


def normalize_value(value: Any) -> NormValue:
    if value is None:
        return (0, "")
    if isinstance(value, bool):
        return _num(Decimal(int(value)))
    if isinstance(value, int):
        return _num(Decimal(value))
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):  # NaN / inf
            return (2, repr(value))
        return _num(Decimal(repr(value)))
    if isinstance(value, Decimal):
        return _num(value)
    if isinstance(value, bytes):
        return (2, value.hex())
    text = str(value).strip()
    if _NUMERIC_STR.match(text):
        try:
            return _num(Decimal(text))
        except InvalidOperation:  # pragma: no cover - guarded by the regex
            pass
    return (2, text)


def normalize_row(row: Sequence[Any]) -> tuple[NormValue, ...]:
    """Row as the sorted tuple of its normalised values (column order ignored)."""
    return tuple(sorted(normalize_value(v) for v in row))


def _column_count(rows: Sequence[Sequence[Any]], columns: Sequence[Any] | None) -> int | None:
    if columns is not None:
        return len(columns)
    return len(rows[0]) if rows else None


def results_match(
    gold_rows: Sequence[Sequence[Any]],
    pred_rows: Sequence[Sequence[Any]],
    *,
    order_matters: bool = False,
    gold_columns: Sequence[Any] | None = None,
    pred_columns: Sequence[Any] | None = None,
) -> bool:
    """Strict execution-accuracy comparison (see module docstring)."""
    if len(gold_rows) != len(pred_rows):
        return False
    gc, pc = _column_count(gold_rows, gold_columns), _column_count(pred_rows, pred_columns)
    if gc is not None and pc is not None and gc != pc:
        return False
    if any(len(r) != gc for r in gold_rows) or any(len(r) != pc for r in pred_rows):
        return False
    g = [normalize_row(r) for r in gold_rows]
    p = [normalize_row(r) for r in pred_rows]
    if order_matters:
        return g == p
    return Counter(g) == Counter(p)


def _column_values(rows: Sequence[Sequence[Any]], j: int) -> list[NormValue]:
    return [normalize_value(r[j]) for r in rows]


def results_match_relaxed(
    gold_rows: Sequence[Sequence[Any]],
    pred_rows: Sequence[Sequence[Any]],
    *,
    order_matters: bool = False,
) -> bool:
    """Like ``results_match`` but the prediction may carry extra columns (projection match)."""
    if results_match(gold_rows, pred_rows, order_matters=order_matters):
        return True
    if len(gold_rows) != len(pred_rows) or not gold_rows:
        return False
    m, k = len(gold_rows[0]), len(pred_rows[0])
    if k <= m:
        return False
    gold_cols = [Counter(_column_values(gold_rows, j)) for j in range(m)]
    pred_cols = [Counter(_column_values(pred_rows, j)) for j in range(k)]
    candidates = [[i for i in range(k) if pred_cols[i] == gold_cols[j]] for j in range(m)]
    if any(not c for c in candidates):
        return False
    gold_norm = [tuple(normalize_value(v) for v in r) for r in gold_rows]
    pred_norm = [tuple(normalize_value(v) for v in r) for r in pred_rows]
    target = gold_norm if order_matters else Counter(gold_norm)
    tried = 0

    def search(j: int, used: tuple[int, ...]) -> bool:
        nonlocal tried
        if j == m:
            tried += 1
            proj = [tuple(r[i] for i in used) for r in pred_norm]
            return proj == target if order_matters else Counter(proj) == target
        for i in candidates[j]:
            if i in used or tried >= MAX_ASSIGNMENTS:
                continue
            if search(j + 1, (*used, i)):
                return True
        return False

    return search(0, ())
