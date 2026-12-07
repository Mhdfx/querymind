"use client";

import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, EyeOff, Search } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { formatCell, humanize } from "@/lib/format";
import type { Cell, ResultColumn } from "@/lib/types";
import { cx } from "./ui";

export function DataTable({
  columns,
  rows,
  masked = [],
  pageSize = 10,
  compact,
}: {
  columns: ResultColumn[];
  rows: Cell[][];
  masked?: string[];
  pageSize?: number;
  compact?: boolean;
}) {
  const { t, lang } = useI18n();
  const [sort, setSort] = useState<{ col: number; dir: 1 | -1 } | null>(null);
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(0);

  const view = useMemo(() => {
    const f = filter.trim().toLowerCase();
    let out = f ? rows.filter((r) => r.some((c) => String(c ?? "").toLowerCase().includes(f))) : rows;
    if (sort) {
      const { col, dir } = sort;
      out = [...out].sort((a, b) => {
        const x = a[col];
        const y = b[col];
        if (x === null) return 1;
        if (y === null) return -1;
        if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
        return String(x).localeCompare(String(y), lang, { numeric: true }) * dir;
      });
    }
    return out;
  }, [rows, filter, sort, lang]);

  const pages = Math.max(1, Math.ceil(view.length / pageSize));
  const current = Math.min(page, pages - 1);
  const slice = view.slice(current * pageSize, current * pageSize + pageSize);

  const toggleSort = (i: number) => {
    setPage(0);
    setSort((s) => (s?.col === i ? (s.dir === 1 ? { col: i, dir: -1 } : null) : { col: i, dir: columns[i].type === "number" ? -1 : 1 }));
  };

  return (
    <div className="flex flex-col gap-2">
      {rows.length > pageSize && (
        <div className="relative max-w-60">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-ink-3" aria-hidden />
          <input
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setPage(0);
            }}
            placeholder={t("table.filter")}
            aria-label={t("table.filter")}
            className="h-8 w-full rounded-lg border border-line bg-surface pr-2 pl-8 text-[13px] text-ink placeholder:text-ink-3 focus:border-accent focus:outline-none"
          />
        </div>
      )}
      <div className="overflow-x-auto rounded-xl border border-line">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr className="bg-surface-2">
              {columns.map((c, i) => {
                const isMasked = masked.includes(c.name);
                const active = sort?.col === i;
                return (
                  <th key={c.name} scope="col" className={cx("border-b border-line px-0 font-medium text-ink-2", c.type === "number" ? "text-right" : "text-left")} aria-sort={active ? (sort!.dir === 1 ? "ascending" : "descending") : "none"}>
                    <button
                      type="button"
                      onClick={() => toggleSort(i)}
                      className={cx("inline-flex w-full items-center gap-1 px-3 py-2 whitespace-nowrap hover:text-ink", c.type === "number" && "justify-end")}
                      aria-label={t("table.sortBy", { col: humanize(c.name) })}
                    >
                      {isMasked && <EyeOff className="size-3 text-saffron-ink" aria-hidden />}
                      {humanize(c.name)}
                      {active ? sort!.dir === 1 ? <ArrowUp className="size-3 text-accent" /> : <ArrowDown className="size-3 text-accent" /> : <span className="size-3" />}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {slice.map((r, ri) => (
              <tr key={ri} className="border-b border-line/70 last:border-0 hover:bg-surface-2/60">
                {r.map((v, ci) => {
                  const col = columns[ci];
                  const isMasked = masked.includes(col?.name);
                  return (
                    <td
                      key={ci}
                      className={cx(
                        "px-3 whitespace-nowrap",
                        compact ? "py-1.5" : "py-2",
                        col?.type === "number" ? "tabular text-right text-ink" : "text-ink-2",
                        isMasked && "font-mono text-xs text-ink-3",
                      )}
                    >
                      {formatCell(v, col, lang)}
                    </td>
                  );
                })}
              </tr>
            ))}
            {slice.length === 0 && (
              <tr>
                <td colSpan={columns.length} className="px-3 py-6 text-center text-ink-3">
                  {t("table.noMatch")}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="flex items-center justify-end gap-1 text-xs text-ink-3">
          <span className="tabular mr-1">{t("table.page", { p: current + 1, n: pages })}</span>
          <button type="button" onClick={() => setPage(current - 1)} disabled={current === 0} aria-label={t("table.prev")} className="rounded-md p-1 hover:bg-surface-2 hover:text-ink disabled:opacity-40">
            <ChevronLeft className="size-4" />
          </button>
          <button type="button" onClick={() => setPage(current + 1)} disabled={current >= pages - 1} aria-label={t("table.next")} className="rounded-md p-1 hover:bg-surface-2 hover:text-ink disabled:opacity-40">
            <ChevronRight className="size-4" />
          </button>
        </div>
      )}
    </div>
  );
}
