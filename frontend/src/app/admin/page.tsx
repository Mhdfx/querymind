"use client";

import { useEffect, useMemo, useState } from "react";
import { Lock } from "lucide-react";
import { api } from "@/lib/api";
import { isAdmin, useAuth } from "@/lib/auth";
import { useI18n, type DictKey } from "@/lib/i18n";
import type { DataSource } from "@/lib/types";
import { AppShell, DemoBadge } from "@/components/AppShell";
import { DictionaryTab } from "@/components/admin/DictionaryTab";
import { AuditTab, GlossaryTab, SettingsTab, StatsTab, UsersTab } from "@/components/admin/OtherTabs";
import { PermissionsTab } from "@/components/admin/PermissionsTab";
import { SourcesTab } from "@/components/admin/SourcesTab";
import { Select, cx } from "@/components/ui";

type Tab = "sources" | "dictionary" | "glossary" | "permissions" | "users" | "audit" | "stats" | "settings";
const ALL: { id: Tab; adminOnly: boolean; perSource?: boolean }[] = [
  { id: "sources", adminOnly: false },
  { id: "dictionary", adminOnly: false, perSource: true },
  { id: "glossary", adminOnly: false, perSource: true },
  { id: "permissions", adminOnly: true, perSource: true },
  { id: "users", adminOnly: true },
  { id: "audit", adminOnly: true },
  { id: "stats", adminOnly: true },
  { id: "settings", adminOnly: true },
];

function AdminScreen() {
  const { t } = useI18n();
  const { user } = useAuth();
  const admin = isAdmin(user);
  const tabs = useMemo(() => ALL.filter((x) => admin || !x.adminOnly), [admin]);
  const [tab, setTab] = useState<Tab>("sources");
  const [sources, setSources] = useState<DataSource[]>([]);
  const [dsId, setDsId] = useState<number | null>(null);
  const current = tabs.find((x) => x.id === tab) ?? tabs[0];

  useEffect(() => {
    api.datasources
      .list()
      .then((ds) => {
        setSources(ds);
        setDsId((cur) => cur ?? ds[0]?.id ?? null);
      })
      .catch(() => {});
  }, [tab]);

  return (
    <main className="mx-auto w-full max-w-[1240px] px-4 py-8 sm:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-[2.2rem] leading-tight text-ink">{t("admin.title")}</h1>
          {!admin && (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-ink-3">
              <Lock className="size-3.5" /> {t("admin.readOnly")}
            </p>
          )}
        </div>
        <DemoBadge />
      </div>

      <div className="mt-8 flex flex-wrap items-center gap-3 border-b border-line">
        <div role="tablist" aria-label={t("admin.title")} className="-mb-px flex min-w-0 flex-1 gap-1 overflow-x-auto overflow-y-hidden">
          {tabs.map((x) => (
            <button
              key={x.id}
              role="tab"
              id={`tab-${x.id}`}
              aria-selected={current.id === x.id}
              aria-controls="admin-panel"
              onClick={() => setTab(x.id)}
              className={cx(
                "border-b-2 px-3 py-2.5 text-[13.5px] whitespace-nowrap transition-colors",
                current.id === x.id ? "border-accent font-medium text-ink" : "border-transparent text-ink-3 hover:text-ink",
              )}
            >
              {t(`admin.tab.${x.id}` as DictKey)}
            </button>
          ))}
        </div>
        {current.perSource && sources.length > 0 && (
          <div className="mb-2">
            <label htmlFor="admin-ds" className="sr-only">
              {t("chat.datasource")}
            </label>
            <Select id="admin-ds" value={dsId ?? ""} onChange={(e) => setDsId(Number(e.target.value))} className="h-8 max-w-[240px] rounded-lg text-[13px]">
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </div>
        )}
      </div>

      <div id="admin-panel" role="tabpanel" aria-labelledby={`tab-${current.id}`} className="mt-6">
        {current.id === "sources" && <SourcesTab readOnly={!admin} />}
        {current.id === "dictionary" && dsId !== null && <DictionaryTab key={dsId} dsId={dsId} readOnly={!admin} />}
        {current.id === "glossary" && dsId !== null && <GlossaryTab key={dsId} dsId={dsId} readOnly={!admin} />}
        {current.id === "permissions" && dsId !== null && <PermissionsTab key={dsId} dsId={dsId} />}
        {current.id === "users" && <UsersTab />}
        {current.id === "audit" && <AuditTab />}
        {current.id === "stats" && <StatsTab />}
        {current.id === "settings" && <SettingsTab />}
      </div>
    </main>
  );
}

export default function Page() {
  return (
    <AppShell roles={["admin", "analyst"]}>
      <AdminScreen />
    </AppShell>
  );
}
