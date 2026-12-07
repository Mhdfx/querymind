"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { LayoutDashboard, Plus, RefreshCw, Trash2, X } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { relativeTime } from "@/lib/format";
import type { Dashboard, DashboardSummary, Widget } from "@/lib/types";
import { AppShell } from "@/components/AppShell";
import { Chart, Kpi, chartable, geoColumns, ordinalX } from "@/components/Chart";
import { DataTable } from "@/components/DataTable";
import { useToast } from "@/components/Toast";
import { Button, EmptyState, IconButton, Input, Spinner, cx } from "@/components/ui";

function WidgetCard({ w, onRefresh, onRemove }: { w: Widget; onRefresh: (w: Widget) => Promise<void>; onRemove: (w: Widget) => void }) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const res = w.result;
  const type = w.chart?.type ?? "table";
  const refresh = async () => {
    setBusy(true);
    await onRefresh(w);
    setBusy(false);
  };
  return (
    <article className={cx("flex min-w-0 flex-col rounded-2xl border border-line bg-surface p-4 shadow-[var(--shadow-soft)] transition-opacity sm:p-5", busy && "opacity-70")}>
      <header className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-[14px] font-medium text-ink">{w.title}</h3>
          <p className="mt-0.5 text-xs text-ink-3">{w.refreshed_at ? t("dash.refreshed", { when: relativeTime(w.refreshed_at, t) }) : t("dash.never")}</p>
        </div>
        <IconButton size="sm" label={t("dash.refresh")} onClick={refresh} disabled={busy}>
          <RefreshCw className={cx("size-3.5", busy && "animate-spin")} />
        </IconButton>
        <IconButton size="sm" label={t("dash.remove")} onClick={() => onRemove(w)} className="hover:!text-danger">
          <X className="size-3.5" />
        </IconButton>
      </header>
      <div className="mt-3 min-w-0 flex-1">
        {!res ? (
          <div className="skeleton h-[240px]" />
        ) : type === "kpi" ? (
          <Kpi spec={w.chart} columns={res.columns} rows={res.rows} />
        ) : type !== "table" && chartable(res.columns, res.rows) ? (
          <Chart type={type === "map" && !geoColumns(res.columns) ? "bar" : type === "line" && !ordinalX(w.chart, res.columns) ? "bar" : type} spec={w.chart} columns={res.columns} rows={res.rows} height={type === "map" ? 300 : 250} />
        ) : (
          <DataTable columns={res.columns} rows={res.rows} masked={res.masked_columns} pageSize={10} compact />
        )}
      </div>
    </article>
  );
}

function DashboardsScreen() {
  const { t } = useI18n();
  const toast = useToast();
  const [list, setList] = useState<DashboardSummary[] | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [board, setBoard] = useState<Dashboard | null>(null);
  const [loadingBoard, setLoadingBoard] = useState(false);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [refreshingAll, setRefreshingAll] = useState(false);
  const offline = useCallback((url: string) => t("common.offline", { url }), [t]);

  const select = useCallback((id: number | null) => {
    setSelected(id);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("d", String(id));
    else url.searchParams.delete("d");
    window.history.replaceState(null, "", url);
  }, []);

  useEffect(() => {
    api.dashboards
      .list()
      .then((l) => {
        setList(l);
        const fromUrl = Number(new URLSearchParams(window.location.search).get("d"));
        const pick = l.find((d) => d.id === fromUrl)?.id ?? l[0]?.id ?? null;
        setSelected(pick);
      })
      .catch((e) => {
        setList([]);
        toast(errorMessage(e, offline), "error");
      });
  }, [toast, offline]);

  useEffect(() => {
    if (selected === null) return;
    let alive = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading flag for the fetch below
    setLoadingBoard(true);
    api.dashboards
      .get(selected)
      .then((b) => alive && setBoard(b))
      .catch((e) => alive && toast(errorMessage(e, offline), "error"))
      .finally(() => alive && setLoadingBoard(false));
    return () => {
      alive = false;
    };
  }, [selected, toast, offline]);

  const create = async () => {
    if (!name.trim()) return;
    try {
      const d = await api.dashboards.create(name.trim());
      setList((l) => [...(l ?? []), d]);
      setName("");
      setCreating(false);
      select(d.id);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    }
  };

  const refreshWidget = async (w: Widget) => {
    try {
      const fresh = await api.dashboards.refreshWidget(w.id);
      setBoard((b) => (b ? { ...b, widgets: b.widgets.map((x) => (x.id === w.id ? fresh : x)) } : b));
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    }
  };

  const refreshAll = async () => {
    if (!board) return;
    setRefreshingAll(true);
    await Promise.all(board.widgets.map(refreshWidget));
    setRefreshingAll(false);
  };

  const removeWidget = async (w: Widget) => {
    setBoard((b) => (b ? { ...b, widgets: b.widgets.filter((x) => x.id !== w.id) } : b));
    setList((l) => l?.map((d) => (d.id === selected ? { ...d, widget_count: Math.max(0, (d.widget_count ?? 1) - 1) } : d)) ?? null);
    try {
      await api.dashboards.removeWidget(w.id);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    }
  };

  const removeBoard = async () => {
    if (!board || !window.confirm(t("dash.confirmDelete"))) return;
    try {
      await api.dashboards.remove(board.id);
      const rest = (list ?? []).filter((d) => d.id !== board.id);
      setList(rest);
      setBoard(null);
      select(rest[0]?.id ?? null);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    }
  };

  return (
    <main className="mx-auto w-full max-w-[1240px] px-4 py-8 sm:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-[2.2rem] leading-tight text-ink">{t("dash.title")}</h1>
          <p className="mt-1 text-sm text-ink-3">{t("dash.subtitle")}</p>
        </div>
        {creating ? (
          <form
            className="flex w-full min-w-0 items-center gap-2 sm:w-auto"
            onSubmit={(e) => {
              e.preventDefault();
              create();
            }}
          >
            <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder={t("dash.newName")} aria-label={t("dash.newName")} className="h-9 w-full min-w-0 sm:w-56" />
            <Button type="submit" size="sm" variant="primary" disabled={!name.trim()} className="h-9">
              {t("dash.create")}
            </Button>
            <IconButton label={t("common.cancel")} onClick={() => setCreating(false)}>
              <X className="size-4" />
            </IconButton>
          </form>
        ) : (
          <Button variant="secondary" icon={<Plus className="size-4 text-accent" />} onClick={() => setCreating(true)}>
            {t("dash.new")}
          </Button>
        )}
      </div>

      {list === null ? (
        <div className="mt-10 flex justify-center">
          <Spinner className="size-5" />
        </div>
      ) : list.length === 0 ? (
        <div className="mt-10 rounded-2xl border border-dashed border-line-strong">
          <EmptyState icon={<LayoutDashboard className="size-5" />} title={t("dash.title")} body={t("dash.empty")} />
        </div>
      ) : (
        <>
          <div role="tablist" aria-label={t("dash.title")} className="mt-8 flex gap-1 overflow-x-auto overflow-y-hidden border-b border-line">
            {list.map((d) => (
              <button
                key={d.id}
                role="tab"
                aria-selected={d.id === selected}
                onClick={() => select(d.id)}
                className={cx(
                  "relative -mb-px flex items-center gap-2 border-b-2 px-3 py-2.5 text-[13.5px] whitespace-nowrap transition-colors",
                  d.id === selected ? "border-accent font-medium text-ink" : "border-transparent text-ink-3 hover:text-ink",
                )}
              >
                {d.name}
                {d.widget_count !== undefined && <span className="tabular rounded-full bg-surface-2 px-1.5 text-[11px] text-ink-3">{d.widget_count}</span>}
              </button>
            ))}
          </div>

          {board && board.id === selected && (
            <div className="mt-5 flex items-center justify-end gap-2">
              <Button size="sm" variant="ghost" icon={<RefreshCw className={cx("size-3.5", refreshingAll && "animate-spin")} />} onClick={refreshAll} disabled={refreshingAll || board.widgets.length === 0}>
                {t("dash.refreshAll")}
              </Button>
              <Button size="sm" variant="ghost" icon={<Trash2 className="size-3.5" />} onClick={removeBoard} className="hover:!text-danger">
                {t("dash.delete")}
              </Button>
            </div>
          )}

          {loadingBoard && !board ? (
            <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
              {[0, 1].map((i) => (
                <div key={i} className="skeleton h-[320px] !rounded-2xl" />
              ))}
            </div>
          ) : board && board.widgets.length === 0 ? (
            <div className="mt-4 rounded-2xl border border-dashed border-line-strong">
              <EmptyState
                icon={<LayoutDashboard className="size-5" />}
                title={board.name}
                body={t("dash.noWidgets")}
                action={
                  <Link href="/" className="text-sm font-medium text-accent underline-offset-4 hover:underline">
                    {t("dash.goChat")}
                  </Link>
                }
              />
            </div>
          ) : (
            board && (
              <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
                {board.widgets.map((w) => (
                  <WidgetCard key={w.id} w={w} onRefresh={refreshWidget} onRemove={removeWidget} />
                ))}
              </div>
            )
          )}
        </>
      )}
    </main>
  );
}

export default function Page() {
  return (
    <AppShell>
      <DashboardsScreen />
    </AppShell>
  );
}
