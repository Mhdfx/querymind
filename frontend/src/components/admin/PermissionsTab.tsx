"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Asterisk, EyeOff, Layers, RotateCcw, Save, ShieldCheck, Table2 } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Role, RolePermission, TableInfo } from "@/lib/types";
import { useToast } from "../Toast";
import { Badge, Button, EmptyState, Panel, Segmented, Spinner, cx } from "../ui";

const ROLES: Role[] = ["metier", "analyst", "admin"];
type Scope = "source" | "global";
type ColState = "visible" | "masked" | "hidden";

const emptyRule = (role: Role, datasource_id: number | null): RolePermission => ({
  role,
  datasource_id,
  allowed_tables: null,
  hidden_columns: {},
  masked_columns: {},
});

/**
 * Role × datasource RBAC editor (backend: GET/PUT /api/admin/permissions, read by policy_for).
 * A rule scoped to a datasource overrides the role's global rule (datasource_id null).
 */
export function PermissionsTab({ dsId }: { dsId: number }) {
  const { t } = useI18n();
  const toast = useToast();
  const offline = useCallback((url: string) => t("common.offline", { url }), [t]);
  const [rows, setRows] = useState<RolePermission[] | null>(null);
  const [tables, setTables] = useState<TableInfo[] | null>(null);
  const [role, setRole] = useState<Role>("metier");
  const [scope, setScope] = useState<Scope>("source");

  useEffect(() => {
    let alive = true;
    Promise.all([api.admin.permissions(), api.datasources.schema(dsId)])
      .then(([p, s]) => {
        if (!alive) return;
        setRows(p);
        setTables(s.tables);
      })
      .catch((e) => {
        if (!alive) return;
        setRows((r) => r ?? []);
        setTables((x) => x ?? []);
        toast(errorMessage(e, offline), "error");
      });
    return () => {
      alive = false;
    };
  }, [dsId, toast, offline]);

  const target = scope === "source" ? dsId : null;
  const { rule, inherited } = useMemo(() => {
    const exact = rows?.find((r) => r.role === role && r.datasource_id === target);
    if (exact) return { rule: exact, inherited: false };
    const global = scope === "source" ? rows?.find((r) => r.role === role && r.datasource_id === null) : undefined;
    return { rule: global ? { ...global, id: undefined, datasource_id: target } : emptyRule(role, target), inherited: scope === "source" && !!global };
  }, [rows, role, scope, target]);

  const saved = (p: RolePermission) => {
    setRows((rs) => [...(rs ?? []).filter((r) => !(r.role === p.role && r.datasource_id === p.datasource_id)), p]);
    toast(t("perm.saved"), "success");
  };

  if (!rows || !tables)
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Segmented<Role> label={t("perm.role")} size="md" value={role} onChange={setRole} options={ROLES.map((r) => ({ value: r, label: t(`role.${r}`) }))} />
        <Segmented<Scope>
          label={t("perm.scope")}
          size="md"
          value={scope}
          onChange={setScope}
          options={[
            { value: "source", label: t("perm.scopeSource") },
            { value: "global", label: t("perm.scopeGlobal") },
          ]}
        />
      </div>
      <RuleEditor key={`${role}:${target ?? "global"}:${rule.id ?? "new"}`} initial={rule} inherited={inherited} tables={tables} scope={scope} onSaved={saved} />
    </div>
  );
}

function RuleEditor({
  initial,
  inherited,
  tables,
  scope,
  onSaved,
}: {
  initial: RolePermission;
  inherited: boolean;
  tables: TableInfo[];
  scope: Scope;
  onSaved: (p: RolePermission) => void;
}) {
  const { t } = useI18n();
  const toast = useToast();
  const [draft, setDraft] = useState<RolePermission>(initial);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);

  const update = (next: RolePermission) => {
    setDraft(next);
    setDirty(true);
  };

  const colState = (table: string, col: string): ColState =>
    draft.hidden_columns[table]?.includes(col) ? "hidden" : draft.masked_columns[table]?.includes(col) ? "masked" : "visible";

  const setCol = (table: string, col: string, state: ColState) => {
    const strip = (m: Record<string, string[]>) => {
      const out = { ...m };
      const rest = (out[table] ?? []).filter((c) => c !== col);
      if (rest.length) out[table] = rest;
      else delete out[table];
      return out;
    };
    const hidden = strip(draft.hidden_columns);
    const masked = strip(draft.masked_columns);
    if (state === "hidden") hidden[table] = [...(hidden[table] ?? []), col];
    if (state === "masked") masked[table] = [...(masked[table] ?? []), col];
    update({ ...draft, hidden_columns: hidden, masked_columns: masked });
  };

  const allowed = (table: string) => draft.allowed_tables === null || draft.allowed_tables.includes(table);
  const toggleTable = (table: string) => {
    const names = tables.map((x) => x.name);
    const current = draft.allowed_tables ?? names;
    const next = current.includes(table) ? current.filter((n) => n !== table) : [...current, table];
    // every table of this source allowed again → back to "all tables" (also covers tables added later)
    update({ ...draft, allowed_tables: names.every((n) => next.includes(n)) ? null : next });
  };

  const save = async () => {
    setSaving(true);
    try {
      const p = await api.admin.putPermission(draft);
      setDirty(false);
      onSaved(p);
    } catch (e) {
      toast(errorMessage(e, (url) => t("common.offline", { url })), "error");
    } finally {
      setSaving(false);
    }
  };

  const allowedCount = tables.filter((x) => allowed(x.name)).length;

  return (
    <>
      <Panel className="flex flex-wrap items-center gap-3 px-4 py-3 sm:px-5">
        <ShieldCheck className="size-4 shrink-0 text-accent" aria-hidden />
        <p className="min-w-0 flex-1 text-[13px] leading-snug text-ink-2">
          {scope === "global" ? t("perm.globalHint") : inherited ? t("perm.inheritedHint") : t("perm.sourceHint")}
          <span className="mt-0.5 block text-xs text-ink-3">{t("perm.legend")}</span>
        </p>
        {inherited && <Badge tone="saffron">{t("perm.inherited")}</Badge>}
        <div className="flex gap-2">
          <Button
            size="sm"
            variant="ghost"
            icon={<RotateCcw className="size-3.5" />}
            disabled={!dirty || saving}
            onClick={() => {
              setDraft(initial);
              setDirty(false);
            }}
          >
            {t("perm.reset")}
          </Button>
          <Button size="sm" variant="primary" icon={<Save className="size-3.5" />} loading={saving} disabled={!dirty && !inherited} onClick={save}>
            {t("perm.save")}
          </Button>
        </div>
      </Panel>

      {tables.length === 0 ? (
        <Panel>
          <EmptyState icon={<Table2 className="size-5" />} title={t("perm.noTables")} />
        </Panel>
      ) : (
        <>
          <p className="flex items-center gap-2 text-[13px] text-ink-3">
            <Layers className="size-3.5" aria-hidden />
            {draft.allowed_tables === null ? t("perm.allTables") : t("perm.someTables", { n: allowedCount, total: tables.length })}
          </p>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {tables.map((tb) => {
              const on = allowed(tb.name);
              const nMasked = tb.columns.filter((c) => colState(tb.name, c.name) === "masked").length;
              const nHidden = tb.columns.filter((c) => colState(tb.name, c.name) === "hidden").length;
              const id = `perm-tb-${tb.name}`;
              return (
                <Panel key={tb.name} className={cx("min-w-0 overflow-hidden transition-opacity", !on && "opacity-60")}>
                  <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
                    <input
                      id={id}
                      type="checkbox"
                      checked={on}
                      disabled={scope === "global"}
                      onChange={() => toggleTable(tb.name)}
                      className="size-4 shrink-0 accent-[var(--color-accent)] disabled:opacity-50"
                    />
                    <label htmlFor={id} className="min-w-0 flex-1 truncate font-mono text-[13px] font-medium text-ink">
                      {tb.name}
                    </label>
                    {!on && <Badge tone="danger">{t("perm.blocked")}</Badge>}
                    {on && nMasked > 0 && (
                      <Badge tone="saffron">
                        <Asterisk className="size-3" aria-hidden />
                        {nMasked}
                      </Badge>
                    )}
                    {on && nHidden > 0 && (
                      <Badge tone="danger">
                        <EyeOff className="size-3" aria-hidden />
                        {nHidden}
                      </Badge>
                    )}
                  </div>
                  {on && (
                    <ul className="max-h-[320px] overflow-y-auto">
                      {tb.columns.map((c) => (
                        <li key={c.name} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line/60 px-4 py-2 last:border-0">
                          <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-ink-2">
                            {c.name}
                            <span className="ml-1.5 text-[10.5px] text-ink-3 uppercase">{c.type}</span>
                          </span>
                          <Segmented<ColState>
                            label={`${tb.name}.${c.name}`}
                            value={colState(tb.name, c.name)}
                            onChange={(v) => setCol(tb.name, c.name, v)}
                            options={[
                              { value: "visible", label: t("perm.visible") },
                              { value: "masked", label: t("perm.masked") },
                              { value: "hidden", label: t("perm.hidden") },
                            ]}
                          />
                        </li>
                      ))}
                    </ul>
                  )}
                </Panel>
              );
            })}
          </div>
        </>
      )}
    </>
  );
}
