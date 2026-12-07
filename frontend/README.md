# QueryMind — frontend

Next.js 16 (App Router) + TypeScript + Tailwind v4 + Apache ECharts.

```bash
npm install
npm run dev                          # http://localhost:3000, talks to NEXT_PUBLIC_API_URL (default http://localhost:8000)
NEXT_PUBLIC_MOCK=1 npm run dev       # no backend needed: in-browser fake API with realistic data
npm run lint && npm run build        # quality gates
```

Screens: `/login`, `/` (assistant), `/dashboards`, `/admin` (admin; analyst read-only subset).
See the repo HANDOFF.md "Frontend" section for where to change things.
