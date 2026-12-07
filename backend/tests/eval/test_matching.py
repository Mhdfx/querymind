"""Execution-accuracy comparison rules (app.eval.matching)."""

from __future__ import annotations

from decimal import Decimal

from app.eval.matching import normalize_value, results_match, results_match_relaxed


def test_floats_rounded_to_two_decimals():
    assert results_match([(1.234,)], [(1.23,)])
    assert results_match([(1234567.891,)], [(1234567.89,)])
    assert not results_match([(1.24,)], [(1.23,)])


def test_half_up_rounding_like_sqlite():
    assert normalize_value(0.125) == normalize_value(0.13)
    assert normalize_value(2.675) == normalize_value(2.68)
    assert normalize_value(-0.001) == normalize_value(0)  # no negative zero


def test_int_float_decimal_and_numeric_strings_are_equal():
    assert results_match([(5,)], [(5.0,)])
    assert results_match([(Decimal("5.00"),)], [(5,)])
    assert results_match([("2024", 10)], [(2024, 10.0)])  # strftime('%Y') vs CAST(... AS INTEGER)
    assert results_match([(True,)], [(1,)])


def test_non_numeric_strings_compared_as_text():
    assert results_match([("Casablanca",)], [(" Casablanca ",)])
    assert not results_match([("Casablanca",)], [("casablanca",)])
    assert not results_match([("2024-01",)], [("2024-1",)])


def test_none_values():
    assert results_match([(None, 1)], [(None, 1)])
    assert not results_match([(None,)], [(0,)])


def test_column_order_ignored_when_counts_match():
    gold = [("Casablanca", 100.0), ("Rabat", 50.0)]
    pred = [(100.0, "Casablanca"), (50.0, "Rabat")]
    assert results_match(gold, pred)


def test_column_count_must_match():
    assert not results_match([("Casablanca", 100.0)], [("Casablanca", 100.0, 3)])
    assert not results_match([("Casablanca", 100.0)], [("Casablanca",)])
    assert not results_match(
        [], [], gold_columns=["a", "b"], pred_columns=["a"]
    )  # empty results still need the same shape


def test_row_order_ignored_unless_order_matters():
    gold = [("a", 1), ("b", 2)]
    pred = [("b", 2), ("a", 1)]
    assert results_match(gold, pred)
    assert not results_match(gold, pred, order_matters=True)
    assert results_match(gold, list(gold), order_matters=True)


def test_multiset_not_set():
    assert not results_match([("a",), ("a",), ("b",)], [("a",), ("b",), ("b",)])
    assert not results_match([("a",), ("a",)], [("a",)])


def test_row_count_must_match():
    assert not results_match([("a",)], [("a",), ("b",)])
    assert results_match([], [])


def test_sorted_tuple_per_row_can_mix_types():
    # mixed types inside a row are sortable thanks to the (rank, value) normalisation
    assert results_match([("x", None, 3.0)], [(3, "x", None)])


def test_relaxed_accepts_extra_columns():
    gold = [("Casablanca", 100.0), ("Rabat", 50.0)]
    pred = [("Casablanca", 12, 100.0), ("Rabat", 7, 50.0)]
    assert not results_match(gold, pred)
    assert results_match_relaxed(gold, pred)


def test_relaxed_keeps_row_alignment():
    gold = [("a", 1.0), ("b", 2.0)]
    # same column value multisets, but pairs are swapped -> not a match
    pred = [("a", 2.0, 0), ("b", 1.0, 0)]
    assert not results_match_relaxed(gold, pred)


def test_relaxed_handles_ambiguous_candidate_columns():
    gold = [(1, 1), (2, 3)]
    pred = [(1, 9, 1, 1), (2, 9, 2, 3)]  # col 0 and col 2 have identical values; col 3 is needed
    assert results_match_relaxed(gold, pred)


def test_relaxed_respects_order_and_row_count():
    gold = [("a", 1.0), ("b", 2.0)]
    pred = [("b", 2.0, 0), ("a", 1.0, 0)]
    assert results_match_relaxed(gold, pred)
    assert not results_match_relaxed(gold, pred, order_matters=True)
    assert not results_match_relaxed(gold, pred[:1])
    assert not results_match_relaxed([("a", 1.0)], [("a",)])  # fewer columns never match
