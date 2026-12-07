"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { BookOpen, Pencil, Plus, Trash2, UserPlus } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { formatCompact, formatDateTime, formatNumber } from "@/lib/format";
import type { AuditEntry, GlossaryTerm, LlmSettings, LlmSettingsPatch, Role, Stats, User } from "@/lib/types";
import { Chart } from "../Chart";
import { SqlCode } from "../SqlCode";
import { useToast } from "../Toast";
import { Badge, Button, EmptyState, Field, IconButton, Input, Panel, Select, Spinner, Textarea, cx } from "../ui";

function useOffline() {
  const { t } = useI18n();
  return useCallback((url: string) => t("common.offline", { url }), [t]);
}

/* ---------------- Glossary ---------------- */

export function GlossaryTab({ dsId, readOnly }: { dsId: number; readOnly: boolean }) {
  const { t } = useI18n();
  const toast = useToast();
  const offline = useOffline();
  const [terms, setTerms] = useState<GlossaryTerm[] | null>(null);
  const [form, setForm] = useState({ term: "", definition: "", sql_hint: "" });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    api.datasources
      .glossary(dsId)
      .then((g) => alive && setTerms(g))
      .catch((e) => {
        if (!alive) return;
        setTerms([]);
        toast(errorMessage(e, offline), "error");
      });
    return () => {
      alive = false;
    };
  }, [dsId, toast, offline]);

  const add = async () => {
    setSaving(true);
    try {
      const g = await api.datasources.addTerm(dsId, { term: form.term.trim(), definition: form.definition.trim(), sql_hint: form.sql_hint.trim() || null });
      setTerms((x) => [...(x ?? []), g]);
      setForm({ term: "", definition: "", sql_hint: "" });
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (g: GlossaryTerm) => {
    setTerms((x) => x?.filter((y) => y.id !== g.id) ?? null);
    try {
      await api.datasources.removeTerm(dsId, g.id);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    }
  };

  return (
    <div className={cx("grid grid-cols-1 gap-6", !readOnly && "xl:grid-cols-[minmax(0,1fr)_340px]")}>
      <Panel>
        {terms === null ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : terms.length === 0 ? (
          <EmptyState icon={<BookOpen className="size-5" />} title={t("gl.empty")} />
        ) : (
          <dl>
            {terms.map((g) => (
              <div key={g.id} className="group flex gap-4 border-b border-line/70 px-5 py-4 last:border-0">
                <dt className="w-24 shrink-0 font-medium break-words text-ink sm:w-32">« {g.term} »</dt>
                <dd className="min-w-0 flex-1">
                  <p className="text-sm leading-relaxed text-ink-2">{g.definition}</p>
                  {g.sql_hint && (
                    <div className="mt-2 rounded-lg bg-surface-2 px-3 py-1.5">
                      <SqlCode sql={g.sql_hint} className="!text-[12px]" />
                    </div>
                  )}
                </dd>
                {!readOnly && (
                  <IconButton size="sm" label={t("gl.delete")} onClick={() => remove(g)} className="opacity-60 group-hover:opacity-100 hover:!text-danger">
                    <Trash2 className="size-3.5" />
                  </IconButton>
                )}
              </div>
            ))}
          </dl>
        )}
      </Panel>
      {!readOnly && (
        <Panel className="h-fit p-5">
          <h2 className="text-[14px] font-medium text-ink">{t("gl.add")}</h2>
          <form
            className="mt-4 flex flex-col gap-3.5"
            onSubmit={(e) => {
              e.preventDefault();
              add();
            }}
          >
            <Field label={t("gl.term")}>{(id) => <Input id={id} required value={form.term} onChange={(e) => setForm({ ...form, term: e.target.value })} />}</Field>
            <Field label={t("gl.definition")}>{(id) => <Textarea id={id} rows={3} required value={form.definition} onChange={(e) => setForm({ ...form, definition: e.target.value })} />}</Field>
            <Field label={t("gl.sqlHint")}>
              {(id) => <Input id={id} className="font-mono text-[12.5px]" value={form.sql_hint} onChange={(e) => setForm({ ...form, sql_hint: e.target.value })} />}
            </Field>
            <Button type="submit" variant="primary" icon={<Plus className="size-4" />} loading={saving} disabled={!form.term.trim() || !form.definition.trim()}>
              {t("gl.add")}
            </Button>
          </form>
        </Panel>
      )}
    </div>
  );
}

/* ---------------- Users ---------------- */

const ROLES: Role[] = ["admin", "analyst", "metier"];

export function UsersTab() {
  const { t } = useI18n();
  const { user: me } = useAuth();
  const toast = useToast();
  const offline = useOffline();
  const [users, setUsers] = useState<User[] | null>(null);
  const [editing, setEditing] = useState<User | null>(null);
  const empty = { email: "", name: "", role: "metier" as Role, password: "" };
  const [form, setForm] = useState(empty);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api.admin
      .users()
      .then(setUsers)
      .catch((e) => {
        setUsers([]);
        toast(errorMessage(e, offline), "error");
      });
  }, [toast, offline]);

  const startEdit = (u: User) => {
    setEditing(u);
    setForm({ email: u.email, name: u.name, role: u.role, password: "" });
  };

  const save = async () => {
    setSaving(true);
    try {
      if (editing) {
        const patch: Partial<typeof form> = { email: form.email, name: form.name, role: form.role };
        if (form.password) patch.password = form.password;
        const u = await api.admin.updateUser(editing.id, patch);
        setUsers((x) => x?.map((y) => (y.id === u.id ? u : y)) ?? null);
      } else {
        const u = await api.admin.createUser(form);
        setUsers((x) => [...(x ?? []), u]);
      }
      setEditing(null);
      setForm(empty);
      toast(t("common.saved"), "success");
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (u: User) => {
    if (!window.confirm(t("users.confirmDelete", { email: u.email }))) return;
    try {
      await api.admin.removeUser(u.id);
      setUsers((x) => x?.filter((y) => y.id !== u.id) ?? null);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
      <Panel className="min-w-0 overflow-x-auto">
        {users === null ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : (
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className="border-b border-line text-left text-[12.5px] text-ink-3">
                <th className="px-5 py-3 font-medium">{t("users.name")}</th>
                <th className="px-3 py-3 font-medium">{t("users.email")}</th>
                <th className="px-3 py-3 font-medium">{t("users.role")}</th>
                <th className="px-3 py-3" />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className={cx("border-b border-line/70 last:border-0", editing?.id === u.id && "bg-accent-soft/40")}>
                  <td className="px-5 py-3 font-medium text-ink">{u.name}</td>
                  <td className="px-3 py-3 text-ink-2">{u.email}</td>
                  <td className="px-3 py-3">
                    <Badge tone={u.role === "admin" ? "neutral" : u.role === "analyst" ? "accent" : "saffron"}>{t(`role.${u.role}`)}</Badge>
                  </td>
                  <td className="px-3 py-3">
                    <div className="flex justify-end gap-0.5">
                      <IconButton size="sm" label={`${t("users.edit")} ${u.email}`} onClick={() => startEdit(u)}>
                        <Pencil className="size-3.5" />
                      </IconButton>
                      <IconButton size="sm" label={`${t("users.delete")} ${u.email}`} onClick={() => remove(u)} disabled={u.id === me?.id} className="hover:!text-danger">
                        <Trash2 className="size-3.5" />
                      </IconButton>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
      <Panel className="h-fit p-5">
        <h2 className="text-[14px] font-medium text-ink">{editing ? `${t("users.edit")} · ${editing.name}` : t("users.add")}</h2>
        <form
          className="mt-4 flex flex-col gap-3.5"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <Field label={t("users.name")}>{(id) => <Input id={id} required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
          <Field label={t("users.email")}>{(id) => <Input id={id} type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />}</Field>
          <Field label={t("users.role")}>
            {(id) => (
              <Select id={id} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {t(`role.${r}`)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label={t("users.password")} hint={editing ? t("users.passwordKeep") : undefined}>
            {(id) => <Input id={id} type="password" autoComplete="new-password" required={!editing} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />}
          </Field>
          <div className="flex gap-2">
            {editing && (
              <Button
                variant="ghost"
                onClick={() => {
                  setEditing(null);
                  setForm(empty);
                }}
              >
                {t("common.cancel")}
              </Button>
            )}
            <Button type="submit" variant="primary" className="flex-1" icon={editing ? undefined : <UserPlus className="size-4" />} loading={saving} disabled={!form.name || !form.email || (!editing && !form.password)}>
              {editing ? t("users.save") : t("users.add")}
            </Button>
          </div>
        </form>
      </Panel>
    </div>
  );
}

/* ---------------- Audit ---------------- */

const PAGE = 25;

export function AuditTab() {
  const { t, lang } = useI18n();
  const toast = useToast();
  const offline = useOffline();
  const [rows, setRows] = useState<AuditEntry[] | null>(null);
  const [more, setMore] = useState(true);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState<number | null>(null);

  const load = useCallback(
    async (offset: number) => {
      setLoading(true);
      try {
        const r = await api.admin.audit(PAGE, offset);
        setRows((x) => (offset === 0 ? r : [...(x ?? []), ...r]));
        setMore(r.length === PAGE);
      } catch (e) {
        setRows((x) => x ?? []);
        toast(errorMessage(e, offline), "error");
      } finally {
        setLoading(false);
      }
    },
    [toast, offline],
  );

  useEffect(() => {
    api.admin
      .audit(PAGE, 0)
      .then((r) => {
        setRows(r);
        setMore(r.length === PAGE);
      })
      .catch((e) => {
        setRows([]);
        toast(errorMessage(e, offline), "error");
      });
  }, [toast, offline]);

  const tone = (s: string) => (s === "ok" ? "success" : s === "error" ? "danger" : s === "clarification" ? "saffron" : "neutral");
  const tokens = (v: AuditEntry["tokens"]) => (v == null ? "—" : typeof v === "number" ? formatNumber(v, lang) : formatNumber(v.input + v.output, lang));

  return (
    <Panel className="min-w-0 overflow-x-auto">
      {rows === null ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <>
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-line text-left text-[12.5px] text-ink-3">
                <th className="px-5 py-3 font-medium whitespace-nowrap">{t("audit.at")}</th>
                <th className="px-3 py-3 font-medium">{t("audit.user")}</th>
                <th className="px-3 py-3 font-medium">{t("audit.question")}</th>
                <th className="px-3 py-3 font-medium">{t("audit.status")}</th>
                <th className="px-3 py-3 text-right font-medium">{t("audit.latency")}</th>
                <th className="px-5 py-3 text-right font-medium">{t("audit.tokens")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <Fragment key={r.id}>
                  <tr
                    onClick={() => setOpen(open === r.id ? null : r.id)}
                    className={cx("cursor-pointer border-b border-line/70 hover:bg-surface-2/60", open === r.id && "bg-surface-2/60")}
                  >
                    <td className="tabular px-5 py-2.5 whitespace-nowrap text-ink-3">{formatDateTime(r.at, lang)}</td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-ink-2">{r.user_email}</td>
                    <td className="max-w-[380px] truncate px-3 py-2.5 text-ink">{r.question}</td>
                    <td className="px-3 py-2.5">
                      <Badge tone={tone(r.status)}>{r.status}</Badge>
                    </td>
                    <td className="tabular px-3 py-2.5 text-right text-ink-2">{formatNumber(r.latency_ms, lang)} ms</td>
                    <td className="tabular px-5 py-2.5 text-right text-ink-2">{tokens(r.tokens)}</td>
                  </tr>
                  {open === r.id && (r.sql || r.error) && (
                    <tr className="border-b border-line/70 bg-surface-2/40">
                      <td colSpan={6} className="px-5 py-3">
                        {r.error && <p className="mb-2 text-[13px] text-danger">{r.error}</p>}
                        {r.sql && <SqlCode sql={r.sql} />}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
          {more && (
            <div className="flex justify-center border-t border-line p-3">
              <Button size="sm" variant="ghost" loading={loading} onClick={() => load(rows.length)}>
                {t("audit.more")}
              </Button>
            </div>
          )}
        </>
      )}
    </Panel>
  );
}

/* ---------------- Stats ---------------- */

export function StatsTab() {
  const { t, lang } = useI18n();
  const toast = useToast();
  const offline = useOffline();
  const [s, setS] = useState<Stats | null>(null);

  useEffect(() => {
    api.admin
      .stats()
      .then(setS)
      .catch((e) => toast(errorMessage(e, offline), "error"));
  }, [toast, offline]);

  if (!s)
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );

  const tiles = [
    { label: t("stats.questions"), value: formatNumber(s.questions_total, lang), sub: t("stats.feedback", { up: s.feedback_up, down: s.feedback_down }) },
    { label: t("stats.success"), value: `${formatNumber(s.success_rate * 100, lang, 1)} %`, sub: null, bar: s.success_rate },
    { label: t("stats.latency"), value: `${formatNumber(s.p90_latency_ms / 1000, lang, 2)} s`, sub: t("stats.avgLatency", { v: `${formatNumber(s.avg_latency_ms / 1000, lang, 2)} s` }) },
    { label: t("stats.tokens"), value: formatCompact(s.tokens_total, lang), sub: null },
  ];

  return (
    <div className="flex flex-col gap-6">
      <section className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-line bg-line lg:grid-cols-4">
        {tiles.map((x) => (
          <div key={x.label} className="bg-surface px-5 py-5">
            <p className="text-[12.5px] text-ink-3">{x.label}</p>
            <p className="tabular mt-1.5 text-[1.75rem] leading-none font-semibold tracking-[-0.03em] text-ink">{x.value}</p>
            {x.bar !== undefined && (
              <div className="mt-3 h-1 overflow-hidden rounded-full bg-surface-3" role="presentation">
                <div className="h-full rounded-full bg-accent" style={{ width: `${x.bar * 100}%` }} />
              </div>
            )}
            {x.sub && <p className="mt-2 text-xs text-ink-3">{x.sub}</p>}
          </div>
        ))}
      </section>
      <Panel className="p-5">
        <h2 className="mb-3 text-[14px] font-medium text-ink">{t("stats.perDay")}</h2>
        <Chart
          type="bar"
          spec={{ type: "bar", x: "day", y: ["count"], series: null, title: t("stats.perDay") }}
          columns={[
            { name: "day", type: "date" },
            { name: "count", type: "number" },
          ]}
          rows={s.by_day.map((d) => [d.day.slice(5), d.count])}
          height={260}
        />
      </Panel>
    </div>
  );
}

/* ---------------- Settings ---------------- */

type SettingsKey = "llm_provider" | "llm_model" | "llm_fast_model";
const SETTINGS_KEYS: SettingsKey[] = ["llm_provider", "llm_model", "llm_fast_model"];
const DEFAULT_MODELS: Record<string, string> = { demo: "demo", anthropic: "claude-opus-5-5", ollama: "qwen2.5-coder:3b" };

/**
 * The form edits the stored *overrides* only (empty = server default). Effective values are shown
 * as placeholders. Switching provider clears both model fields so a model name never leaks across
 * providers, and only changed keys are sent ("" clears an override).
 */
export function SettingsTab() {
  const { t } = useI18n();
  const toast = useToast();
  const offline = useOffline();
  const [data, setData] = useState<LlmSettings | null>(null);
  const [form, setForm] = useState<Record<SettingsKey, string>>({ llm_provider: "", llm_model: "", llm_fast_model: "" });
  const [saving, setSaving] = useState(false);

  const apply = useCallback((x: LlmSettings) => {
    setData(x);
    const o = x.overrides ?? {};
    setForm({ llm_provider: o.llm_provider ?? "", llm_model: o.llm_model ?? "", llm_fast_model: o.llm_fast_model ?? "" });
  }, []);

  useEffect(() => {
    api.admin
      .getSettings()
      .then(apply)
      .catch((e) => toast(errorMessage(e, offline), "error"));
  }, [toast, offline, apply]);

  const stored = (k: SettingsKey) => data?.overrides?.[k] ?? "";
  const changed = SETTINGS_KEYS.filter((k) => form[k].trim() !== stored(k));

  const save = async () => {
    if (!data || changed.length === 0) return;
    setSaving(true);
    try {
      const patch: LlmSettingsPatch = {};
      for (const k of changed) patch[k] = form[k].trim();
      apply(await api.admin.putSettings(patch));
      toast(t("set.saved"), "success");
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setSaving(false);
    }
  };

  if (!data)
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );

  // Placeholders show what the server will actually use if the field stays empty.
  const providerSwitched = form.llm_provider !== stored("llm_provider");
  const target = form.llm_provider || (providerSwitched ? "" : data.llm_provider);
  const modelPh = providerSwitched ? (target ? DEFAULT_MODELS[target] : t("set.envDefault")) : data.llm_model;
  const fastPh = providerSwitched ? t("set.sameAsMain") : data.llm_fast_model || t("set.sameAsMain");
  const isDemo = target === "demo";
  const providers = data.providers?.length ? data.providers : ["demo", "anthropic", "ollama"];

  return (
    <Panel className="max-w-xl p-6">
      <p className="mb-5 text-[13px] text-ink-3">{t("set.current", { provider: data.llm_provider, model: data.llm_model || "—" })}</p>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <Field label={t("set.provider")}>
          {(id) => (
            <Select id={id} value={form.llm_provider} onChange={(e) => setForm({ llm_provider: e.target.value, llm_model: "", llm_fast_model: "" })}>
              <option value="">{t("set.envDefault")}</option>
              {providers.map((p) => (
                <option key={p} value={p}>
                  {p === "demo" ? "demo — hors-ligne / offline" : p}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t("set.model")} hint={isDemo ? t("set.demoHint") : t("set.modelHint")}>
          {(id) => (
            <Input
              id={id}
              className="font-mono text-[13px]"
              value={form.llm_model}
              disabled={isDemo}
              placeholder={modelPh}
              onChange={(e) => setForm({ ...form, llm_model: e.target.value })}
            />
          )}
        </Field>
        <Field label={t("set.fastModel")} hint={isDemo ? undefined : t("set.modelHint")}>
          {(id) => (
            <Input
              id={id}
              className="font-mono text-[13px]"
              value={form.llm_fast_model}
              disabled={isDemo}
              placeholder={fastPh}
              onChange={(e) => setForm({ ...form, llm_fast_model: e.target.value })}
            />
          )}
        </Field>
        <Button type="submit" variant="primary" loading={saving} disabled={changed.length === 0} className="self-start">
          {t("set.save")}
        </Button>
      </form>
    </Panel>
  );
}
