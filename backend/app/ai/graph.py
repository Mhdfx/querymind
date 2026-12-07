"""LangGraph pipeline (CONTRACT §4):

filter → router → schema → generate → guard → execute → analyze
                                  ↑        ↓ error      ↓ error
                                  └──── correct ←───────┘   (max settings.max_correction_attempts)

Plain-function async nodes; LLM calls go through app.ai.llm providers (or the offline demo engine).
Every node emits a stage event through config["configurable"]["emit"] (used by stream_answer)."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from ..config import get_settings
from .analyst import confidence, explain_sql, follow_ups, insights, summarize
from .charts import choose_chart
from .contracts import AskContext, AskResult, GuardError, SchemaInfo
from .executor import QueryExecutionError, QueryTimeoutError, execute_readonly
from .filter import check_prompt
from .guard import GuardResult, guard_sql
from .linking import LinkedSchema, link_schema
from .lint import error_hint, missing_literals, semantic_lint
from .llm import LLMError, get_provider, parse_json_object
from .llm.demo_provider import get_demo_engine
from .masking import apply_masking
from .prompts import GEN_JSON_SCHEMA, SQL_SYSTEM, context_block, correction_message, user_message
from .router import RouteDecision, route_rules
from .schema import extract_schema
from .text import detect_language, years_of

log = logging.getLogger("querymind.ai")

STAGE_MESSAGES = {
    "fr": {
        "routing": "Analyse de la question…", "schema": "Recherche des tables pertinentes…",
        "sql": "Génération de la requête SQL…", "guard": "Contrôle de sécurité de la requête…",
        "execute": "Exécution en lecture seule…", "correct": "Correction automatique de la requête…",
        "analyze": "Analyse des résultats…",
    },
    "en": {
        "routing": "Understanding the question…", "schema": "Finding the relevant tables…",
        "sql": "Writing the SQL query…", "guard": "Security check of the query…",
        "execute": "Running the read-only query…", "correct": "Self-correcting the query…",
        "analyze": "Analysing the results…",
    },
}

# guard errors worth a correction attempt (LLM mistakes); everything else is a hard security refusal
FIXABLE_GUARD = re.compile(r"inconnue|invalide|illisible|non autorisée pour votre rôle|« \* »|ambigu", re.I)


class QMState(TypedDict, total=False):
    ctx: AskContext
    started: float
    language: str
    answer_lang: str
    route: RouteDecision
    schema: SchemaInfo
    linked: LinkedSchema
    sql: str
    explanation: str | None
    llm_follow_ups: list[str]
    self_conf: float | None
    match_score: float | None
    guard: GuardResult | None
    columns: list
    rows: list
    truncated: bool
    error: str | None
    attempts: int
    tokens: dict[str, int]
    result: AskResult | None


# ------------------------------------------------------------------ helpers
def _emit(config: RunnableConfig | None, stage: str, state: QMState, extra: str = "") -> None:
    emit = ((config or {}).get("configurable") or {}).get("emit")
    if emit is None:
        return
    lang = "en" if state.get("answer_lang") == "en" or (
        not state.get("answer_lang") and state["ctx"].ui_language == "en") else "fr"
    msg = STAGE_MESSAGES[lang][stage] + (f" {extra}" if extra else "")
    try:
        emit({"type": "stage", "stage": stage, "message": msg})
    except Exception:  # noqa: BLE001 - streaming must never break the pipeline
        pass


def _provider_info(ctx: AskContext) -> tuple[str, str, bool]:
    p = ctx.llm.provider
    if p == "demo":
        return "demo", "demo", True
    model = ctx.llm.model if ctx.llm.model and ctx.llm.model != "demo" else (
        "claude-opus-5-5" if p == "anthropic" else "qwen2.5-coder:3b")
    return p, model, False


def _final(state: QMState, **fields: Any) -> dict:
    ctx = state["ctx"]
    provider, model, demo = _provider_info(ctx)
    base = {
        "question": ctx.question,
        "language": state.get("language") or detect_language(ctx.question),
        "latency_ms": int((time.perf_counter() - state.get("started", time.perf_counter())) * 1000),
        "tokens": dict(state.get("tokens") or {"input": 0, "output": 0}),
        "provider": provider, "model": model, "demo_mode": demo,
        "attempts": state.get("attempts", 0),
        "sql": state.get("sql") or None,
    }
    base.update(fields)
    return {"result": AskResult(**base)}


def _add_tokens(state: QMState, inp: int, out: int) -> dict[str, int]:
    t = dict(state.get("tokens") or {"input": 0, "output": 0})
    t["input"] = t.get("input", 0) + int(inp or 0)
    t["output"] = t.get("output", 0) + int(out or 0)
    return t


def _clean_sql(sql: str) -> str:
    s = (sql or "").strip()
    m = re.search(r"```(?:sql)?\s*(.*?)```", s, re.S | re.I)
    if m:
        s = m.group(1).strip()
    return s


def _can_correct(state: QMState) -> bool:
    ctx = state["ctx"]
    return ctx.llm.provider != "demo" and state.get("attempts", 0) < get_settings().max_correction_attempts


# ------------------------------------------------------------------ nodes
async def node_filter(state: QMState, config: RunnableConfig) -> dict:
    ctx = state["ctx"]
    lang = detect_language(ctx.question)
    upd: dict = {"language": lang, "answer_lang": "en" if lang == "en" else "fr"}
    _emit(config, "routing", {**state, **upd})
    if not (ctx.question or "").strip():
        msg = "Question vide." if lang != "en" else "Empty question."
        return {**upd, **_final({**state, **upd}, status="error", error=msg, intent="data")}
    fr = check_prompt(ctx.question, upd["answer_lang"])
    if fr.blocked:
        log.info("prompt filter blocked a question (%s)", fr.kind)
        return {**upd, **_final({**state, **upd}, status="error", intent="data", error=fr.reason,
                                summary=fr.reason, confidence=1.0)}
    return upd


async def node_router(state: QMState, config: RunnableConfig) -> dict:
    ctx = state["ctx"]
    try:
        schema = await asyncio.to_thread(extract_schema, ctx.datasource)
    except Exception as e:  # noqa: BLE001
        return _final(state, status="error", error=f"Source de données inaccessible : {e}")
    decision = route_rules(ctx.question, ctx.history, schema, ctx.glossary)
    upd: dict = {"schema": schema, "route": decision, "language": decision.language,
                 "answer_lang": decision.answer_lang}
    demo = ctx.llm.provider == "demo"
    if decision.intent != "data" and (decision.certain or demo):
        status = {"greeting": "ok", "off_topic": "off_topic", "clarification": "clarification"}[decision.intent]
        fields: dict = {"status": status, "intent": decision.intent, "language": decision.language,
                        "summary": decision.message, "follow_ups": decision.examples[:3], "confidence": 0.9}
        if decision.intent == "clarification":
            fields["clarification_question"] = decision.message
        return {**upd, **_final({**state, **upd}, **fields)}
    return upd


async def node_schema(state: QMState, config: RunnableConfig) -> dict:
    _emit(config, "schema", state)
    ctx = state["ctx"]
    linked = link_schema(ctx.question, state["schema"], ctx.dictionary, ctx.glossary, ctx.history, ctx.policy)
    return {"linked": linked}


async def node_generate(state: QMState, config: RunnableConfig) -> dict:
    _emit(config, "sql", state)
    ctx = state["ctx"]
    alang = state.get("answer_lang", "fr")
    if ctx.llm.provider == "demo":
        engine = get_demo_engine()
        m = engine.match(ctx.question, ctx.history, state.get("schema"), ctx.examples, ctx.datasource.dialect)
        if m is None:
            ex = engine.examples_for_help(alang)
            msg = (("Demo mode (no LLM): I don't know this question yet. Try one of: " if alang == "en" else
                    "Mode démo (sans LLM) : je ne reconnais pas encore cette question. Essayez par exemple : ")
                   + " · ".join(f"« {q} »" for q in ex[:3]))
            return _final(state, status="clarification", intent="clarification", clarification_question=msg,
                          summary=msg, follow_ups=ex[:3], confidence=0.3)
        if m.mismatches:
            # The closest known question differs on something that matters (dimension, measure, year,
            # top-N, requested column): do not answer a different question with confidence.
            sugg = list(dict.fromkeys([m.question, *m.alternatives]))[:3]
            diff = ", ".join(m.mismatches)
            msg = ((f"Demo mode (no LLM): I only know questions close to this one (difference: {diff}). "
                    "Did you mean: ") if alang == "en" else
                   (f"Mode démo (sans LLM) : je ne connais que des questions proches de celle-ci "
                    f"(différence : {diff}). Vouliez-vous dire : ")) + " · ".join(f"« {q} »" for q in sugg)
            return _final(state, status="clarification", intent="clarification", clarification_question=msg,
                          summary=msg, follow_ups=sugg, confidence=0.3)
        score = m.score if m.exact else min(m.score, 0.6)  # adapted matches never look certain
        return {"sql": m.sql, "match_score": score, "attempts": 1, "explanation": None, "self_conf": None,
                "llm_follow_ups": []}

    provider = get_provider(ctx.llm)
    assert provider is not None
    system_ctx = context_block(state["schema"], ctx.policy, ctx.dictionary, ctx.glossary, state.get("linked"))
    msg = user_message(ctx.question, alang, ctx.history, ctx.examples, state.get("linked"))
    try:
        resp = await provider.complete(system_static=SQL_SYSTEM, system_context=system_ctx,
                                       messages=[{"role": "user", "content": msg}], max_tokens=2048,
                                       json_schema=GEN_JSON_SCHEMA)
        tokens = _add_tokens(state, resp.input_tokens, resp.output_tokens)
        data = parse_json_object(resp.text)
    except LLMError as e:
        return _final(state, status="error", error=str(e))
    intent = str(data.get("intent") or "data")
    sql = _clean_sql(str(data.get("sql") or ""))
    upd: dict = {"tokens": tokens, "attempts": 1}
    if intent in ("clarification", "off_topic") or not sql:
        q = str(data.get("clarification_question") or "").strip()
        st = {**state, **upd}
        if intent == "off_topic":
            from .router import off_topic_message
            q = q or off_topic_message(alang)
            return {**upd, **_final(st, status="off_topic", intent="off_topic", summary=q, attempts=0, sql=None)}
        from .router import clarification_message
        q = q or clarification_message(alang, "generic")
        return {**upd, **_final(st, status="clarification", intent="clarification", clarification_question=q,
                                summary=q, attempts=0, sql=None,
                                follow_ups=[str(x) for x in (data.get("follow_ups") or [])][:3])}
    conf = data.get("confidence")
    try:
        conf = float(conf) if conf is not None else None
    except (TypeError, ValueError):
        conf = None
    return {**upd, "sql": sql, "explanation": str(data.get("explanation") or "").strip() or None,
            "llm_follow_ups": [str(x) for x in (data.get("follow_ups") or []) if str(x).strip()][:3],
            "self_conf": conf}


async def node_guard(state: QMState, config: RunnableConfig) -> dict:
    _emit(config, "guard", state)
    ctx = state["ctx"]
    try:
        g = guard_sql(state["sql"], ctx.datasource.dialect, ctx.policy, state.get("schema"))
    except GuardError as e:
        msg = str(e)
        if _can_correct(state) and FIXABLE_GUARD.search(msg):
            return {"guard": None, "error": f"Rejected by SQL guard: {msg}"}
        if ctx.llm.provider == "demo" and "inconnue" in msg:
            msg += " (mode démo : seules les questions sur la base de démonstration sont reconnues)"
        return {"guard": None, **_final(state, status="error", error=f"Requête refusée par le garde SQL : {msg}",
                                        intent="data")}
    problems = semantic_lint(g.sql, ctx.datasource.dialect, state.get("schema"))
    problems += missing_literals(ctx.question, g.sql)
    if problems:
        if _can_correct(state):
            return {"guard": None, "error": "The query runs but is logically wrong: " + " ".join(problems)}
        g.warnings.extend(f"Vérification logique : {p}" for p in problems)
    return {"guard": g, "error": None, "sql": g.sql}


async def node_execute(state: QMState, config: RunnableConfig) -> dict:
    _emit(config, "execute", state)
    ctx = state["ctx"]
    g = state["guard"]
    assert g is not None
    try:
        cols, rows, truncated = await asyncio.to_thread(execute_readonly, ctx.datasource, g.sql, ctx.policy, g.limit)
    except QueryTimeoutError as e:
        return _final(state, status="error", error=str(e))
    except QueryExecutionError as e:
        if _can_correct(state):
            hint = error_hint(str(e), g.sql, ctx.datasource.dialect, state.get("schema"))
            return {"error": f"Database error: {e}" + (f" | Hint: {hint}" if hint else "")}
        return _final(state, status="error", error=f"Erreur d'exécution : {e}")
    return {"columns": cols, "rows": rows, "truncated": truncated, "error": None}


async def node_correct(state: QMState, config: RunnableConfig) -> dict:
    n = state.get("attempts", 1) + 1
    _emit(config, "correct", state, f"({n}/{get_settings().max_correction_attempts})")
    ctx = state["ctx"]
    alang = state.get("answer_lang", "fr")
    provider = get_provider(ctx.llm)
    assert provider is not None
    system_ctx = context_block(state["schema"], ctx.policy, ctx.dictionary, ctx.glossary, state.get("linked"))
    first = user_message(ctx.question, alang, ctx.history, ctx.examples, state.get("linked"))
    try:
        resp = await provider.complete(
            system_static=SQL_SYSTEM, system_context=system_ctx,
            messages=[{"role": "user", "content": first + "\n\n" + correction_message(
                ctx.question, alang, state.get("sql") or "", state.get("error") or "")}],
            max_tokens=2048, json_schema=GEN_JSON_SCHEMA)
        tokens = _add_tokens(state, resp.input_tokens, resp.output_tokens)
        data = parse_json_object(resp.text)
    except LLMError as e:
        return _final({**state, "attempts": n}, status="error", error=str(e))
    sql = _clean_sql(str(data.get("sql") or ""))
    if not sql:
        return _final({**state, "attempts": n, "tokens": tokens}, status="error",
                      error=state.get("error") or "Correction impossible.")
    upd: dict = {"sql": sql, "attempts": n, "tokens": tokens}
    if data.get("explanation"):
        upd["explanation"] = str(data["explanation"])
    if data.get("follow_ups"):
        upd["llm_follow_ups"] = [str(x) for x in data["follow_ups"]][:3]
    try:
        upd["self_conf"] = float(data.get("confidence"))
    except (TypeError, ValueError):
        pass
    return upd


async def node_analyze(state: QMState, config: RunnableConfig) -> dict:
    _emit(config, "analyze", state)
    ctx = state["ctx"]
    g = state["guard"]
    assert g is not None
    alang = state.get("answer_lang", "fr")
    cols, rows, masked = apply_masking(state["columns"], state["rows"], g.expression, ctx.policy, g.tables,
                                       state.get("schema"))
    chart = choose_chart(cols, rows, ctx.question)
    summary = summarize(cols, rows, chart, alang, state.get("truncated", False))
    ins = insights(cols, rows, chart, alang)
    fups = state.get("llm_follow_ups") or []
    if len(fups) < 3:
        years = years_of(ctx.question) or years_of(g.sql)
        fups = (fups + [f for f in follow_ups(ctx.question, cols, rows, chart, alang, years) if f not in fups])[:3]
    explanation = state.get("explanation") or explain_sql(g.sql, ctx.datasource.dialect, alang)
    demo = ctx.llm.provider == "demo"
    base = (0.5 + 0.45 * float(state.get("match_score") or 0.0)) if demo else 0.85
    conf = confidence(base=base, attempts=state.get("attempts", 1), warnings=len(g.warnings),
                      row_count=len(rows), truncated=state.get("truncated", False),
                      self_rating=None if demo else state.get("self_conf"))
    return _final(
        state, status="ok", intent="data", sql=g.sql, sql_explanation=explanation, columns=cols, rows=rows,
        row_count=len(rows), truncated=state.get("truncated", False), chart=chart, summary=summary,
        follow_ups=fups, insights=ins, confidence=conf, tables_used=g.tables, masked_columns=masked,
    )


# ------------------------------------------------------------------ wiring
def _done(state: QMState) -> bool:
    return state.get("result") is not None


def _after_guard(state: QMState) -> str:
    if _done(state):
        return END
    return "execute" if state.get("guard") is not None else "correct"


def _after_execute(state: QMState) -> str:
    if _done(state):
        return END
    return "analyze" if state.get("error") is None else "correct"


def build_graph():
    g = StateGraph(QMState)
    g.add_node("filter", node_filter)
    g.add_node("router", node_router)
    g.add_node("schema", node_schema)
    g.add_node("generate", node_generate)
    g.add_node("guard", node_guard)
    g.add_node("execute", node_execute)
    g.add_node("correct", node_correct)
    g.add_node("analyze", node_analyze)
    g.add_edge(START, "filter")
    g.add_conditional_edges("filter", lambda s: END if _done(s) else "router", ["router", END])
    g.add_conditional_edges("router", lambda s: END if _done(s) else "schema", ["schema", END])
    g.add_edge("schema", "generate")
    g.add_conditional_edges("generate", lambda s: END if _done(s) else "guard", ["guard", END])
    g.add_conditional_edges("guard", _after_guard, ["execute", "correct", END])
    g.add_conditional_edges("execute", _after_execute, ["analyze", "correct", END])
    g.add_conditional_edges("correct", lambda s: END if _done(s) else "guard", ["guard", END])
    g.add_edge("analyze", END)
    return g.compile()


GRAPH = build_graph()


async def run_pipeline(ctx: AskContext, emit=None) -> AskResult:
    started = time.perf_counter()
    state: QMState = {"ctx": ctx, "started": started, "attempts": 0, "tokens": {"input": 0, "output": 0},
                      "result": None}
    config: RunnableConfig = {"configurable": {"emit": emit}, "recursion_limit": 40}
    try:
        out = await GRAPH.ainvoke(state, config=config)
        result = out.get("result")
        if result is None:
            raise RuntimeError("pipeline ended without result")
    except Exception as e:  # noqa: BLE001 - the engine never raises to core
        log.exception("AI pipeline failure")
        provider, model, demo = _provider_info(ctx)
        result = AskResult(status="error", question=ctx.question, error=f"Erreur interne du moteur IA : {e}",
                           provider=provider, model=model, demo_mode=demo)
    result.latency_ms = int((time.perf_counter() - started) * 1000)
    return result
