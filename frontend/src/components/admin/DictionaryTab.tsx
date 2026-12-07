"use client";

import { useCallback, useEffect, useState } from "react";
import { BadgeCheck, KeyRound, Link2, Network, Sparkles, TableProperties } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { formatNumber } from "@/lib/format";
import type { Dictionary, SchemaWithDictionary } from "@/lib/types";
import { useToast } from "../Toast";
import { Badge, Button, Input, Panel, Segmented, Spinner, Textarea, cx } from "../ui";
import { ErDiagram } from "./ErDiagram";

export function DictionaryTab({ dsId, readOnly }: { dsId: number; readOnly: boolean }) {
  const { t, lang } = useI18n();
  const toast = useToast();
  const [schema, setSchema] = useState<SchemaWithDictionary | null>(null);
  const [dict, setDict] = useState<Dictionary>({});
  const [active, setActive] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [view, setView] = useState<"columns" | "er">("columns");
  const offline = useCallback((url: string) => t("common.offline", { url }), [t]);

  useEffect(() => {
    let alive = true;
    api.datasources
      .schema(dsId)
      .then((s) => {
        if (!alive) return;
        setSchema(s);
        setDict(s.dictionary);
        setActive(s.tables[0]?.name ?? null);
        setDirty(false);
      })
      .catch((e) => alive && toast(errorMessage(e, offline), "error"));
    return () => {
      alive = false;
    };
  }, [dsId, toast, offline]);

  const table = schema?.tables.find((x) => x.name === active);
  const doc = active ? (dict[active] ?? { description: "", columns: {}, validated: false }) : null;

  const edit = (patch: Partial<{ description: string; column: [string, string] }>) => {
    if (!active || !doc) return;
    const next = { ...doc, validated: false, columns: { ...doc.columns } };
    if (patch.description !== undefined) next.description = patch.description;
    if (patch.column) next.columns[patch.column[0]] = patch.column[1];
    setDict({ ...dict, [active]: next });
    setDirty(true);
  };

  const generate = async () => {
    setGenerating(true);
    try {
      const g = await api.datasources.generateDictionary(dsId);
      setDict((d) => ({ ...d, ...g }));
      setDirty(true);
      toast(t("dict.generated"), "info");
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setGenerating(false);
    }
  };

  const validate = async () => {
    setSaving(true);
    try {
      const saved = await api.datasources.saveDictionary(dsId, dict);
      setDict(saved);
      setDirty(false);
      toast(t("dict.saved"), "success");
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setSaving(false);
    }
  };

  if (!schema)
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented<"columns" | "er">
          label={t("dict.columns")}
          size="md"
          value={view}
          onChange={setView}
          options={[
            { value: "columns", label: t("dict.viewColumns"), icon: <TableProperties className="size-3.5" /> },
            { value: "er", label: t("dict.viewEr"), icon: <Network className="size-3.5" /> },
          ]}
        />
        {!readOnly && view === "columns" && (
          <div className="ml-auto flex flex-wrap justify-end gap-2">
            <Button icon={<Sparkles className="size-4 text-saffron-ink" />} loading={generating} onClick={generate}>
              {generating ? t("dict.generating") : t("dict.generate")}
            </Button>
            <Button variant="primary" icon={<BadgeCheck className="size-4" />} loading={saving} onClick={validate} disabled={!dirty && Object.values(dict).every((d) => d.validated)}>
              {t("dict.validate")}
            </Button>
          </div>
        )}
      </div>
      {view === "er" ? (
        <Panel className="min-w-0 overflow-hidden">
          <p className="border-b border-line px-5 py-3 text-[13px] text-ink-3">
            {schema.tables.some((tb) => tb.columns.some((c) => c.foreign_key)) ? t("dict.erHint") : t("dict.erEmpty")}
          </p>
          <ErDiagram
            tables={schema.tables}
            onPick={(name) => {
              setActive(name);
              setView("columns");
            }}
          />
        </Panel>
      ) : (
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <Panel className="max-h-[70vh] overflow-y-auto p-1.5">
          <ul>
            {schema.tables.map((tb) => {
              const d = dict[tb.name];
              return (
                <li key={tb.name}>
                  <button
                    type="button"
                    onClick={() => setActive(tb.name)}
                    aria-current={active === tb.name ? "true" : undefined}
                    className={cx(
                      "flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left transition-colors",
                      active === tb.name ? "bg-accent-soft" : "hover:bg-surface-2",
                    )}
                  >
                    <span className={cx("flex-1 truncate font-mono text-[12.5px]", active === tb.name ? "text-accent" : "text-ink-2")}>{tb.name}</span>
                    <span
                      className={cx("size-1.5 rounded-full", d?.validated ? "bg-success" : d ? "bg-saffron" : "bg-line-strong")}
                      title={d?.validated ? t("dict.validated") : t("dict.draft")}
                      aria-hidden
                    />
                  </button>
                </li>
              );
            })}
          </ul>
        </Panel>

        {table && doc && (
          <Panel className="p-5">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-mono text-[15px] font-medium text-ink">{table.name}</h2>
              {table.row_count != null && <span className="text-xs text-ink-3">{t("dict.rows", { n: formatNumber(table.row_count, lang) })}</span>}
              <Badge tone={doc.validated ? "success" : "saffron"} className="ml-auto">
                {doc.validated ? t("dict.validated") : t("dict.draft")}
              </Badge>
            </div>
            <label htmlFor="dict-desc" className="mt-5 block text-[13px] font-medium text-ink-2">
              {t("dict.description")}
            </label>
            {readOnly ? (
              <p className="mt-1.5 text-sm leading-relaxed text-ink">{doc.description || <span className="text-ink-3">{t("dict.noDescription")}</span>}</p>
            ) : (
              <Textarea id="dict-desc" rows={2} className="mt-1.5" value={doc.description} onChange={(e) => edit({ description: e.target.value })} />
            )}
            <p className="mt-6 text-[13px] font-medium text-ink-2">{t("dict.columns")}</p>
            <div className="mt-2 overflow-hidden rounded-xl border border-line">
              {table.columns.map((c) => (
                <div key={c.name} className="grid grid-cols-1 gap-2 border-b border-line/70 px-3.5 py-2.5 last:border-0 sm:grid-cols-[220px_1fr] sm:items-center">
                  <div className="flex min-w-0 items-center gap-1.5">
                    {c.primary_key && <KeyRound className="size-3 shrink-0 text-saffron-ink" aria-label="PK" />}
                    {c.foreign_key && <Link2 className="size-3 shrink-0 text-accent" aria-label={`FK ${c.foreign_key}`} />}
                    <span className="truncate font-mono text-[12.5px] text-ink">{c.name}</span>
                    <span className="font-mono text-[10.5px] text-ink-3 uppercase">{c.type}</span>
                  </div>
                  {readOnly ? (
                    <p className="text-[13px] text-ink-2">{doc.columns[c.name] || "—"}</p>
                  ) : (
                    <Input aria-label={`${table.name}.${c.name}`} className="h-8 text-[13px]" value={doc.columns[c.name] ?? ""} placeholder={c.foreign_key ? `→ ${c.foreign_key}` : ""} onChange={(e) => edit({ column: [c.name, e.target.value] })} />
                  )}
                </div>
              ))}
            </div>
          </Panel>
        )}
      </div>
      )}
    </div>
  );
}
