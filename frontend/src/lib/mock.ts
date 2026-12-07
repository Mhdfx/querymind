// In-browser fake backend for NEXT_PUBLIC_MOCK=1. Mirrors CONTRACT §5 routes closely enough to
// develop and demo the UI with no server. State persists in localStorage ("qm.mock").
import type { AskBody } from "./api";
import { ApiError } from "./api";
import {
  MOCK_AUDIT,
  MOCK_DATASOURCES,
  MOCK_DEV_ACCOUNTS,
  MOCK_DICTIONARY,
  MOCK_GLOSSARY,
  MOCK_STATS,
  MOCK_TABLES,
  MOCK_USERS,
  mockAnswer,
} from "./mock-data";
import { toCsv } from "./format";
import type {
  ChatMessage,
  Conversation,
  DataSource,
  Dictionary,
  GlossaryTerm,
  LlmSettings,
  RolePermission,
  Stage,
  StreamEvent,
  User,
  Widget,
} from "./types";

interface MockState {
  seq: number;
  users: (User & { password: string })[];
  datasources: DataSource[];
  conversations: (Conversation & { owner: number; datasource_id: number; updated_at: string })[];
  dashboards: { id: number; name: string; owner: number; widgets: Widget[] }[];
  glossary: Record<number, GlossaryTerm[]>;
  dictionary: Record<number, Dictionary>;
  settings: LlmSettings;
  permissions?: RolePermission[];
}

const KEY = "qm.mock";
let state: MockState | null = null;

function seed(): MockState {
  const now = Date.now();
  const iso = (minsAgo: number) => new Date(now - minsAgo * 60_000).toISOString();
  const q1 = mockAnswer("Quel est le chiffre d'affaires par ville au 3e trimestre 2025 ?");
  const q3 = mockAnswer("Monthly revenue trend in 2024");
  const q6 = mockAnswer("achno homa les categories li jabo ktar CA?");
  const msg = (id: number, conv: number, r: typeof q1, minsAgo: number): ChatMessage => ({ ...r, id, conversation_id: conv, created_at: iso(minsAgo), feedback: null });
  const widget = (id: number, m: ChatMessage, title: string, position: number, minsAgo: number): Widget => ({
    id,
    title,
    message_id: m.id,
    sql: m.sql ?? "",
    datasource_id: 1,
    chart: m.chart,
    result: { columns: m.columns, rows: m.rows, row_count: m.row_count, truncated: m.truncated, masked_columns: m.masked_columns, sql: m.sql ?? "" },
    refreshed_at: iso(minsAgo),
    position,
  });
  const m1 = msg(101, 11, q1, 180);
  const m3 = msg(102, 12, q3, 1500);
  const m6 = msg(103, 13, q6, 3000);
  return {
    seq: 1000,
    users: structuredClone(MOCK_USERS),
    datasources: structuredClone(MOCK_DATASOURCES),
    conversations: [11, 12, 13].flatMap((id) => {
      const m = id === 11 ? m1 : id === 12 ? m3 : m6;
      return [2, 3, 1].map((owner) => ({
        id: id + owner * 100,
        owner,
        title: m.question,
        favorite: id === 12,
        datasource_id: 1,
        updated_at: m.created_at,
        messages: [{ ...m, conversation_id: id + owner * 100 }],
      }));
    }),
    dashboards: [2, 3, 1].map((owner) => ({
      id: 20 + owner,
      owner,
      name: "Pilotage commercial 2025",
      widgets: [widget(owner * 10 + 1, m1, "CA par ville — T3 2025", 0, 42), widget(owner * 10 + 2, m3, "Tendance mensuelle 2024", 1, 42), widget(owner * 10 + 3, m6, "CA par catégorie", 2, 300)],
    })),
    glossary: { 1: structuredClone(MOCK_GLOSSARY) },
    dictionary: { 1: structuredClone(MOCK_DICTIONARY) },
    settings: { llm_provider: "demo", llm_model: "demo", llm_fast_model: "" },
  };
}

function db(): MockState {
  if (state) return state;
  try {
    const raw = window.localStorage.getItem(KEY);
    state = raw ? (JSON.parse(raw) as MockState) : seed();
  } catch {
    state = seed();
  }
  return state;
}
function save() {
  if (state) window.localStorage.setItem(KEY, JSON.stringify(state));
}
const nextId = () => ++db().seq;
const delay = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });

function currentUser(token: string | null): User & { password: string } {
  const id = token?.startsWith("mock.") ? Number(token.slice(5)) : NaN;
  const u = db().users.find((x) => x.id === id);
  if (!u) {
    window.dispatchEvent(new Event("qm:unauthorized"));
    throw new ApiError(401, "Session expirée");
  }
  return u;
}
const strip = (u: User & { password?: string }): User => ({ id: u.id, email: u.email, name: u.name, role: u.role });
const requireAdmin = (u: User) => {
  if (u.role !== "admin") throw new ApiError(403, "Réservé aux administrateurs");
};

function maskUrl(url: string) {
  return url.replace(/(\/\/[^:/]+:)([^@]+)(@)/, "$1****$3");
}

function answerFor(body: AskBody, user: User): ChatMessage {
  const s = db();
  let conv = body.conversation_id ? s.conversations.find((c) => c.id === body.conversation_id && c.owner === user.id) : undefined;
  if (!conv) {
    conv = { id: nextId(), owner: user.id, title: body.question.slice(0, 80), favorite: false, datasource_id: body.datasource_id, updated_at: "", messages: [] };
    s.conversations.unshift(conv);
  }
  const r = mockAnswer(body.question);
  if (user.role === "metier" && r.columns.some((c) => ["telephone", "email", "cin"].includes(c.name))) {
    r.masked_columns = r.columns.filter((c) => ["telephone", "email", "cin"].includes(c.name)).map((c) => c.name);
  } else if (user.role !== "metier") {
    r.masked_columns = [];
  }
  const m: ChatMessage = { ...r, id: nextId(), conversation_id: conv.id, created_at: new Date().toISOString(), feedback: null };
  conv.messages.push(m);
  conv.updated_at = m.created_at;
  save();
  return m;
}

function findMessage(id: number) {
  for (const c of db().conversations) {
    const m = c.messages.find((x) => x.id === id);
    if (m) return { conv: c, m };
  }
  throw new ApiError(404, "Message introuvable");
}

export async function mockRequest(method: string, fullPath: string, body: unknown, token: string | null): Promise<unknown> {
  await delay(120 + Math.random() * 180);
  const [path, query = ""] = fullPath.split("?");
  const params = new URLSearchParams(query);
  const s = db();
  const b = (body ?? {}) as Record<string, unknown>;
  const seg = path.replace(/^\/api\//, "").split("/");
  const id = (i: number) => Number(seg[i]);

  // public
  if (path === "/api/health") return { status: "ok", llm_provider: s.settings.llm_provider, llm_model: s.settings.llm_model, demo_mode: s.settings.llm_provider === "demo" };
  if (path === "/api/auth/dev-accounts") return MOCK_DEV_ACCOUNTS;
  if (path === "/api/auth/login") {
    const u = s.users.find((x) => x.email.toLowerCase() === String(b.email).toLowerCase() && x.password === b.password);
    if (!u) throw new ApiError(401, "Identifiants invalides");
    return { access_token: `mock.${u.id}`, token_type: "bearer", user: strip(u) };
  }

  const user = currentUser(token);
  if (path === "/api/auth/me") return strip(user);

  // datasources
  if (seg[0] === "datasources") {
    if (seg.length === 1 && method === "GET") return s.datasources.map((d) => ({ ...d, url: d.url ? maskUrl(d.url) : undefined }));
    if (seg.length === 1 && method === "POST") {
      requireAdmin(user);
      const d: DataSource = { id: nextId(), name: String(b.name), dialect: b.dialect as DataSource["dialect"], url: maskUrl(String(b.url)), created_at: new Date().toISOString() };
      s.datasources.push(d);
      save();
      return d;
    }
    const dsId = id(1);
    if (seg[2] === "test") {
      requireAdmin(user);
      await delay(600);
      const d = s.datasources.find((x) => x.id === dsId);
      return d?.dialect === "sqlite" ? { ok: true, message: "Connexion réussie (lecture seule) — 10 tables détectées." } : { ok: false, message: "Hôte injoignable : db.local:5432 (timeout 5 s)." };
    }
    if (seg.length === 2 && method === "DELETE") {
      requireAdmin(user);
      s.datasources = s.datasources.filter((x) => x.id !== dsId);
      save();
      return undefined;
    }
    if (seg[2] === "schema") {
      const tables = user.role === "metier" ? MOCK_TABLES.map((t) => (t.name === "commerciaux" ? { ...t, columns: t.columns.filter((c) => c.name !== "salaire_mensuel") } : t)) : MOCK_TABLES;
      return { dialect: "sqlite", tables: dsId === 1 ? tables : tables.slice(0, 3), dictionary: s.dictionary[dsId] ?? {} };
    }
    if (seg[2] === "dictionary" && seg[3] === "generate") {
      requireAdmin(user);
      await delay(900);
      const gen: Dictionary = {};
      for (const t of MOCK_TABLES) {
        const existing = s.dictionary[dsId]?.[t.name];
        gen[t.name] = existing ?? {
          description: `Table « ${t.name} » : ${t.columns.length} colonnes, ${t.row_count ?? 0} lignes (proposition IA).`,
          columns: Object.fromEntries(t.columns.filter((c) => !c.primary_key).map((c) => [c.name, `${c.name.replace(/_/g, " ")} (${c.type.toLowerCase()})`])),
          validated: false,
        };
      }
      return gen;
    }
    if (seg[2] === "dictionary" && method === "PUT") {
      requireAdmin(user);
      const d = body as Dictionary;
      for (const k of Object.keys(d)) d[k].validated = true;
      s.dictionary[dsId] = d;
      save();
      return d;
    }
    if (seg[2] === "glossary") {
      s.glossary[dsId] ??= [];
      if (method === "GET") return s.glossary[dsId];
      requireAdmin(user);
      if (method === "POST") {
        const term: GlossaryTerm = { id: nextId(), term: String(b.term), definition: String(b.definition), sql_hint: (b.sql_hint as string) || null };
        s.glossary[dsId].push(term);
        save();
        return term;
      }
      if (method === "DELETE") {
        s.glossary[dsId] = s.glossary[dsId].filter((g) => g.id !== id(3));
        save();
        return undefined;
      }
    }
  }

  if (path === "/api/chat/ask") return answerFor(b as unknown as AskBody, user);

  // conversations
  if (seg[0] === "conversations") {
    const mine = s.conversations.filter((c) => c.owner === user.id);
    if (seg.length === 1) {
      const q = (params.get("q") ?? "").toLowerCase();
      return mine
        .filter((c) => !q || c.title.toLowerCase().includes(q) || c.messages.some((m) => m.question.toLowerCase().includes(q)))
        .sort((a, z) => z.updated_at.localeCompare(a.updated_at))
        .map(({ id, title, datasource_id, favorite, updated_at }) => ({ id, title, datasource_id, favorite, updated_at }));
    }
    const conv = mine.find((c) => c.id === id(1));
    if (!conv) throw new ApiError(404, "Conversation introuvable");
    if (method === "GET") return { id: conv.id, title: conv.title, favorite: conv.favorite, datasource_id: conv.datasource_id, messages: conv.messages };
    if (method === "PATCH") {
      if (typeof b.title === "string") conv.title = b.title;
      if (typeof b.favorite === "boolean") conv.favorite = b.favorite;
      save();
      return { id: conv.id, title: conv.title, datasource_id: conv.datasource_id, favorite: conv.favorite, updated_at: conv.updated_at };
    }
    if (method === "DELETE") {
      s.conversations = s.conversations.filter((c) => c !== conv);
      save();
      return undefined;
    }
  }

  // messages
  if (seg[0] === "messages") {
    const { m } = findMessage(id(1));
    if (seg[2] === "feedback") {
      m.feedback = b.rating === -1 ? -1 : 1;
      save();
      return { ok: true };
    }
    if (seg[2] === "correct") {
      if (user.role === "metier") throw new ApiError(403, "Réservé aux analystes");
      await delay(500);
      m.sql = String(b.sql);
      m.attempts += 1;
      m.confidence = 1;
      save();
      return m;
    }
  }

  // dashboards & widgets
  if (seg[0] === "dashboards") {
    const mine = s.dashboards.filter((d) => d.owner === user.id);
    if (seg.length === 1 && method === "GET") return mine.map((d) => ({ id: d.id, name: d.name, widget_count: d.widgets.length }));
    if (seg.length === 1 && method === "POST") {
      const d = { id: nextId(), name: String(b.name), owner: user.id, widgets: [] };
      s.dashboards.push(d);
      save();
      return { id: d.id, name: d.name, widget_count: 0 };
    }
    const d = mine.find((x) => x.id === id(1));
    if (!d) throw new ApiError(404, "Tableau de bord introuvable");
    if (seg.length === 2 && method === "GET") return { id: d.id, name: d.name, widgets: [...d.widgets].sort((a, z) => a.position - z.position) };
    if (seg.length === 2 && method === "DELETE") {
      s.dashboards = s.dashboards.filter((x) => x !== d);
      save();
      return undefined;
    }
    if (seg[2] === "widgets") {
      const { m } = findMessage(Number(b.message_id));
      const w: Widget = {
        id: nextId(),
        title: String(b.title || m.question),
        message_id: m.id,
        sql: m.sql ?? "",
        datasource_id: 1,
        chart: m.chart,
        result: { columns: m.columns, rows: m.rows, row_count: m.row_count, truncated: m.truncated, masked_columns: m.masked_columns, sql: m.sql ?? "" },
        refreshed_at: new Date().toISOString(),
        position: d.widgets.length,
      };
      d.widgets.push(w);
      save();
      return w;
    }
  }
  if (seg[0] === "widgets") {
    for (const d of s.dashboards.filter((x) => x.owner === user.id)) {
      const w = d.widgets.find((x) => x.id === id(1));
      if (!w) continue;
      if (method === "DELETE") {
        d.widgets = d.widgets.filter((x) => x !== w);
        save();
        return undefined;
      }
      await delay(500);
      w.refreshed_at = new Date().toISOString();
      save();
      return w;
    }
    throw new ApiError(404, "Widget introuvable");
  }

  // admin
  if (seg[0] === "admin") {
    requireAdmin(user);
    if (seg[1] === "audit") {
      const limit = Number(params.get("limit") ?? 50);
      const offset = Number(params.get("offset") ?? 0);
      return MOCK_AUDIT.slice(offset, offset + limit);
    }
    if (seg[1] === "stats") return MOCK_STATS;
    if (seg[1] === "settings") {
      if (method === "PUT") {
        const patch = body as Partial<LlmSettings>;
        const defaults: LlmSettings = { llm_provider: "demo", llm_model: "demo", llm_fast_model: "" };
        for (const k of ["llm_provider", "llm_model", "llm_fast_model"] as const) {
          if (k in patch) s.settings[k] = patch[k] || defaults[k];
        }
        save();
      }
      return { ...s.settings, overrides: {}, providers: ["demo", "anthropic", "ollama"] };
    }
    if (seg[1] === "permissions") {
      const perms = (s.permissions ??= [
        { id: 1, role: "admin", datasource_id: null, allowed_tables: null, hidden_columns: {}, masked_columns: {} },
        { id: 2, role: "analyst", datasource_id: null, allowed_tables: null, hidden_columns: {}, masked_columns: { clients: ["telephone", "email"] } },
        { id: 3, role: "metier", datasource_id: null, allowed_tables: null, hidden_columns: { commerciaux: ["salaire_mensuel"] }, masked_columns: { clients: ["telephone", "email"] } },
      ]);
      if (method === "PUT") {
        const p = body as RolePermission;
        let row = perms.find((x) => x.role === p.role && x.datasource_id === p.datasource_id);
        if (!row) {
          row = { ...p, id: nextId() };
          perms.push(row);
        } else Object.assign(row, p, { id: row.id });
        save();
        return row;
      }
      return perms;
    }
    if (seg[1] === "users") {
      if (seg.length === 2 && method === "GET") return s.users.map(strip);
      if (seg.length === 2 && method === "POST") {
        if (s.users.some((u) => u.email === b.email)) throw new ApiError(409, "Cet e-mail existe déjà");
        const u = { id: nextId(), email: String(b.email), name: String(b.name), role: b.role as User["role"], password: String(b.password || "password") };
        s.users.push(u);
        save();
        return strip(u);
      }
      const u = s.users.find((x) => x.id === id(2));
      if (!u) throw new ApiError(404, "Utilisateur introuvable");
      if (method === "PATCH") {
        if (b.name) u.name = String(b.name);
        if (b.email) u.email = String(b.email);
        if (b.role) u.role = b.role as User["role"];
        if (b.password) u.password = String(b.password);
        save();
        return strip(u);
      }
      if (method === "DELETE") {
        if (u.id === user.id) throw new ApiError(400, "Vous ne pouvez pas supprimer votre propre compte");
        s.users = s.users.filter((x) => x !== u);
        save();
        return undefined;
      }
    }
  }

  throw new ApiError(404, `Mock: route inconnue ${method} ${path}`);
}

const STAGES: { stage: Stage; message: string; ms: number }[] = [
  { stage: "routing", message: "Détection de l'intention et de la langue", ms: 380 },
  { stage: "schema", message: "Sélection des tables pertinentes", ms: 460 },
  { stage: "sql", message: "Rédaction de la requête SQL", ms: 820 },
  { stage: "guard", message: "Vérification : lecture seule, tables autorisées", ms: 260 },
  { stage: "execute", message: "Exécution en lecture seule", ms: 420 },
  { stage: "analyze", message: "Choix du graphique et rédaction du résumé", ms: 560 },
];

export async function mockAskStream(body: AskBody, onEvent: (e: StreamEvent) => void, token: string | null, signal?: AbortSignal): Promise<ChatMessage> {
  const user = currentUser(token);
  const preview = mockAnswer(body.question);
  const stages = preview.status === "ok" || preview.status === "error" ? STAGES : STAGES.slice(0, 1);
  for (const st of stages) {
    onEvent({ type: "stage", stage: st.stage, message: st.message });
    await delay(st.ms, signal);
  }
  const m = answerFor(body, user);
  onEvent({ type: "result", message: m });
  return m;
}

export async function mockExport(id: number, format: "csv" | "xlsx" | "pdf"): Promise<Blob> {
  await delay(300);
  const { m } = findMessage(id);
  if (format !== "csv") throw new ApiError(501, `EXPORT_UNAVAILABLE:${format}`);
  return new Blob(["﻿" + toCsv(m.columns, m.rows)], { type: "text/csv;charset=utf-8" });
}

export async function mockUpload(file: File, name?: string): Promise<DataSource> {
  await delay(700);
  const d: DataSource = { id: nextId(), name: name || file.name.replace(/\.(csv|xlsx)$/i, ""), dialect: "sqlite", url: `sqlite:///data/uploads/${file.name}.sqlite`, created_at: new Date().toISOString() };
  db().datasources.push(d);
  save();
  return d;
}
