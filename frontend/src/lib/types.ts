// Types mirroring CONTRACT.md §5 / §6 and backend/app/ai/contracts.py.
// Field names are fixed by the contract: do not rename.

export type Role = "admin" | "analyst" | "metier";
export type Dialect = "sqlite" | "postgresql" | "mysql";
export type ChartType = "bar" | "line" | "pie" | "kpi" | "table" | "scatter" | "map";
export type AskStatus = "ok" | "clarification" | "off_topic" | "error";
export type Stage = "routing" | "schema" | "sql" | "guard" | "execute" | "correct" | "analyze";

export interface User {
  id: number;
  email: string;
  name: string;
  role: Role;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

export interface DevAccount {
  email: string;
  role: Role;
  name: string;
}

export interface Health {
  status: string;
  llm_provider: string;
  llm_model: string;
  demo_mode: boolean;
}

export interface DataSource {
  id: number;
  name: string;
  dialect: Dialect;
  url?: string;
  created_at?: string;
  /** The seeded demo datasource: the backend refuses to delete it. */
  is_demo?: boolean;
}

export interface ResultColumn {
  name: string;
  type: "text" | "number" | "date";
}

export interface ChartSpec {
  type: ChartType;
  x: string | null;
  y: string[];
  series: string | null;
  title: string | null;
}

export interface Insight {
  kind: "peak" | "drop" | "anomaly" | "trend";
  text: string;
}

export type Cell = string | number | boolean | null;

export interface AskResult {
  status: AskStatus;
  question: string;
  language: "fr" | "en" | "darija";
  intent: "data" | "off_topic" | "clarification" | "greeting";
  sql: string | null;
  sql_explanation: string | null;
  columns: ResultColumn[];
  rows: Cell[][];
  row_count: number;
  truncated: boolean;
  chart: ChartSpec | null;
  summary: string | null;
  follow_ups: string[];
  insights: Insight[];
  confidence: number;
  attempts: number;
  tables_used: string[];
  masked_columns: string[];
  clarification_question: string | null;
  error: string | null;
  latency_ms: number;
  tokens: { input: number; output: number };
  provider: string;
  model: string;
  demo_mode: boolean;
}

export interface ChatMessage extends AskResult {
  id: number;
  conversation_id: number;
  created_at: string;
  feedback: 1 | -1 | null;
}

export interface ConversationSummary {
  id: number;
  title: string;
  datasource_id: number;
  favorite: boolean;
  updated_at: string;
}

export interface Conversation {
  id: number;
  title: string;
  favorite: boolean;
  datasource_id?: number;
  messages: ChatMessage[];
}

export type StreamEvent =
  | { type: "stage"; stage: Stage; message: string }
  | { type: "result"; message: ChatMessage }
  | { type: "error"; error: string; message?: ChatMessage };

export interface QueryResult {
  columns: ResultColumn[];
  rows: Cell[][];
  row_count: number;
  truncated: boolean;
  masked_columns: string[];
  sql: string;
}

export interface Widget {
  id: number;
  title: string;
  message_id: number;
  sql: string;
  datasource_id: number;
  chart: ChartSpec | null;
  result: QueryResult | null;
  refreshed_at: string | null;
  position: number;
}

export interface DashboardSummary {
  id: number;
  name: string;
  widget_count?: number;
  updated_at?: string;
}

export interface Dashboard {
  id: number;
  name: string;
  widgets: Widget[];
}

export interface ColumnInfo {
  name: string;
  type: string;
  nullable?: boolean;
  primary_key?: boolean;
  foreign_key?: string | null;
  sample_values?: unknown[];
}

export interface TableInfo {
  name: string;
  columns: ColumnInfo[];
  row_count?: number | null;
}

export interface TableDoc {
  description: string;
  columns: Record<string, string>;
  validated: boolean;
}

export type Dictionary = Record<string, TableDoc>;

export interface SchemaWithDictionary {
  dialect: Dialect;
  tables: TableInfo[];
  dictionary: Dictionary;
}

export interface GlossaryTerm {
  id: number;
  term: string;
  definition: string;
  sql_hint: string | null;
}

export interface AuditEntry {
  id: number;
  at: string;
  user_email: string;
  question: string;
  sql: string | null;
  status: string;
  latency_ms: number;
  tokens: number | { input: number; output: number } | null;
  error: string | null;
}

export interface Stats {
  questions_total: number;
  success_rate: number;
  avg_latency_ms: number;
  p90_latency_ms: number;
  tokens_total: number;
  by_day: { day: string; count: number }[];
  feedback_up: number;
  feedback_down: number;
}

export interface LlmSettings {
  llm_provider: string;
  llm_model: string;
  llm_fast_model: string;
  /** Runtime overrides actually stored (keys absent = env default). */
  overrides?: Partial<Record<"llm_provider" | "llm_model" | "llm_fast_model", string>>;
  providers?: string[];
}

/** PUT body: only the keys to change; "" clears that override. */
export type LlmSettingsPatch = Partial<Record<"llm_provider" | "llm_model" | "llm_fast_model", string>>;

/** RBAC rule for a role, global (datasource_id null) or for one datasource. allowed_tables null = all. */
export interface RolePermission {
  id?: number;
  role: Role;
  datasource_id: number | null;
  allowed_tables: string[] | null;
  hidden_columns: Record<string, string[]>;
  masked_columns: Record<string, string[]>;
}

export interface UserInput {
  email: string;
  name: string;
  role: Role;
  password?: string;
}
