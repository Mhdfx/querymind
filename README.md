# QueryMind

**Assistant BI conversationnel Text-to-SQL** (PFA-13, EMSI Casablanca, 5e année IADA).

Un utilisateur métier pose une question en **français, anglais ou darija** (« chhal bi3na f Casablanca f 2025 ? »).
QueryMind génère le SQL, le vérifie (guard sqlglot + RBAC), l'exécute en **lecture seule**, puis
renvoie un **tableau, un graphique, une explication en langage clair, des insights et 3 questions
de relance**. Il fonctionne sans aucune clé API grâce au **mode démo hors-ligne**. On le branche sur
Claude (Anthropic) ou sur un modèle local (Ollama) en changeant une variable d'environnement.

> Captures d'écran : _à ajouter_ (`docs/screenshots/login.png`, `chat.png`, `dashboards.png`, `admin.png`).

## Fonctionnalités

- Chat multilingue (FR / EN / darija) avec suivi de conversation (« Et compare avec le T3 2024 »).
- Pipeline multi-agents LangGraph : filtre de prompt → routeur → schema linking → génération SQL →
  guard → exécution → auto-correction (3 essais max) → analyste (graphique, résumé, insights).
- Sécurité en profondeur : filtre anti-injection, une seule requête `SELECT` autorisée (AST),
  connexion en lecture seule, colonnes masquées ou cachées selon le rôle (admin / analyst / metier), journal d'audit.
- Tableaux de bord épinglables, exports CSV / XLSX / PDF, dictionnaire de données et glossaire métier.
- Administration : sources de données (SQLite, PostgreSQL, MySQL, import CSV/XLSX), utilisateurs,
  permissions, audit, statistiques d'usage, choix du LLM à chaud.
- Base de démo « Distribution Maroc » : environ 130 000 lignes réalistes (2023-2025), avec saisonnalité et anomalies volontaires.
- Benchmark de 150 questions (60 fr, 50 en, 40 darija), mesuré en Execution Accuracy.

## Démarrage rapide (Windows, PowerShell)

Prérequis : [uv](https://docs.astral.sh/uv/) et Node.js 20 ou plus.

```powershell
git clone <url-du-depot> querymind; cd querymind
.\scripts\dev.ps1
# -> http://localhost:3000, cliquez sur une carte de connexion rapide (mot de passe : password)
```

`dev.ps1` installe les dépendances au premier lancement, puis ouvre deux fenêtres : le backend sur le
port 8000 (il construit la base de démo au premier démarrage, environ 3 s) et le frontend sur le port 3000.
Options : `-Mock` (frontend seul avec de fausses données), `-BackendPort` / `-FrontendPort`, `-NoBrowser`,
`-Test` (lint + tests + build). Si les scripts sont bloqués :
`powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1`.

<details><summary>Lancement manuel (deux terminaux)</summary>

```powershell
cd backend;  uv sync; uv run uvicorn app.main:app --reload --port 8000
cd frontend; npm install; npm run dev
```
</details>

### Avec Docker (PostgreSQL + backend + frontend)

```powershell
Copy-Item .env.example .env      # optionnel : tout a une valeur par défaut
docker compose up -d --build
# -> http://localhost:3000   (API : http://localhost:8000/docs)
```

La base applicative (utilisateurs, conversations, audit) est dans PostgreSQL 16 (image pgvector).
La base de démo et les imports sont dans le volume `backend-data`. Redis est optionnel et pas encore
utilisé : `docker compose --profile cache up -d`.

Comptes de démo (uniquement avec `APP_ENV=dev`, mot de passe `password`) :

| e-mail | rôle |
|---|---|
| `admin@querymind.ma` | admin |
| `analyste@querymind.ma` | analyst (voit les salaires, données personnelles masquées) |
| `metier@querymind.ma` | metier (salaires cachés, données sensibles masquées) |

## Passer à un vrai LLM

Par défaut, `LLM_PROVIDER=demo` : le système retrouve la question connue la plus proche et renvoie
son SQL de référence. Ce mode sert aux démos et aux tests, il est signalé dans l'interface par un badge
« Mode démo ». Pour un vrai modèle, renseignez `backend/.env` (lancement local) ou `.env` (Docker) :

```powershell
# Claude (Anthropic)
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
LLM_MODEL=claude-opus-5-5          # optionnel (valeur par défaut)

# ou modèle local avec Ollama
ollama pull qwen2.5-coder:3b
LLM_PROVIDER=ollama
LLM_MODEL=qwen2.5-coder:3b
OLLAMA_BASE_URL=http://localhost:11434   # Docker : http://host.docker.internal:11434
```

Redémarrez ensuite le backend. Un administrateur peut aussi changer de fournisseur ou de modèle à chaud,
sans redémarrer : **Admin → Paramètres**. Toutes les variables sont documentées dans `backend/.env.example`.

## Architecture

```mermaid
flowchart LR
  U([Utilisateur<br/>FR / EN / darija]) --> FE[Frontend<br/>Next.js 16 · Tailwind · ECharts]
  FE -- "REST + SSE (JWT)" --> API[Backend FastAPI<br/>auth · RBAC · audit · exports]
  API --> APPDB[(Base applicative<br/>SQLite / PostgreSQL)]
  API --> AI
  subgraph AI [Moteur IA - LangGraph, sans état]
    direction LR
    F[Filtre<br/>de prompt] --> R[Routeur<br/>langue + intention] --> S[Schema<br/>linking] --> G[Agent SQL<br/>few-shot + glossaire]
    G --> GU[SQL Guard<br/>sqlglot + RBAC] --> X[Exécuteur<br/>lecture seule]
    X -- erreur --> C[Correcteur<br/>3 essais max] --> GU
    X --> AN[Analyste<br/>graphique · résumé · insights]
  end
  G -. appels .-> LLM{{LLM : demo / Claude / Ollama}}
  X --> BIZ[(Base métier<br/>Distribution Maroc ou source client)]
```

| Dossier | Contenu |
|---|---|
| `backend/app/ai` | moteur IA (pipeline, guard, exécuteur, masquage, graphiques, fournisseurs LLM) |
| `backend/app/api`, `services`, `db`, `auth` | API REST, logique métier, modèles SQLAlchemy, JWT |
| `backend/app/demo` | générateur déterministe de la base de démo |
| `backend/app/eval`, `benchmark/` | benchmark (150 questions, few-shot, runner, comparaisons) |
| `frontend/` | interface Next.js (chat, tableaux de bord, administration) |

Les interfaces entre modules sont figées dans [`CONTRACT.md`](CONTRACT.md). Le guide de maintenance
(« où changer quoi ») est dans [`HANDOFF.md`](HANDOFF.md).

## Benchmark

Depuis `backend/` :

```powershell
uv run python -m app.eval.validate_questions                 # vérifie les 150 questions et leur SQL de référence
uv run python -m app.eval.run_benchmark --provider anthropic # ou ollama ; --lang darija --limit 20 --ids q001,q007
uv run python -m app.eval.compare --providers anthropic,ollama:qwen2.5-coder:7b
```

Les résultats sont écrits dans `benchmark/results/<horodatage>.json` et `.md`. Métriques : Execution
Accuracy, taux de SQL valide, gain de l'auto-correction, latence médiane et p90, tokens, coût par question,
avec un détail par langue, difficulté et catégorie. En `--provider demo`, le score est d'environ 100 %
par construction (le mode démo relit le SQL de référence) : il ne mesure pas un modèle.

## Qualité

```powershell
.\scripts\dev.ps1 -Test     # ruff + pytest (backend), eslint + next build (frontend)
```

La CI GitHub Actions (`.github/workflows/ci.yml`) lance les mêmes vérifications, puis construit les images Docker.
Les tests n'appellent jamais le réseau.
