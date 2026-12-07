"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CircleCheck, CircleX, Database, FileUp, Lock, Plug, Trash2 } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { DataSource, Dialect } from "@/lib/types";
import { useToast } from "../Toast";
import { Badge, Button, EmptyState, Field, Input, Panel, Select, Spinner } from "../ui";

export function SourcesTab({ readOnly }: { readOnly: boolean }) {
  const { t } = useI18n();
  const toast = useToast();
  const [list, setList] = useState<DataSource[] | null>(null);
  const [tests, setTests] = useState<Record<number, { ok: boolean; message: string } | "pending">>({});
  const [form, setForm] = useState<{ name: string; dialect: Dialect; url: string }>({ name: "", dialect: "postgresql", url: "" });
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const offline = useCallback((url: string) => t("common.offline", { url }), [t]);

  const load = useCallback(
    () =>
      api.datasources
        .list()
        .then(setList)
        .catch((e) => {
          setList([]);
          toast(errorMessage(e, offline), "error");
        }),
    [toast, offline],
  );
  useEffect(() => {
    load();
  }, [load]);

  const test = async (d: DataSource) => {
    setTests((x) => ({ ...x, [d.id]: "pending" }));
    try {
      const r = await api.datasources.test(d.id);
      setTests((x) => ({ ...x, [d.id]: r }));
    } catch (e) {
      setTests((x) => ({ ...x, [d.id]: { ok: false, message: errorMessage(e, offline) } }));
    }
  };

  const remove = async (d: DataSource) => {
    if (!window.confirm(t("src.confirmDelete", { name: d.name }))) return;
    try {
      await api.datasources.remove(d.id);
      setList((l) => l?.filter((x) => x.id !== d.id) ?? null);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    }
  };

  const create = async () => {
    setSaving(true);
    try {
      const d = await api.datasources.create(form);
      setList((l) => [...(l ?? []), d]);
      setForm({ name: "", dialect: form.dialect, url: "" });
      toast(t("common.saved"), "success");
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setSaving(false);
    }
  };

  const upload = async (file: File) => {
    setUploading(true);
    try {
      const d = await api.datasources.upload(file);
      setList((l) => [...(l ?? []), d]);
      toast(t("src.uploaded"), "success");
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
      <Panel className="min-w-0">
        <h2 className="border-b border-line px-5 py-3.5 text-[14px] font-medium text-ink">{t("src.list")}</h2>
        {list === null ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : list.length === 0 ? (
          <EmptyState icon={<Database className="size-5" />} title={t("src.list")} />
        ) : (
          <ul>
            {list.map((d) => {
              const r = tests[d.id];
              return (
                <li key={d.id} className="flex flex-wrap items-center gap-3 border-b border-line/70 px-4 py-4 last:border-0 sm:px-5">
                  <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-surface-2 text-ink-3">
                    <Database className="size-4" />
                  </div>
                  <div className="min-w-[12rem] flex-1">
                    <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
                      <span className="min-w-0">{d.name}</span> <Badge>{d.dialect}</Badge>
                      {d.is_demo && <Badge tone="saffron">{t("src.demo")}</Badge>}
                    </p>
                    {d.url && <p className="mt-0.5 truncate font-mono text-xs text-ink-3">{d.url}</p>}
                    {r && r !== "pending" && (
                      <p className={`mt-1.5 flex items-center gap-1.5 text-xs ${r.ok ? "text-success" : "text-danger"}`}>
                        {r.ok ? <CircleCheck className="size-3.5" /> : <CircleX className="size-3.5" />}
                        {r.message}
                      </p>
                    )}
                  </div>
                  {!readOnly && (
                    <div className="ml-12 flex gap-1.5 sm:ml-0">
                      <Button size="sm" icon={<Plug className="size-3.5" />} loading={r === "pending"} onClick={() => test(d)}>
                        {r === "pending" ? t("src.testing") : t("src.test")}
                      </Button>
                      {d.is_demo ? (
                        <span title={t("src.demoProtected")} className="inline-flex">
                          <Button size="sm" variant="danger" icon={<Lock className="size-3.5" />} disabled aria-label={t("src.demoProtected")}>
                            <span className="sr-only sm:not-sr-only">{t("src.delete")}</span>
                          </Button>
                        </span>
                      ) : (
                        <Button size="sm" variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => remove(d)} aria-label={`${t("src.delete")} ${d.name}`}>
                          <span className="sr-only sm:not-sr-only">{t("src.delete")}</span>
                        </Button>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Panel>

      {!readOnly && (
        <div className="flex min-w-0 flex-col gap-6">
          <Panel className="p-5">
            <h2 className="text-[14px] font-medium text-ink">{t("src.add")}</h2>
            <form
              className="mt-4 flex flex-col gap-3.5"
              onSubmit={(e) => {
                e.preventDefault();
                create();
              }}
            >
              <Field label={t("src.name")}>{(id) => <Input id={id} required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
              <Field label={t("src.dialect")}>
                {(id) => (
                  <Select id={id} value={form.dialect} onChange={(e) => setForm({ ...form, dialect: e.target.value as Dialect })}>
                    <option value="postgresql">PostgreSQL</option>
                    <option value="mysql">MySQL</option>
                    <option value="sqlite">SQLite</option>
                  </Select>
                )}
              </Field>
              <Field label={t("src.url")} hint={t("src.urlHint")}>
                {(id) => (
                  <Input
                    id={id}
                    required
                    className="font-mono text-[12.5px]"
                    placeholder={form.dialect === "sqlite" ? "sqlite:///data/base.sqlite" : `${form.dialect}://user:password@host:${form.dialect === "mysql" ? 3306 : 5432}/db`}
                    value={form.url}
                    onChange={(e) => setForm({ ...form, url: e.target.value })}
                  />
                )}
              </Field>
              <Button type="submit" variant="primary" loading={saving} disabled={!form.name || !form.url}>
                {t("src.create")}
              </Button>
            </form>
          </Panel>
          <Panel className="p-5">
            <h2 className="text-[14px] font-medium text-ink">{t("src.upload")}</h2>
            <p className="mt-1 text-[13px] text-ink-3">{t("src.uploadHint")}</p>
            <input
              ref={fileRef}
              type="file"
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              className="sr-only"
              id="src-upload"
              onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
            />
            <label
              htmlFor="src-upload"
              className="mt-4 flex cursor-pointer flex-col items-center gap-2 rounded-xl border border-dashed border-line-strong px-4 py-6 text-center text-[13px] text-ink-2 transition-colors hover:border-accent hover:bg-accent-soft/40"
            >
              {uploading ? <Spinner /> : <FileUp className="size-5 text-accent" />}
              {uploading ? t("src.uploading") : t("src.uploadPick")}
              <span className="font-mono text-[11px] text-ink-3">.csv · .xlsx</span>
            </label>
          </Panel>
        </div>
      )}
    </div>
  );
}
