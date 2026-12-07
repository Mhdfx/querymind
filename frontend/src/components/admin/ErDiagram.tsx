"use client";

import { useEffect, useMemo, useRef } from "react";
import type { EChartsOption } from "echarts";
import { useI18n } from "@/lib/i18n";
import { formatNumber } from "@/lib/format";
import { useTheme } from "@/lib/theme";
import type { TableInfo } from "@/lib/types";

type ECharts = import("echarts").ECharts;

const COLORS = {
  light: { node: "#fffefb", border: "#1d6e69", hub: "#e8f2f0", text: "#1f2633", sub: "#5c6472", edge: "#9aa3ad", tipBg: "#fffefb", tipBorder: "#e2ded3" },
  dark: { node: "#1f242b", border: "#5cc3bb", hub: "#203432", text: "#eceae4", sub: "#a6aebb", edge: "#5b6470", tipBg: "#1f242b", tipBorder: "#353c46" },
};

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

/** Entity-relationship view of a datasource: tables as nodes, foreign keys as arrows (ECharts graph). */
export function ErDiagram({ tables, onPick, height = 520 }: { tables: TableInfo[]; onPick?: (table: string) => void; height?: number }) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<ECharts | null>(null);
  const pick = useRef(onPick);
  const { theme } = useTheme();
  const { lang } = useI18n();

  useEffect(() => {
    pick.current = onPick;
  }, [onPick]);

  const option = useMemo<EChartsOption>(() => {
    const c = COLORS[theme];
    const names = new Set(tables.map((t) => t.name));
    const links = tables.flatMap((t) =>
      t.columns
        .filter((col) => col.foreign_key && names.has(col.foreign_key.split(".")[0]))
        .map((col) => ({ source: t.name, target: col.foreign_key!.split(".")[0], value: `${t.name}.${col.name} → ${col.foreign_key}` })),
    );
    const degree = new Map<string, number>();
    for (const l of links) {
      degree.set(l.source, (degree.get(l.source) ?? 0) + 1);
      degree.set(l.target, (degree.get(l.target) ?? 0) + 1);
    }
    const nodes = tables.map((t) => {
      const d = degree.get(t.name) ?? 0;
      const w = Math.max(96, t.name.length * 8.4 + 34);
      return {
        name: t.name,
        symbol: "roundRect",
        symbolSize: [w, 40],
        itemStyle: { color: d >= 3 ? c.hub : c.node, borderColor: c.border, borderWidth: d >= 3 ? 1.6 : 1 },
        label: {
          show: true,
          formatter: `{n|${t.name}}\n{s|${t.columns.length} col.${t.row_count != null ? ` · ${formatNumber(t.row_count, lang)}` : ""}}`,
          rich: {
            n: { fontFamily: "var(--font-geist-mono), monospace", fontSize: 12, fontWeight: 600, color: c.text, lineHeight: 16 },
            s: { fontSize: 10, color: c.sub, lineHeight: 13 },
          },
        },
        tooltip: {
          formatter: () =>
            `<div style="font-family:var(--font-geist-mono),monospace;font-size:12px"><b>${esc(t.name)}</b><br/>${t.columns
              .slice(0, 18)
              .map((col) => `<span style="display:inline-block;width:22px;opacity:.55;font-size:10px">${col.primary_key ? "PK" : col.foreign_key ? "FK" : ""}</span>${esc(col.name)} <span style="opacity:.6">${esc(col.type)}</span>`)
              .join("<br/>")}${t.columns.length > 18 ? "<br/>…" : ""}</div>`,
        },
      };
    });
    return {
      animationDurationUpdate: 300,
      tooltip: {
        backgroundColor: c.tipBg,
        borderColor: c.tipBorder,
        textStyle: { color: c.text, fontSize: 12 },
        extraCssText: "border-radius:10px;box-shadow:0 12px 28px -12px rgba(15,20,30,.35);",
      },
      series: [
        {
          type: "graph",
          layout: "force",
          roam: true,
          draggable: true,
          force: { repulsion: 520, edgeLength: [110, 170], gravity: 0.09, friction: 0.2 },
          scaleLimit: { min: 0.4, max: 3 },
          edgeSymbol: ["none", "arrow"],
          edgeSymbolSize: 7,
          lineStyle: { color: c.edge, width: 1.2, curveness: 0.12, opacity: 0.9 },
          emphasis: { focus: "adjacency", lineStyle: { width: 2, color: c.border } },
          edgeLabel: { show: false },
          data: nodes,
          links: links.map((l) => ({ ...l, tooltip: { formatter: esc(l.value) } })),
        },
      ],
    } as EChartsOption;
  }, [tables, theme, lang]);

  useEffect(() => {
    let disposed = false;
    let ro: ResizeObserver | null = null;
    import("echarts").then((echarts) => {
      if (disposed || !el.current) return;
      inst.current = echarts.init(el.current, undefined, { renderer: "canvas" });
      inst.current.setOption(option, true);
      inst.current.on("dblclick", (p) => {
        if ((p as { dataType?: string }).dataType === "node") pick.current?.((p as { name: string }).name);
      });
      ro = new ResizeObserver(() => inst.current?.resize());
      ro.observe(el.current);
    });
    return () => {
      disposed = true;
      ro?.disconnect();
      inst.current?.dispose();
      inst.current = null;
    };
    // init once per mount; option updates handled below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    inst.current?.setOption(option, true);
  }, [option]);

  return <div ref={el} role="img" aria-label="ER diagram" style={{ height }} className="w-full min-w-0" />;
}
