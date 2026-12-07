// Typed client for the QueryMind HTTP API (CONTRACT.md §5). JWT bearer stored in localStorage.
// NEXT_PUBLIC_MOCK=1 routes every call to an in-browser fake backend (src/lib/mock.ts).
import type {
  AskResult,
  AuditEntry,
  ChatMessage,
  Conversation,
  ConversationSummary,
  Dashboard,
  DashboardSummary,
  DataSource,
  DevAccount,
  Dialect,
  Dictionary,
  GlossaryTerm,
  Health,
  LlmSettings,
  LlmSettingsPatch,
  LoginResponse,
  RolePermission,
  SchemaWithDictionary,
  Stats,
  StreamEvent,
  User,
  UserInput,
  Widget,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
export const MOCK = process.env.NEXT_PUBLIC_MOCK === "1";

const TOKEN_KEY = "qm.token";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export const tokenStore = {
  get: (): string | null => (typeof window === "undefined" ? null : window.localStorage.getItem(TOKEN_KEY)),
  set: (t: string) => window.localStorage.setItem(TOKEN_KEY, t),
  clear: () => window.localStorage.removeItem(TOKEN_KEY),
};

/** Fired when the server rejects the token, so the auth layer can redirect to /login. */
export const UNAUTHORIZED_EVENT = "qm:unauthorized";

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

async function loadMock() {
  return import("./mock");
}

function authHeaders(): Record<string, string> {
  const token = tokenStore.get();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function errorFrom(res: Response): Promise<ApiError> {
  let detail = `HTTP ${res.status}`;
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") detail = body.detail;
    else if (Array.isArray(body?.detail)) detail = body.detail.map((d: { msg?: string }) => d.msg).join(" · ");
  } catch {
    /* non-JSON error body */
  }
  if (res.status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  return new ApiError(res.status, detail);
}

async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  if (MOCK) {
    const m = await loadMock();
    return m.mockRequest(method, path, body, tokenStore.get()) as Promise<T>;
  }
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method,
      headers: { ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...authHeaders() },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, `NETWORK:${API_URL}`);
  }
  if (!res.ok) throw await errorFrom(res);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/** Parses a text/event-stream body into StreamEvents. */
async function readSse(res: Response, onEvent: (e: StreamEvent) => void) {
  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.search(/\r?\n\r?\n/)) !== -1) {
      const chunk = buf.slice(0, idx);
      buf = buf.slice(idx).replace(/^\r?\n\r?\n/, "");
      const data = chunk
        .split(/\r?\n/)
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).trimStart())
        .join("\n");
      if (data) {
        try {
          onEvent(JSON.parse(data) as StreamEvent);
        } catch {
          /* ignore keep-alives / malformed lines */
        }
      }
    }
  }
}

export interface AskBody {
  question: string;
  datasource_id: number;
  conversation_id?: number | null;
  /** UI language, used for stage messages until the question language is known. */
  ui_language?: "fr" | "en";
}

/** Extracts the filename from a Content-Disposition header (RFC 5987 filename* first). */
export function filenameFromDisposition(h: string | null): string | null {
  if (!h) return null;
  const star = h.match(/filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/);
  if (star) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""));
    } catch {
      /* fall through */
    }
  }
  const plain = h.match(/filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;]+)/);
  const name = plain?.[1] ?? plain?.[2]?.trim();
  return name || null;
}

export const api = {
  health: () => request<Health>("GET", "/api/health"),

  auth: {
    login: (email: string, password: string) => request<LoginResponse>("POST", "/api/auth/login", { email, password }),
    me: () => request<User>("GET", "/api/auth/me"),
    devAccounts: () => request<DevAccount[]>("GET", "/api/auth/dev-accounts"),
  },

  datasources: {
    list: () => request<DataSource[]>("GET", "/api/datasources"),
    create: (b: { name: string; dialect: Dialect; url: string }) => request<DataSource>("POST", "/api/datasources", b),
    test: (id: number) => request<{ ok: boolean; message: string }>("POST", `/api/datasources/${id}/test`),
    remove: (id: number) => request<void>("DELETE", `/api/datasources/${id}`),
    upload: async (file: File, name?: string): Promise<DataSource> => {
      if (MOCK) return (await loadMock()).mockUpload(file, name);
      const fd = new FormData();
      fd.append("file", file);
      if (name) fd.append("name", name);
      let res: Response;
      try {
        res = await fetch(`${API_URL}/api/datasources/upload`, { method: "POST", headers: authHeaders(), body: fd });
      } catch {
        throw new ApiError(0, `NETWORK:${API_URL}`);
      }
      if (!res.ok) throw await errorFrom(res);
      return res.json();
    },
    schema: async (id: number): Promise<SchemaWithDictionary> => {
      const raw = await request<Partial<SchemaWithDictionary>>("GET", `/api/datasources/${id}/schema`);
      return { dialect: raw.dialect ?? "sqlite", tables: raw.tables ?? [], dictionary: raw.dictionary ?? {} };
    },
    generateDictionary: (id: number) => request<Dictionary>("POST", `/api/datasources/${id}/dictionary/generate`),
    saveDictionary: (id: number, d: Dictionary) => request<Dictionary>("PUT", `/api/datasources/${id}/dictionary`, d),
    glossary: (id: number) => request<GlossaryTerm[]>("GET", `/api/datasources/${id}/glossary`),
    addTerm: (id: number, b: Omit<GlossaryTerm, "id">) => request<GlossaryTerm>("POST", `/api/datasources/${id}/glossary`, b),
    removeTerm: (id: number, termId: number) => request<void>("DELETE", `/api/datasources/${id}/glossary/${termId}`),
  },

  chat: {
    ask: (b: AskBody) => request<ChatMessage>("POST", "/api/chat/ask", b),
    /**
     * Streams pipeline stages, resolves with the final ChatMessage.
     * Falls back to the plain endpoint if streaming is unavailable.
     */
    askStream: async (b: AskBody, onEvent: (e: StreamEvent) => void, signal?: AbortSignal): Promise<ChatMessage> => {
      if (MOCK) return (await loadMock()).mockAskStream(b, onEvent, tokenStore.get(), signal);
      let res: Response;
      try {
        res = await fetch(`${API_URL}/api/chat/ask/stream`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...authHeaders() },
          body: JSON.stringify(b),
          signal,
        });
      } catch (e) {
        if ((e as Error).name === "AbortError") throw e;
        throw new ApiError(0, `NETWORK:${API_URL}`);
      }
      if (res.status === 404 || res.status === 405) return api.chat.ask(b);
      if (!res.ok) throw await errorFrom(res);
      let result: ChatMessage | null = null;
      let error: string | null = null;
      await readSse(res, (e) => {
        if (e.type === "result") result = e.message;
        else if (e.type === "error") {
          error = e.error;
          // A failed turn is still persisted server-side: keep the real message (real id + conversation).
          if (e.message) result = e.message;
        }
        onEvent(e);
      });
      if (result) return result;
      throw new ApiError(500, error ?? "Stream ended without a result");
    },
  },

  conversations: {
    list: (q?: string) => request<ConversationSummary[]>("GET", `/api/conversations${q ? `?q=${encodeURIComponent(q)}` : ""}`),
    get: (id: number) => request<Conversation>("GET", `/api/conversations/${id}`),
    update: (id: number, b: { title?: string; favorite?: boolean }) => request<ConversationSummary>("PATCH", `/api/conversations/${id}`, b),
    remove: (id: number) => request<void>("DELETE", `/api/conversations/${id}`),
  },

  messages: {
    feedback: (id: number, rating: 1 | -1, comment?: string) => request<unknown>("POST", `/api/messages/${id}/feedback`, { rating, comment }),
    correct: (id: number, sql: string) => request<ChatMessage>("POST", `/api/messages/${id}/correct`, { sql }),
    /** Downloads the export as a Blob (auth header required, so no plain <a href>), with the server's filename. */
    exportFile: async (id: number, format: "csv" | "xlsx" | "pdf"): Promise<{ blob: Blob; filename: string }> => {
      const fallback = `querymind-${id}.${format}`;
      if (MOCK) return { blob: await (await loadMock()).mockExport(id, format), filename: fallback };
      let res: Response;
      try {
        res = await fetch(`${API_URL}/api/messages/${id}/export?format=${format}`, { headers: authHeaders() });
      } catch {
        throw new ApiError(0, `NETWORK:${API_URL}`);
      }
      if (!res.ok) throw await errorFrom(res);
      return { blob: await res.blob(), filename: filenameFromDisposition(res.headers.get("Content-Disposition")) ?? fallback };
    },
  },

  dashboards: {
    list: () => request<DashboardSummary[]>("GET", "/api/dashboards"),
    create: (name: string) => request<DashboardSummary>("POST", "/api/dashboards", { name }),
    get: (id: number) => request<Dashboard>("GET", `/api/dashboards/${id}`),
    remove: (id: number) => request<void>("DELETE", `/api/dashboards/${id}`),
    addWidget: (id: number, message_id: number, title: string) => request<Widget>("POST", `/api/dashboards/${id}/widgets`, { message_id, title }),
    refreshWidget: (wid: number) => request<Widget>("POST", `/api/widgets/${wid}/refresh`),
    removeWidget: (wid: number) => request<void>("DELETE", `/api/widgets/${wid}`),
  },

  admin: {
    audit: (limit = 50, offset = 0) => request<AuditEntry[]>("GET", `/api/admin/audit?limit=${limit}&offset=${offset}`),
    stats: () => request<Stats>("GET", "/api/admin/stats"),
    getSettings: () => request<LlmSettings>("GET", "/api/admin/settings"),
    putSettings: (s: LlmSettingsPatch) => request<LlmSettings>("PUT", "/api/admin/settings", s),
    permissions: () => request<RolePermission[]>("GET", "/api/admin/permissions"),
    putPermission: (p: RolePermission) =>
      request<RolePermission>("PUT", "/api/admin/permissions", {
        role: p.role,
        datasource_id: p.datasource_id,
        allowed_tables: p.allowed_tables,
        hidden_columns: p.hidden_columns,
        masked_columns: p.masked_columns,
      }),
    users: () => request<User[]>("GET", "/api/admin/users"),
    createUser: (u: UserInput) => request<User>("POST", "/api/admin/users", u),
    updateUser: (id: number, u: Partial<UserInput>) => request<User>("PATCH", `/api/admin/users/${id}`, u),
    removeUser: (id: number) => request<void>("DELETE", `/api/admin/users/${id}`),
  },
};

export type { AskResult };

/** Human-readable message for any thrown value. */
export function errorMessage(e: unknown, offlineMsg: (url: string) => string): string {
  if (e instanceof ApiError) {
    if (e.status === 0 && e.message.startsWith("NETWORK:")) return offlineMsg(e.message.slice(8));
    return e.message;
  }
  return e instanceof Error ? e.message : String(e);
}
