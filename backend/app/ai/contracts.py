"""Shared contracts between the core API (app.api / app.db) and the stateless AI engine (app.ai).

Owned by the lead. See CONTRACT.md §4 and §6. Do not rename fields: the frontend depends on them.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Dialect = Literal["sqlite", "postgresql", "mysql"]
Role = Literal["admin", "analyst", "metier"]
Language = Literal["fr", "en", "darija"]
Intent = Literal["data", "off_topic", "clarification", "greeting"]
Status = Literal["ok", "clarification", "off_topic", "error"]
ChartType = Literal["bar", "line", "pie", "kpi", "table", "scatter", "map"]


# ---------- data sources & schema ----------

class DataSourceInfo(BaseModel):
    id: int
    name: str
    dialect: Dialect
    url: str  # SQLAlchemy URL; for sqlite: sqlite:///absolute/or/relative/path.sqlite


class ColumnInfo(BaseModel):
    name: str
    type: str
    nullable: bool = True
    primary_key: bool = False
    foreign_key: str | None = None  # "table.column"
    sample_values: list[Any] = Field(default_factory=list)


class TableInfo(BaseModel):
    name: str
    columns: list[ColumnInfo]
    row_count: int | None = None


class SchemaInfo(BaseModel):
    dialect: Dialect
    tables: list[TableInfo]


class TableDoc(BaseModel):
    """Semantic dictionary entry (F1.4): business description of a table and its columns."""
    description: str
    columns: dict[str, str] = Field(default_factory=dict)
    validated: bool = False


class GlossaryTerm(BaseModel):
    term: str
    definition: str
    sql_hint: str | None = None


class FewShotExample(BaseModel):
    question: str
    sql: str


# ---------- security ----------

class SecurityPolicy(BaseModel):
    role: Role
    allowed_tables: list[str] | None = None  # None = all tables
    hidden_columns: dict[str, list[str]] = Field(default_factory=dict)  # table -> columns forbidden in SQL
    masked_columns: dict[str, list[str]] = Field(default_factory=dict)  # table -> columns masked in results
    max_rows: int = 1000
    timeout_s: float = 10.0


# ---------- LLM ----------

class LLMSettings(BaseModel):
    provider: Literal["demo", "anthropic", "ollama"] = "demo"
    model: str = "demo"
    fast_model: str | None = None  # cheaper model for routing / explanations; None = same as model


# ---------- ask ----------

class Turn(BaseModel):
    """One previous exchange in the conversation (for follow-up questions, F2.6)."""
    question: str
    sql: str | None = None
    summary: str | None = None


class AskContext(BaseModel):
    question: str
    datasource: DataSourceInfo
    policy: SecurityPolicy
    llm: LLMSettings
    history: list[Turn] = Field(default_factory=list)
    glossary: list[GlossaryTerm] = Field(default_factory=list)
    dictionary: dict[str, TableDoc] = Field(default_factory=dict)
    examples: list[FewShotExample] = Field(default_factory=list)  # validated pairs (F7.3)
    ui_language: Literal["fr", "en"] = "fr"


class ResultColumn(BaseModel):
    name: str
    type: Literal["text", "number", "date"]


class ChartSpec(BaseModel):
    type: ChartType
    x: str | None = None
    y: list[str] = Field(default_factory=list)
    series: str | None = None
    title: str | None = None


class Insight(BaseModel):
    kind: Literal["peak", "drop", "anomaly", "trend"]
    text: str


class QueryResult(BaseModel):
    columns: list[ResultColumn]
    rows: list[list[Any]]
    row_count: int
    truncated: bool = False
    masked_columns: list[str] = Field(default_factory=list)
    sql: str  # the SQL actually executed (after LIMIT injection)


class AskResult(BaseModel):
    status: Status
    question: str
    language: Language = "fr"
    intent: Intent = "data"
    sql: str | None = None
    sql_explanation: str | None = None
    columns: list[ResultColumn] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    chart: ChartSpec | None = None
    summary: str | None = None
    follow_ups: list[str] = Field(default_factory=list)
    insights: list[Insight] = Field(default_factory=list)
    confidence: float = 0.0
    attempts: int = 0
    tables_used: list[str] = Field(default_factory=list)
    masked_columns: list[str] = Field(default_factory=list)
    clarification_question: str | None = None
    error: str | None = None
    latency_ms: int = 0
    tokens: dict[str, int] = Field(default_factory=lambda: {"input": 0, "output": 0})
    provider: str = "demo"
    model: str = "demo"
    demo_mode: bool = False


class GuardError(Exception):
    """Raised by the SQL guard when a statement is rejected (never executed)."""
