# QueryMind — build contract (source of truth for all builders)

QueryMind = PFA-13 (EMSI, 5e année IADA). Conversational BI assistant: a business user asks a
question in French, English or Moroccan darija (latin script) → the system generates SQL, validates
it, runs it read-only, and returns table + chart + plain-language explanation + follow-ups.
Spec: cahier des charges (modules M1–M8, MoSCoW). This file fixes every cross-module interface so
modules can be built in parallel. **Do not change a contract here without updating this file.**

## 1. Repository layout and ownership

```
querymind/
  CONTRACT.md                 (this file — owner: lead)
  README.md, HANDOFF.md       (owner: devops)
  docker-compose.yml, .env.example, .github/workflows/ci.yml   (owner: devops)
  backend/                    Python 3.12, uv, FastAPI
    pyproject.toml            (owner: lead — deps already installed in backend/.venv)
    app/config.py             (owner: lead) settings from env
    app/main.py               (owner: core) FastAPI app, CORS, router mounting, startup seeding
    app/db/                   (owner: core) app database: SQLAlchemy models + session
    app/auth/                 (owner: core) JWT, password hashing, role dependencies
    app/api/                  (owner: core) all REST routers
    app/services/             (owner: core) exports (csv/xlsx/pdf), audit, stats
    app/ai/                   (owner: ai) stateless AI engine — see §4
    app/demo/                 (owner: demo) demo database generator
    app/eval/                 (owner: bench) benchmark runner
    data/                     generated files (demo sqlite, app sqlite) — gitignored except .gitkeep
    tests/core/ tests/ai/ tests/demo/ tests/eval/   (each owner writes its own)
  benchmark/questions.jsonl   (owner: bench)
  frontend/                   (owner: frontend) Next.js App Router + TypeScript + Tailwind + ECharts
```

Builders only create/edit files in the paths they own. Shared imports go through the contracts in
§4 (`app/ai/contracts.py`, `app/config.py`), which are written by the lead and already exist.

## 2. Runtime

- Backend: `cd backend && uv run uvicorn app.main:app --reload --port 8000`
- Frontend: `cd frontend && npm run dev` → http://localhost:3000, API at `NEXT_PUBLIC_API_URL`
  (default `http://localhost:8000`).
- App DB (users, conversations, audit…): SQLAlchemy URL `APP_DATABASE_URL`
  (default `sqlite:///./data/app.sqlite`, Postgres in docker).
- Demo business DB: `backend/data/demo_distribution.sqlite`, built by
  `uv run python -m app.demo.generate` (deterministic, seed 42). On first startup, if the file is
  missing, core calls `app.demo.generate.ensure_demo_db()` and registers it as datasource #1
  "Distribution Maroc (démo)" (dialect `sqlite`).
- LLM provider chosen by env (`app/config.py`): `LLM_PROVIDER = demo | anthropic | ollama`.
  `demo` works with **no key**: it is an offline, clearly-labelled mode that matches the question
  to the closest benchmark question and returns its reference SQL (used for tests & demos only).

## 3. Demo database "Distribution Maroc" (SQLite; owner: demo)

French snake_case names. Money in MAD (dirhams), HT. Period 2023-01-01 → 2025-12-31.

| table | columns |
|---|---|
| regions | id PK, nom |
| villes | id PK, nom, region_id FK, latitude, longitude, population |
| categories | id PK, nom |
| produits | id PK, nom, categorie_id FK, marque, prix_unitaire_ht, cout_unitaire_ht, actif (0/1) |
| clients | id PK, nom, type_client ('particulier','entreprise','revendeur'), ville_id FK, telephone, email, cin, date_inscription |
| commerciaux | id PK, nom, prenom, ville_id FK, telephone, email, date_embauche, objectif_mensuel_ht, salaire_mensuel |
| entrepots | id PK, nom, ville_id FK |
| stocks | id PK, produit_id FK, entrepot_id FK, quantite, seuil_alerte, date_maj |
| ventes | id PK, date_vente (ISO date), client_id FK, commercial_id FK, ville_id FK, canal ('magasin','en_ligne','grossiste'), statut ('livree','annulee','en_cours'), montant_ht (sum of lines) |
| lignes_vente | id PK, vente_id FK, produit_id FK, quantite, prix_unitaire_ht, remise_pct, montant_ht |

≥ 100 000 rows total (≈ 35k ventes, ≈ 90k lignes). 12 Moroccan regions, ~25 real cities with
real coordinates, realistic seasonality (Ramadan, summer, Q4), Moroccan names, phones `06/07…`.
Sensitive columns (masked for role `metier`): clients.telephone, clients.email, clients.cin,
commerciaux.telephone, commerciaux.email, commerciaux.salaire_mensuel.
Restricted table/column for role `metier`: `commerciaux.salaire_mensuel` is hidden.
Business glossary seed (stored by core in app DB, given to the AI): « CA » / « chiffre d'affaires »
= SUM(ventes.montant_ht) WHERE statut <> 'annulee'; « marge » = SUM((lv.prix_unitaire_ht*(1-remise_pct/100) - p.cout_unitaire_ht) * lv.quantite);
« client actif » = client with a non-cancelled sale in the last 90 days before the max date in data;
« panier moyen » = AVG(ventes.montant_ht) on non-cancelled sales; « T1..T4 » = calendar quarters.

## 4. AI engine contract (owner: ai) — `app/ai/contracts.py` (already written, import from it)

The AI engine is **stateless**: core passes everything it needs (history, glossary, dictionary,
few-shot examples, role permissions). Public functions (in `app/ai/__init__.py`):

```python
async def answer_question(ctx: AskContext) -> AskResult
async def stream_answer(ctx: AskContext) -> AsyncIterator[dict]   # events, see §5
def extract_schema(ds: DataSourceInfo) -> SchemaInfo
async def generate_dictionary(ds: DataSourceInfo, schema: SchemaInfo, llm: LLMSettings) -> dict[str, TableDoc]
def run_readonly(ds: DataSourceInfo, sql: str, policy: SecurityPolicy) -> QueryResult   # guard + execute + mask (widgets refresh, exports)
def check_connection(ds: DataSourceInfo) -> tuple[bool, str]
```

Pipeline (LangGraph `StateGraph`, plain-function nodes; LLM calls via our own provider layer):
prompt-filter → Router agent (intent: data | off_topic | clarification | greeting; language
detection fr/en/darija) → Schema agent (schema linking: lexical + glossary + dictionary scoring,
top-k tables + FK neighbours) → SQL agent (prompt with linked schema, dictionary, glossary,
dynamic few-shot = most similar validated examples, conversation history for follow-ups) →
SQL Guard (sqlglot AST: exactly one SELECT/WITH…SELECT statement; reject DML/DDL/PRAGMA/ATTACH/
dangerous functions; reject tables/columns not allowed for the role; inject/clamp LIMIT) →
Executor (read-only connection, timeout) → on DB error: Corrector agent (max 3 attempts total) →
Analyst agent (chart choice — rule-based first, explanation of SQL in plain user language,
summary of result, 3 follow-up questions, confidence) → masking → AskResult.

Security layers (all mandatory): prompt filter, SQL guard, read-only DB connection
(sqlite `file:...?mode=ro` URI; postgres `default_transaction_read_only=on` + `statement_timeout`;
mysql `SET SESSION TRANSACTION READ ONLY` + `max_execution_time`), RBAC table/column filter,
audit (core logs every ask). Zero write query must ever reach the DB.

## 5. HTTP API (owner: core). JSON, bearer JWT in `Authorization` header. Prefix `/api`.

| method & path | role | body → response |
|---|---|---|
| GET /api/health | public | → `{status:"ok", llm_provider, llm_model, demo_mode: bool}` |
| POST /api/auth/login | public | `{email,password}` → `{access_token, token_type:"bearer", user}` |
| GET /api/auth/me | any | → `User` |
| GET /api/auth/dev-accounts | public, only when `APP_ENV=dev` | → `[{email, role, name}]` (quick-login buttons; password is "password") |
| GET /api/datasources | any | → `DataSource[]` |
| POST /api/datasources | admin | `{name, dialect, url}` → `DataSource` (url never returned in clear: masked password) |
| POST /api/datasources/{id}/test | admin | → `{ok, message}` |
| DELETE /api/datasources/{id} | admin | → 204 |
| POST /api/datasources/upload | admin | multipart CSV/XLSX → new sqlite datasource (S) |
| GET /api/datasources/{id}/schema | any (filtered by role) | → `SchemaInfo` + dictionary |
| POST /api/datasources/{id}/dictionary/generate | admin | → dictionary (LLM-generated, `validated:false`) |
| PUT /api/datasources/{id}/dictionary | admin | dictionary → dictionary (`validated:true`) |
| GET/POST/DELETE /api/datasources/{id}/glossary[/{term_id}] | GET any, write admin | `{term, definition, sql_hint}` |
| POST /api/chat/ask | any | `{question, datasource_id, conversation_id?}` → `ChatMessage` |
| POST /api/chat/ask/stream | any | same body → `text/event-stream`; events `data: {"type":"stage","stage":"routing"|"schema"|"sql"|"guard"|"execute"|"correct"|"analyze","message":str}` … then `data: {"type":"result","message":ChatMessage}` or `{"type":"error","error":str}` |
| GET /api/conversations?q= | owner | → `[{id,title,datasource_id,favorite,updated_at}]` |
| GET /api/conversations/{id} | owner | → `{id,title,favorite,messages: ChatMessage[]}` |
| PATCH /api/conversations/{id} | owner | `{title?, favorite?}` |
| DELETE /api/conversations/{id} | owner | 204 |
| POST /api/messages/{id}/feedback | any | `{rating: 1 | -1, comment?}` |
| POST /api/messages/{id}/correct | analyst/admin | `{sql}` → re-executed `ChatMessage` (validated pair stored as few-shot example) |
| GET /api/dashboards, POST /api/dashboards `{name}` | owner | |
| GET /api/dashboards/{id} | owner | → `{id,name,widgets:[{id,title,message_id,sql,datasource_id,chart,result,refreshed_at,position}]}` |
| POST /api/dashboards/{id}/widgets | owner | `{message_id, title}` → widget |
| POST /api/widgets/{id}/refresh | owner | → widget with fresh result (via `run_readonly`) |
| DELETE /api/widgets/{id}, DELETE /api/dashboards/{id} | owner | 204 |
| GET /api/messages/{id}/export?format=csv\|xlsx\|pdf | owner | file download (re-runs SQL via `run_readonly`) |
| GET /api/admin/audit?limit=&offset= | admin | → `[{id, at, user_email, question, sql, status, latency_ms, tokens, error}]` |
| GET /api/admin/stats | admin | → `{questions_total, success_rate, avg_latency_ms, p90_latency_ms, tokens_total, by_day:[{day,count}], feedback_up, feedback_down}` |
| GET/PUT /api/admin/settings | admin | `{llm_provider, llm_model, llm_fast_model}` (runtime override) |
| GET/POST /api/admin/users, PATCH/DELETE /api/admin/users/{id} | admin | `{email,name,role,password?}` |

`User` = `{id, email, name, role: "admin"|"analyst"|"metier"}`.
`ChatMessage` = `AskResult` fields + `{id, conversation_id, created_at, feedback: 1|-1|null}`.
Errors: `{detail: str}` with proper HTTP status. CORS allows `http://localhost:3000`.

Seed users (dev, password `password`): `admin@querymind.ma` (admin, "Admin QueryMind"),
`analyste@querymind.ma` (analyst, "Salma Analyste"), `metier@querymind.ma` (metier, "Youssef Manager").

## 6. AskResult JSON (exact field names — frontend depends on them)

```json
{
  "status": "ok | clarification | off_topic | error",
  "question": "…", "language": "fr | en | darija",
  "intent": "data | off_topic | clarification | greeting",
  "sql": "SELECT …" , "sql_explanation": "J'ai additionné …",
  "columns": [{"name": "ville", "type": "text | number | date"}],
  "rows": [["Casablanca", 123.4]], "row_count": 12, "truncated": false,
  "chart": {"type": "bar | line | pie | kpi | table | scatter | map", "x": "ville", "y": ["ca"], "series": null, "title": "…"},
  "summary": "Casablanca représente 32 % …", "follow_ups": ["…", "…", "…"],
  "insights": [{"kind": "peak | drop | anomaly", "text": "…"}],
  "confidence": 0.86, "attempts": 1, "tables_used": ["ventes", "villes"],
  "masked_columns": ["telephone"], "clarification_question": null,
  "error": null, "latency_ms": 2140, "tokens": {"input": 1200, "output": 300},
  "provider": "anthropic", "model": "claude-opus-5-5", "demo_mode": false
}
```

Answer language = question language (darija question → answer in French unless darija
explicitly requested; UI language FR/EN).

## 7. Benchmark (owner: bench)

`benchmark/questions.jsonl`, one object per line:
`{"id":"q001","lang":"fr|en|darija","question":"…","gold_sql":"SELECT …","difficulty":"easy|medium|hard","category":"aggregation|filter|join|time|ranking|followup","order_matters":false}`.
150 questions (≈60 fr, 50 en, 40 darija). Every gold_sql must execute on the demo DB and return
≥ 1 row. Runner: `uv run python -m app.eval.run_benchmark [--provider ...] [--limit N] [--lang fr]`
→ prints and writes `benchmark/results/<timestamp>.json` with Execution Accuracy (multiset
comparison of result rows, rounded floats to 2 decimals; ordered compare if order_matters), valid
SQL rate, self-correction gain, median & p90 latency, tokens, cost per question, per-lang breakdown.

## 8. Quality bar

- Backend: pytest, ruff clean, no network calls in tests (use the `demo` provider or a fake).
- Frontend: `npm run build` and `npm run lint` pass; polished, distinctive UI (not a template).
- Every module documents itself in its own section of HANDOFF.md (devops assembles).
