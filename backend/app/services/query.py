"""Re-execution of stored SQL (widget refresh, exports, corrections) via app.ai.run_readonly."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.ai.contracts import GuardError, QueryResult
from app.db.models import DataSource, User
from app.services.ai_bridge import ai_function_or_503
from app.services.security import policy_for
from app.services.serializers import datasource_info

log = logging.getLogger("querymind.query")


def rerun(db: Session, user: User, ds: DataSource, sql: str) -> QueryResult:
    """Guard + execute + mask under the *requesting* user's policy. 400 if rejected / failing."""
    run_readonly = ai_function_or_503("run_readonly")
    policy = policy_for(user, ds, db)
    try:
        result = run_readonly(datasource_info(ds), sql, policy)
    except GuardError as exc:
        raise HTTPException(status_code=400, detail=f"Requête refusée par le garde SQL : {exc}") from exc
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("run_readonly failed on datasource %s: %s", ds.id, exc)
        raise HTTPException(status_code=400, detail=f"Erreur d'exécution : {exc}") from exc
    if isinstance(result, dict):
        result = QueryResult.model_validate(result)
    return result


def result_payload(result: QueryResult) -> dict[str, Any]:
    data = result.model_dump(mode="json")
    return {k: data[k] for k in ("columns", "rows", "row_count", "truncated", "masked_columns")}
