# QueryMind — HANDOFF

PFA-13 (EMSI Casablanca), a conversational Text-to-SQL BI assistant. Last updated: 2026-12-07.

## Status

**The app runs end to end on a real local LLM: Ollama + `qwen2.5-coder:3b`** (configured in
`backend/.env`, which is gitignored: `LLM_PROVIDER=ollama`, `LLM_MODEL=qwen2.5-coder:3b`). With no `.env`,
the app falls back to the offline demo mode.

| Area | State |
|---|---|
| Backend (FastAPI) | Every CONTRACT §5 endpoint is done. `uv run pytest -q`: 344 passed. `ruff check`: clean. Tests ignore `backend/.env` (`tests/conftest.py` pins demo mode). |
| AI engine (LangGraph) | Done. Providers: demo, anthropic and ollama. **Ollama tested live** (qwen2.5-coder:3b on a GTX 1650 4 GB). Anthropic has only been tested with mocks, since there is no key on this machine. |
| Demo DB "Distribution Maroc" | 129 632 rows, deterministic (seed 42), built automatically on first boot. |
| Benchmark | 150 questions plus 33 few-shot examples, a runner and a comparison tool. **First real score (7 Dec 2026), qwen2.5-coder:3b:** EX 54.0 % (fr 65 %, en 64 %, darija 25 %; easy 63 %, medium 60 %, hard 23 %), valid SQL 96 %, median latency 10 s, p90 21.5 s. Report: `benchmark/results/20261207T225422Z.md`. That run predates the top-N check and the Ollama runaway fix; re-run to update. Target is 85 %. |

### Local LLM: Ollama
- Installed with `winget install Ollama.Ollama`, then `ollama pull qwen2.5-coder:3b` (1.9 GB, fits a 4 GB GPU).
- `app/ai/llm/ollama_provider.py`: JSON answers are capped at 700 tokens (`JSON_TOKEN_CAP`) with `repeat_penalty 1.1`. A response cut off by the cap (`done_reason=length`) is retried once with temperature 0.3, and `keep_alive=30m` keeps the model in VRAM. Without this, the 3B model sometimes looped until 2048 tokens (about 70 s and invalid JSON).
- Bigger model: `ollama pull qwen2.5-coder:7b` and set `LLM_MODEL=qwen2.5-coder:7b`. It is about 4.7 GB, so it partly spills to the CPU on a 4 GB GPU and runs slower; benchmark it before switching. Claude: `LLM_PROVIDER=anthropic`, plus `ant auth login` or `ANTHROPIC_API_KEY`.

### Semantic safeguards (`app/ai/lint.py`, run after the SQL guard and before execution)
Small models write SQL that runs but returns wrong numbers. These generic checks send such SQL back to the correction loop:
- **Fan-out:** SUM/AVG/COUNT of a parent-table column while a child table is joined. Example: `SUM(ventes.montant_ht)` joined with `lignes_vente` counts each sale once per line. Detected from the schema's foreign keys.
- **Duplicate alias:** `ventes v JOIN villes v`.
- **Missing literals:** a year named in the question that is absent from the SQL (catches follow-ups that keep the old period), or "top N" with a smaller LIMIT.
- **DB-error hints:** "no such column v.nom" becomes "column nom exists in villes, …; alias v = ventes, whose columns are …".
- Every benchmark gold query passes all checks, and a test enforces that. When a check fires but no correction attempt is left, it lowers confidence instead.
| Frontend (Next 16) | Done. `npm run lint` and `npm run build` pass, and `output: "standalone"` is set for Docker. Checked against the real backend. |
| DevOps | `scripts/dev.ps1` was tested on spare ports. `docker-compose.yml` passes `docker compose config`. The backend image builds (14 min on the first build, almost all of it dependency downloads, cached afterwards). Its container is healthy, runs as non-root and accepts a login. **Not tried yet:** the frontend image build and a full `compose up` on Postgres. CI workflow written but never run on GitHub. |
| Git | Committed on `main` (no remote yet). |

**Start:** `.\scripts\dev.ps1` opens http://localhost:3000. Log in with a quick-login card; the password is `password`.
Docker: `docker compose up -d --build`. See README.md.

## Single-source rules (read before changing anything)

| Rule | Source of truth |
|---|---|
| Layout, file ownership, demo schema, AI contract, HTTP API, AskResult JSON | **`CONTRACT.md`**. Update it in the same change as any interface change. |
| Types shared between core and the AI engine (`AskContext`, `AskResult`, `SecurityPolicy`, `DataSourceInfo`, …) | **`backend/app/ai/contracts.py`** |
| Every setting and env var | `backend/app/config.py`, documented in `backend/.env.example` (local runs) and `.env.example` (Docker) |
| Mapping from role to permissions | `policy_for()` in `backend/app/services/security.py`. Rules live in the `role_permissions` table. |
| LLM settings in effect | `effective_llm()` in `backend/app/services/llm.py`: runtime override, then env, then provider default |
| Backend calls into the AI engine and the demo module | `app/services/ai_bridge.py` and `app/services/demo_bridge.py` only |
| API shapes and calls on the frontend | `frontend/src/lib/types.ts` (types) and `frontend/src/lib/api.ts` (every call) |
| UI strings | `frontend/src/lib/i18n.tsx`. Every key needs both `fr` and `en`. |
| Benchmark questions | `benchmark/questions.jsonl`. Run `validate_questions` after any change. |
| Showcase questions | `SHOWCASE_QUESTIONS` in `backend/app/eval/dataset.py` and `frontend/src/lib/showcase.ts`. Keep the two in sync. |

## Where do I change X

| X | Where |
|---|---|
| SQL agent prompt / JSON output schema | `backend/app/ai/prompts.py` (`SQL_SYSTEM`, `GEN_JSON_SCHEMA`) |
| FR/EN/darija synonyms, language detection, number formatting | `backend/app/ai/text.py` (`CONCEPTS`, `_DARIJA_STRONG`) |
| Prompt-injection / write-intent patterns | `backend/app/ai/filter.py` |
| Greeting / off-topic / clarification rules | `backend/app/ai/router.py` |
| **Guard rules** (forbidden nodes, keywords, functions, catalogs, hidden columns, LIMIT) | `backend/app/ai/guard.py` |
| Read-only connections, timeout, SQLite authorizer, string-length limit | `backend/app/ai/executor.py` |
| Masking of sensitive columns (taint tracing) | `backend/app/ai/masking.py` |
| **Chart rules** (backend choice) | `backend/app/ai/charts.py` |
| Chart rendering (horizontal bars, pie cap, map, palette) | `frontend/src/components/Chart.tsx` (`PALETTE`), map outline in `frontend/src/lib/morocco.ts` |
| Explanation, summary, insights, follow-ups, confidence | `backend/app/ai/analyst.py` |
| Demo-mode question→SQL pairs, matching threshold, follow-ups | `backend/app/ai/llm/demo_data.py`, `demo_provider.py`, `periods.py` |
| Claude / Ollama settings | `backend/app/ai/llm/anthropic_provider.py`, `ollama_provider.py`; env `LLM_*`, `OLLAMA_BASE_URL` |
| **Glossary** (default terms) | `DEFAULT_GLOSSARY` in `backend/app/demo/metadata.py` (seeded once). At runtime: Admin → Glossaire. |
| Table and column descriptions (dictionary seed) | `TABLE_DESCRIPTIONS` in `backend/app/demo/metadata.py`. At runtime: Admin → Dictionnaire. |
| **Roles / policies** (default masked and hidden columns) | `default_permissions()` in `backend/app/services/security.py` (reads `SENSITIVE_COLUMNS` and `HIDDEN_FOR_METIER` from `app/demo/metadata.py`). At runtime: Admin → Permissions (`PUT /api/admin/permissions`). |
| Seed users / demo datasource name | `backend/app/services/seed.py` |
| What the AI receives (history turns, few-shot top-k) | `backend/app/services/context.py` (`HISTORY_TURNS`, `TOP_K_EXAMPLES`) |
| Correction → validated few-shot example | `apply_correction` / `_reanalyze` in `backend/app/services/chat.py` |
| CSV/XLSX/PDF export layout | `backend/app/services/exports.py` |
| Upload limits | `backend/app/services/uploads.py` (25 MB, stored in `backend/data/uploads`) |
| App DB tables | `backend/app/db/models.py`. Tables are created with `create_all`, with no migrations; in dev, delete `data/app.sqlite` after a schema change. |
| **UI strings** (FR/EN) | `frontend/src/lib/i18n.tsx` |
| **Colors / theme tokens** | CSS variables in `frontend/src/app/globals.css` (`:root`, `.dark`). Chart hex palette: `Chart.tsx`. |
| Fonts | `frontend/src/fonts/*.woff2` (vendored, no network at build), wired in `src/app/layout.tsx` |
| Nav / role gating / admin tabs | `frontend/src/components/AppShell.tsx`, `frontend/src/app/admin/page.tsx` |
| Pipeline stage labels | `frontend/src/components/StageIndicator.tsx` (`PIPELINE`) |
| Login screen / quick-login cards | `frontend/src/app/login/page.tsx` |
| Mock (no-backend) data | `frontend/src/lib/mock-data.ts`, `frontend/src/lib/mock.ts` |
| **Demo data** (cities, catalogue, seasonality, growth, planted anomalies) | `backend/app/demo/generate.py`: `CITIES`, `PRODUCTS`, `MONTH_FACTOR`, `YEARLY_GROWTH`, `SPIKE_*` / `DROP_*` / `OUTLIER_*`. Afterwards run `pytest tests/demo` and `validate_questions`. |
| Benchmark questions / few-shot examples | `benchmark/questions.jsonl`, `benchmark/fewshot_seed.jsonl` |
| Benchmark comparison rules / LLM prices | `backend/app/eval/matching.py`, `backend/app/eval/pricing.py` |
| Ports, containers, env for Docker | `docker-compose.yml`, `.env.example`, `backend/Dockerfile`, `frontend/Dockerfile`, `.dockerignore` |
| CI | `.github/workflows/ci.yml` |
| Dev launcher | `scripts/dev.ps1` |

## Remaining to-dos

The cahier des charges is not in the repo, so these items are grouped by the module and feature IDs the
builders used (M1–M8, Fx.y). **Confirm the sprint numbers against the cahier.**

| Sprint (to confirm) | Item | Priority | Notes |
|---|---|---|---|
| Sprint 4: AI quality / evaluation | **Run a real benchmark** with `--provider anthropic` and/or `ollama`; publish the scores in the report | Must | Only demo mode has run (100 % by construction). Needs `ANTHROPIC_API_KEY` or a pulled Ollama model. |
| Sprint 4 | Make one live Claude call and one live Ollama call before the jury | Must | Both providers are tested only with mocked transports. |
| Sprint 4 | Ablation hook: `answer_question(ctx, *, ablation=None)` with keys `schema_linking`, `few_shot` and `self_correction` | Should | `compare.py` detects it automatically. Until then "simple prompt" is emulated. |
| Sprint 4 | Demo provider should read `context_question` (benchmark follow-ups) as well as `context` and `previous_question` | Should | In `app/ai/llm/demo_provider.py` (`_load_known`) |
| Sprint 4 | Darija summary/explanation templates (today only the greeting is in darija) | Could | `app/ai/analyst.py` |
| Sprint 3: chat UX (F7.2) | Comment box on thumbs-down; show `corrected` / `corrected_by` on corrected answers | Should | `frontend/src/components/AnswerCard.tsx` (ActionBar); `api.ts feedback()` must send `comment`. The backend already accepts it. |
| Sprint 5: quality | Test coverage of at least 70 %: `uv add --dev pytest-cov`, add `--cov=app --cov-fail-under=70`; frontend vitest + testing-library | Should | No frontend unit or e2e tests exist yet. |
| Sprint 5 | Lead: add `asyncio_default_fixture_loop_scope = "function"` to `backend/pyproject.toml` (pytest-asyncio warning) | Could | pyproject is owned by the lead |
| Sprint 5 | Decide whether `benchmark/results/*.md` is committed (`.gitignore` excludes only the `.json`) | Could | |
| Sprint 5 | First commit + push. Then make sure CI goes green on GitHub. | Must | Nothing is committed yet |
| Sprint 6: deployment | Run the full stack in Docker (`docker compose up -d --build`) and do one ask through the UI on Postgres | Should | Only `docker compose config` and the backend image build were tried. |
| Sprint 6 | Uploads and the schema cache live on local disk and in process memory, so keep one backend replica with the `backend-data` volume | Info | Redis service exists behind `--profile cache` but is unused. |
| Later (Could) | F6.4 scheduled e-mail report; F3.6 query/result cache (cache key must include the role) | Could | Not started |
| Later | Screenshots for README (`docs/screenshots/`) | Could | |

## DevOps (owner: devops)

- **Local dev:** `scripts/dev.ps1` installs dependencies on the first run (`npm install`, `uv sync`). It refuses ports that are
  already in use, then starts each server in its own PowerShell window. It sets `CORS_ORIGINS` for the chosen frontend
  port and `NEXT_PUBLIC_API_URL` for the chosen backend port. Flags: `-Mock`, `-BackendPort`, `-FrontendPort`, `-NoBrowser`,
  `-Test` (ruff, pytest, eslint and the build, with no servers).
  - **Gotcha:** it calls `npm.cmd`, not `npm`. In Windows PowerShell the `npm.ps1` shim drops the `--`, so the port never reaches Next.
- **Docker:** both images build from the **repo root** (the root `.dockerignore` applies to both).
  - Backend: python:3.12-slim. It runs `uv sync --frozen --no-dev`, then runs as the non-root user `app` (uid 10001) with uvicorn on 8000. It has a healthcheck on `/api/health`. The data volume is mounted at `/app/backend/data`.
  - Frontend: a 3-stage node:24-alpine build that runs Next's standalone `server.js` as the user `node`.
  - `NEXT_PUBLIC_API_URL` is a **build arg**: it must be the URL the *browser* uses, and changing it means rebuilding the frontend image.
- **Compose:**
  - `db` is pgvector/pgvector:pg16 with a healthcheck. `backend` waits until db is healthy and `frontend` waits until backend is healthy.
  - `redis` is under the `cache` profile.
  - Every variable has a default (`${VAR:-default}`), so a missing `.env` still gives demo mode.
  - `BACKEND_PORT` and `FRONTEND_PORT` move the host ports; CORS and the API URL follow them.
  - Ollama on the host is reached through `host.docker.internal`.
  - With `APP_ENV=prod` you must set `JWT_SECRET` (at least 32 bytes) and `ADMIN_PASSWORD`. Otherwise the backend refuses to start.
- **CI:** there are three jobs.
  - backend: uv sync, ruff, build the demo DB, `validate_questions`, pytest. The demo DB is generated so the tests that use the real DB do not skip.
  - frontend: npm ci, lint, build.
  - docker: `compose config` and image builds.

---

## Module notes (from the builders)

### Demo database "Distribution Maroc" (owner: demo) — `backend/app/demo/`

- **Build or rebuild:** `cd backend; uv run python -m app.demo.generate [--force] [--path file.sqlite]`. It takes about 2–3 s and the output is identical on every run (seed 42).
  - It writes to a temp file and then renames it, so a failed build leaves the old file in place.
  - At startup core calls `ensure_demo_db()`, which builds the file only if it is missing or invalid.
- **Size:** 129 632 rows: 34 721 ventes, 91 985 lignes_vente, 1 500 clients, 30 commerciaux, 149 produits, 26 villes, 12 regions, 8 entrepots and 1 192 stocks.
- **Revenue (CA):** 75.4 M MAD in 2023, 85.7 M in 2024 and 98.5 M in 2025, about +14–15 % a year. That is above the 8–12 % in the brief; lower `YEARLY_GROWTH` to get closer.
- **Planted anomalies:**
  - Agadir, July 2024: a sales spike (170 sales against about 30 in nearby months).
  - Oujda, February 2025: a drop (7 sales).
  - Fès, 2025-05-14: one wholesale order of 514 326 MAD.
  - 85 stocks below their alert threshold, including the Gree air conditioner at 0 in Marrakech.
- **Gotchas:**
  - Line amounts use `_round2`, which rounds halves up like SQLite. Never switch back to Python's `round()`, which rounds halves to even and creates 0.01 MAD mismatches.
  - `metadata.RAMADAN_PERIODS` must match `generate.RAMADAN`; a test enforces this.
  - `en_cours` sales only exist from 2025-12-11 on.
  - Faker is not used on purpose: the hand-written Moroccan name lists keep the output deterministic.

### AI engine (owner: ai) — `backend/app/ai/`

- **Public API** (CONTRACT §4): `answer_question`, `stream_answer`, `extract_schema`, `generate_dictionary`, `run_readonly`, `check_connection`. The engine is stateless: everything comes in through `AskContext`, and it never raises (failures return `status:"error"`).
- **Pipeline:** filter → router → schema → generate → guard → execute → analyze.
  - On a database error or a fixable guard error it goes to `correct`, then back to guard, with at most `MAX_CORRECTION_ATTEMPTS` attempts (3, counting the first).
  - Correction only runs with a real LLM.
- **Rules decide the obvious cases**, even in LLM mode: greeting, clear off-topic and "les ventes" with nothing else. This is deterministic and costs nothing.
- **Demo mode:**
  - It matches the question against validated examples, then `fewshot_seed.jsonl`, then `questions.jsonl`, then 35 built-in pairs, and adapts the year, quarter, city and top-N.
  - If a match is not exact and the questions differ, it returns a clarification listing the closest questions (confidence 0.3).
  - It reloads the JSONL files when they change.
- **Anthropic:**
  - The key comes from the env, from `ant auth login`, or from `ANTHROPIC_API_KEY` in `backend/.env` (the provider reads that file itself).
  - **Never send temperature, top_p, thinking or budget_tokens:** the model returns a 400.
  - The fixed instructions plus the schema block are the cached prefix, so keep everything that changes per question in the user message.
- **Security:**
  - The guard rejects NATURAL joins, and hidden-column names in USING lists, CTE and derived column lists, and aliases.
  - Masking traces taint through UNION branches, CTE and derived column lists, and `*`. If positions cannot be aligned it masks everything rather than nothing.
  - SQLite connections are opened read-only (`mode=ro` + `query_only`) with an authorizer and a 5 MB string-length limit, which blocks the printf/replace memory DoS.
- **Gotchas:**
  - `extract_schema` caches each schema for 10 minutes; call `clear_schema_cache(ds)` after a datasource changes.
  - `truncated` means "more than max_rows rows exist", because the guard injects `LIMIT max_rows+1`.
  - A column that is only counted (`COUNT(email)`) is not masked.

### Core API (owner: core) — `backend/app/{main.py,db,auth,api,services}`

- **Startup:** runs `create_all`, then idempotent seeding:
  - users (in dev only, password "password"; outside dev only `admin@querymind.ma`, and only if `ADMIN_PASSWORD` is set)
  - default role permissions
  - the demo datasource (via `ensure_demo_db`)
  - the 17 glossary terms
  - the dictionary (validated)
  - the few-shot examples from `benchmark/fewshot_seed.jsonl`
- **JWT:** with `APP_ENV != dev` and a weak `JWT_SECRET`, startup raises `InsecureConfigError`. In dev the default secret is replaced by a per-install key in `backend/data/.jwt_secret`.
- **Dictionary:** `POST /dictionary/generate` returns drafts and **does not save them**. Only validated entries (saved through PUT) reach the AI.
- **App factory:** `create_app(database_url=None, build_demo=True, seed=True)`; tests pass a temporary SQLite URL. Keep the `Annotated` dependency aliases (`DbSession`, `CurrentUser`, `AdminUser`, `AnalystUser`) so ruff B008 stays clean.
- **API details beyond the contract:**
  - Create endpoints return 201.
  - Another user's conversation, dashboard or message returns 404, not 403.
  - Exports need the bearer header (no token in the URL); `Content-Disposition` is exposed through CORS.
  - Audit `tokens` is an int total, plus `tokens_input` and `tokens_output`.
  - The SSE `error` event also carries `message`.
  - Extra endpoints: `GET /api/messages/{id}`, `PATCH /api/dashboards/{id}`, `PATCH /api/widgets/{id}`, `PUT /api/datasources/{id}/glossary/{term_id}`, `GET/PUT /api/admin/permissions`, and an optional `ui_language` on ask.
- **Gotchas:**
  - The streaming generator opens its own DB session.
  - The demo datasource cannot be deleted (400).
  - Exports, widget refresh and correction re-run the SQL through `run_readonly` under the requesting user's policy.

### Frontend (owner: frontend) — `frontend/`

- **Stack:** Next.js 16.5 App Router (cacheComponents on, `output: "standalone"`), React 19, Tailwind v4 (tokens set in CSS), ECharts loaded on the client only, lucide icons.
- **Env:**
  - `NEXT_PUBLIC_API_URL`, default `http://localhost:8000`.
  - `NEXT_PUBLIC_MOCK=1` runs a fake backend in the browser; to reseed it, clear localStorage key `qm.mock`.
- **Screens:**
  - `/login`: split layout with quick-login cards.
  - `/`: chat, with streamed stage progress, answer card, chart switcher, SQL panel with Edit SQL for analyst/admin, pin, export and feedback.
  - `/dashboards`
  - `/admin` with 8 tabs: Sources, Dictionnaire (including the ER diagram), Glossaire, Utilisateurs, Permissions, Audit, Usage, Paramètres. An analyst sees a read-only subset.
- **Gotchas:**
  - With cacheComponents on, never call `useSearchParams()` outside `<Suspense>`, and never call `Date.now()` or `Math.random()` during render: they break the build ("blocking-prerender").
  - Global focus styles must stay in `@layer base`.
  - The token lives in `localStorage['qm.token']`; any 401 fires `qm:unauthorized`, which sends the user to /login.
  - Streaming parses SSE from a fetch ReadableStream (POST plus auth header, so no EventSource).
  - Settings only sends the keys that changed (`''` clears an override).
  - The map outline is hand-traced and approximate.
  - The ER diagram and the Permissions tab only show what the admin role itself can see.

### Benchmark & evaluation (owner: bench) — `benchmark/`, `backend/app/eval/`

- **Commands** (run from `backend/`):
  - `uv run python -m app.eval.validate_questions [--strict]`: run after ANY change to the JSONL files or to the demo generator.
  - `uv run python -m app.eval.run_benchmark --provider anthropic [--model …] [--lang darija] [--ids q001,q007] [--limit N] [--concurrency 4]` writes `benchmark/results/<UTC>.json` and `.md`.
  - `uv run python -m app.eval.compare --providers anthropic,ollama:qwen2.5-coder:7b [--studies providers,prompting,correction,language]`
- **Question set:** 150 questions (60 fr, 50 en, 40 darija; 60 easy, 60 medium, 30 hard). The 7 showcase questions are included; #7 is a follow-up of #1 (`context_question`).
- **Strict accuracy:**
  - Rows are compared as multisets, or in order when `order_matters`.
  - Column order is ignored, but the column count must match.
  - Numbers and purely numeric strings are rounded to 2 decimals, halves up.
  - A second score also accepts extra predicted columns.
- **Few-shot:** the pool always excludes the question being asked. The showcase questions are in both files on purpose.
- **"had l3am" / "l3am li fat"** in the reference SQL are measured from `MAX(ventes.date_vente)` (2025), not from today's date.
- **Without self-correction:** a question counts only if `attempts == 1`, which is exact.
- **Cost** is priced at the main model only.

### Integration & fixes log

- **Integration pass:**
  - 42 of 42 live API checks passed in demo mode on an empty app DB: showcase questions 1–7, streaming, 4 attack questions blocked with the ventes count unchanged at 34 721, metier refused salaries, dashboards, the 3 exports, admin 403/401/404.
  - The login preview figures were corrected to the real data (30 218 832 MAD, +15,1 %).
- **Security fixes:**
  - hidden column readable through `JOIN … USING` (critical)
  - masking bypasses through UNION, CTE column lists and `*` (high)
  - weak default JWT secret and seeded accounts outside dev (high)
  - printf DoS (medium)
  - unvalidated dictionary drafts reaching the AI (high)
  - stale analysis after a manual SQL correction
  - demo mode answering a different question with high confidence

  Regression tests are in `tests/ai/test_security_regressions.py` and `tests/core/test_security_regressions.py`.
- **Frontend fixes:**
  - Permissions tab
  - Settings no longer saves the effective model
  - phone overflow
  - scrolling to the answer
  - stream error event kept
  - SQL formatting
  - export filenames
  - chart polish
  - Morocco map
  - ER diagram
  - fonts vendored, so the build needs no network
- **Known quirk:** the browser devtools show `net::ERR_ABORTED` on `/api/chat/ask/stream` even though the answer renders completely. It is probably how devtools reports the stream closing; look into it only if streaming misbehaves.
