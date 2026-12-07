"""Masking of sensitive columns and rule-based chart choice."""
from __future__ import annotations

from app.ai.charts import choose_chart
from app.ai.contracts import ResultColumn, SecurityPolicy
from app.ai.guard import guard_sql
from app.ai.masking import apply_masking, mask_value

from .conftest import METIER


def _mask(sql: str, cols: list[str], rows: list[list], policy: SecurityPolicy = METIER):
    g = guard_sql(sql, "sqlite", policy)
    rc = [ResultColumn(name=c, type="text") for c in cols]
    return apply_masking(rc, rows, g.expression, policy, g.tables)


def test_mask_value_shapes() -> None:
    assert mask_value("karim.alaoui@gmail.com") == "k***@gmail.com"
    phone = mask_value("0612345678")
    assert phone.startswith("06") and phone.endswith("78") and "*" in phone and "1234" not in phone
    assert mask_value(None) is None
    assert mask_value(12000) == "***"
    assert "BE123456" != mask_value("BE123456")


def test_direct_columns_masked() -> None:
    cols, rows, masked = _mask("SELECT nom, email, telephone FROM clients", ["nom", "email", "telephone"],
                               [["Karim", "karim@x.ma", "0612345678"]])
    assert masked == ["email", "telephone"]
    assert rows[0][0] == "Karim" and rows[0][1] == "k***@x.ma"


def test_aliased_and_derived_columns_masked() -> None:
    _, rows, masked = _mask("SELECT nom, email AS contact FROM clients", ["nom", "contact"], [["A", "a@b.ma"]])
    assert masked == ["contact"]
    _, rows, masked = _mask("SELECT UPPER(cin) AS id_card FROM clients", ["id_card"], [["BE123456"]])
    assert masked == ["id_card"]
    _, rows, masked = _mask("SELECT t.e FROM (SELECT email AS e FROM clients) t", ["e"], [["a@b.ma"]])
    assert masked == ["e"]


def test_count_of_sensitive_column_not_masked() -> None:
    _, rows, masked = _mask("SELECT COUNT(email) AS nb FROM clients", ["nb"], [[4]])
    assert masked == [] and rows == [[4]]


def test_admin_sees_everything() -> None:
    _, rows, masked = _mask("SELECT email FROM clients", ["email"], [["a@b.ma"]], SecurityPolicy(role="admin"))
    assert masked == [] and rows == [["a@b.ma"]]


def test_mask_only_when_table_used() -> None:
    _, rows, masked = _mask("SELECT nom AS email FROM villes", ["email"], [["Rabat"]])
    # column literally named like a sensitive one but coming from another table: not masked
    assert masked == [] and rows == [["Rabat"]]


# ---------------------------------------------------------------- charts
def C(name: str, t: str) -> ResultColumn:
    return ResultColumn(name=name, type=t)  # type: ignore[arg-type]


def test_kpi() -> None:
    assert choose_chart([C("ca", "number")], [[123.0]]).type == "kpi"
    spec = choose_chart([C("commercial", "text"), C("ca", "number")], [["Ali", 10.0]])
    assert spec.type == "kpi" and spec.x == "commercial"


def test_line_for_months() -> None:
    rows = [[f"2024-{m:02d}", m * 10.0] for m in range(1, 13)]
    spec = choose_chart([C("mois", "text"), C("ca", "number")], rows, "Monthly revenue trend in 2024")
    assert spec.type == "line" and spec.x == "mois" and spec.y == ["ca"]
    spec = choose_chart([C("d", "date"), C("n", "number")], [["2024-01-01", 1], ["2024-01-02", 2]])
    assert spec.type == "line"


def test_bar_and_pie() -> None:
    rows = [["Casablanca", 50.0], ["Rabat", 20.0], ["Fès", 10.0]]
    assert choose_chart([C("ville", "text"), C("ca", "number")], rows, "CA par ville").type == "bar"
    spec = choose_chart([C("canal", "text"), C("ca", "number")], rows, "Répartition du CA par canal")
    assert spec.type == "pie"
    many = [[f"p{i}", float(i)] for i in range(12)]
    assert choose_chart([C("p", "text"), C("ca", "number")], many, "répartition par produit").type == "bar"


def test_grouped_bar_for_comparison() -> None:
    spec = choose_chart([C("ville", "text"), C("ca_t3_2025", "number"), C("ca_t3_2024", "number")],
                        [["Casa", 2.0, 1.0], ["Rabat", 1.0, 0.5]])
    assert spec.type == "bar" and spec.y == ["ca_t3_2025", "ca_t3_2024"]


def test_map_when_coordinates() -> None:
    spec = choose_chart([C("ville", "text"), C("latitude", "number"), C("longitude", "number"), C("ca", "number")],
                        [["Casa", 33.5, -7.6, 10.0], ["Rabat", 34.0, -6.8, 5.0]])
    assert spec.type == "map" and spec.y == ["ca"]


def test_scatter_and_table() -> None:
    rows = [[float(i), float(i * 2)] for i in range(5)]
    assert choose_chart([C("prix", "number"), C("quantite", "number")], rows).type == "scatter"
    assert choose_chart([C("nom", "text"), C("email", "text")], [["a", "b"], ["c", "d"]]).type == "table"
    assert choose_chart([C("x", "number")], []).type == "table"
