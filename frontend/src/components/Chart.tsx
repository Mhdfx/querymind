"use client";

import { useEffect, useMemo, useRef } from "react";
import type { EChartsOption } from "echarts";
import { useTheme } from "@/lib/theme";
import { useI18n, type Lang } from "@/lib/i18n";
import { formatCompact, formatNumber, humanize } from "@/lib/format";
import { MOROCCO_GEOJSON, MOROCCO_MAP } from "@/lib/morocco";
import type { Cell, ChartSpec, ChartType, ResultColumn } from "@/lib/types";

type ECharts = import("echarts").ECharts;

// Series palette: teal leads, saffron second (zellige pair), then quieter companions.
const PALETTE = {
  light: ["#1d6e69", "#c58a2b", "#4b6fa3", "#b4573b", "#6c8838", "#86577f", "#3a97ab", "#8d8a80"],
  dark: ["#5cc3bb", "#e2b057", "#88a9dc", "#df8a6d", "#a6c26b", "#c597bd", "#78cadb", "#a29f96"],
};
const AXIS = {
  light: { text: "#5c6472", line: "#e6e2d8", tooltipBg: "#fffefb", tooltipBorder: "#e2ded3", ink: "#1f2633" },
  dark: { text: "#a6aebb", line: "#2b3139", tooltipBg: "#1f242b", tooltipBorder: "#353c46", ink: "#eceae4" },
};

export type RenderType = Exclude<ChartType, "table" | "map"> | "map";

export function resolveAxes(spec: ChartSpec | null, columns: ResultColumn[]) {
  const names = columns.map((c) => c.name);
  const x = spec?.x && names.includes(spec.x) ? spec.x : (columns.find((c) => c.type !== "number")?.name ?? names[0]);
  let y = (spec?.y ?? []).filter((n) => names.includes(n));
  if (!y.length) y = columns.filter((c) => c.type === "number" && c.name !== x).map((c) => c.name);
  return { x, y };
}

/** Which chart types make sense for this result (for the switcher). */
export function chartable(columns: ResultColumn[], rows: Cell[][]): boolean {
  return rows.length > 0 && columns.some((c) => c.type === "number");
}

const LAT = /^(lat|latitude)$/i;
const LON = /^(lon|lng|long|longitude)$/i;
/** Latitude / longitude column indexes, when the result can be plotted on the map. */
export function geoColumns(columns: ResultColumn[]): { lat: number; lon: number } | null {
  const lat = columns.findIndex((c) => LAT.test(c.name));
  const lon = columns.findIndex((c) => LON.test(c.name));
  return lat >= 0 && lon >= 0 ? { lat, lon } : null;
}

const ORDINAL = /(date|jour|day|mois|month|annee|année|year|trimestre|quarter|semaine|week|periode|période|period|heure|hour)/i;
/** A line only makes sense when x is ordered (dates, months, years…), not for unordered categories. */
export function ordinalX(spec: ChartSpec | null, columns: ResultColumn[]): boolean {
  const { x } = resolveAxes(spec, columns);
  const col = columns.find((c) => c.name === x);
  return !!col && (col.type === "date" || col.type === "number" || ORDINAL.test(col.name));
}

/** Bars switch to horizontal past this many categories, so every label stays readable. */
const MANY = 12;
const PIE_MAX = 8;

/** Height a bar chart needs so each horizontal bar keeps a readable label. */
export function chartHeight(type: ChartType, rows: number, base: number): number {
  return type === "bar" && rows > MANY ? Math.min(760, Math.max(base, rows * 22 + 32)) : base;
}

function buildOption(type: ChartType, spec: ChartSpec | null, columns: ResultColumn[], rows: Cell[][], theme: "light" | "dark", lang: Lang): EChartsOption {
  const pal = PALETTE[theme];
  const ax = AXIS[theme];
  const { x, y } = resolveAxes(spec, columns);
  const xi = columns.findIndex((c) => c.name === x);
  const yi = y.map((n) => columns.findIndex((c) => c.name === n));
  const cats = rows.map((r) => (r[xi] === null ? "—" : String(r[xi])));
  const num = (v: Cell) => (typeof v === "number" ? v : v === null ? null : Number(v));
  const tooltip = {
    backgroundColor: ax.tooltipBg,
    borderColor: ax.tooltipBorder,
    borderWidth: 1,
    padding: [8, 12] as [number, number],
    textStyle: { color: ax.ink, fontSize: 12, fontFamily: "var(--font-geist-sans), system-ui" },
    extraCssText: "border-radius:10px;box-shadow:0 12px 28px -12px rgba(15,20,30,.35);",
    valueFormatter: (v: unknown) => (typeof v === "number" ? formatNumber(v, lang) : String(v ?? "—")),
  };
  const base = {
    color: pal,
    animationDuration: 600,
    animationEasing: "cubicOut" as const,
    textStyle: { fontFamily: "var(--font-geist-sans), system-ui", color: ax.text },
  };
  const legend =
    y.length > 1
      ? { top: 0, right: 0, icon: "roundRect", itemWidth: 10, itemHeight: 10, textStyle: { color: ax.text, fontSize: 12 }, data: y.map(humanize) }
      : undefined;

  if (type === "map") {
    const geo = geoColumns(columns);
    const vi = yi.find((i) => i !== geo?.lat && i !== geo?.lon) ?? -1;
    if (geo) {
      const labelIdx = columns.findIndex((c, i) => c.type !== "number" && i !== geo.lat && i !== geo.lon);
      const points = rows
        .map((r) => ({
          name: labelIdx >= 0 && r[labelIdx] !== null ? String(r[labelIdx]) : "",
          value: [num(r[geo.lon]), num(r[geo.lat]), vi >= 0 ? num(r[vi]) : null] as (number | null)[],
        }))
        .filter((p) => p.value[0] !== null && p.value[1] !== null);
      const max = Math.max(1, ...points.map((p) => Math.abs(p.value[2] ?? 0)));
      return {
        ...base,
        tooltip: {
          ...tooltip,
          trigger: "item",
          formatter: (p: unknown) => {
            const d = p as { name: string; value: (number | null)[] };
            const v = d.value[2];
            return `<b>${d.name || "—"}</b>${v !== null && vi >= 0 ? `<br/>${humanize(columns[vi].name)} : ${formatNumber(v, lang)}` : ""}`;
          },
        },
        geo: {
          map: MOROCCO_MAP,
          roam: true,
          aspectScale: 0.86,
          scaleLimit: { min: 0.8, max: 8 },
          itemStyle: { areaColor: theme === "dark" ? "#20262e" : "#f1eee6", borderColor: theme === "dark" ? "#3a424d" : "#d6d1c4", borderWidth: 1 },
          emphasis: { disabled: true },
          tooltip: { show: false },
        },
        series: [
          {
            type: "scatter",
            coordinateSystem: "geo",
            data: points,
            symbolSize: (v: (number | null)[]) => (v[2] === null ? 9 : 7 + 26 * Math.sqrt(Math.abs(v[2]) / max)),
            itemStyle: { color: pal[0], opacity: 0.78, borderColor: theme === "dark" ? "#14181d" : "#fffefb", borderWidth: 1 },
            emphasis: { scale: 1.15, itemStyle: { color: pal[1], opacity: 1 } },
          },
        ],
      } as EChartsOption;
    }
    // no coordinates: fall through to bars
  }

  if (type === "pie") {
    let data = rows.map((r) => ({ name: r[xi] === null ? "—" : String(r[xi]), value: num(r[yi[0]]) ?? 0 }));
    if (data.length > PIE_MAX) {
      // keep the largest slices, fold the long tail into "Autres" so the donut stays legible
      const sorted = [...data].sort((a, b) => b.value - a.value);
      const rest = sorted.slice(PIE_MAX - 1).reduce((acc, d) => acc + d.value, 0);
      data = [...sorted.slice(0, PIE_MAX - 1), { name: lang === "fr" ? "Autres" : "Others", value: rest }];
    }
    return {
      ...base,
      tooltip: { ...tooltip, trigger: "item" },
      legend: { type: "scroll", orient: "vertical", right: 0, top: "middle", icon: "circle", itemWidth: 8, itemHeight: 8, textStyle: { color: ax.text, fontSize: 12 } },
      series: [
        {
          type: "pie",
          radius: ["52%", "78%"],
          center: ["34%", "50%"],
          avoidLabelOverlap: true,
          itemStyle: { borderColor: theme === "dark" ? "#1c2026" : "#fffefb", borderWidth: 2, borderRadius: 4 },
          label: { show: false },
          emphasis: { scale: true, scaleSize: 4 },
          data,
        },
      ],
    };
  }

  if (type === "scatter" && yi.length >= 1) {
    const xIsNum = columns[xi]?.type === "number";
    return {
      ...base,
      tooltip: { ...tooltip, trigger: "item" },
      grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
      xAxis: { type: xIsNum ? "value" : "category", axisLine: { lineStyle: { color: ax.line } }, splitLine: { lineStyle: { color: ax.line } }, axisLabel: { color: ax.text } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: ax.line } }, axisLabel: { color: ax.text, formatter: (v: number) => formatCompact(v, lang) } },
      series: [{ type: "scatter", symbolSize: 9, data: rows.map((r) => [xIsNum ? num(r[xi]) : String(r[xi]), num(r[yi[0]])]) }],
    };
  }

  // bar / line (and map without coordinates)
  const isLine = type === "line";
  const longLabels = !isLine && cats.some((c) => c.length > 12) && cats.length > 4;
  // many categories or long names: horizontal bars, so every label is shown in full
  const horizontal = !isLine && (longLabels || cats.length > MANY);
  const tilt = !isLine && !horizontal && cats.length > 6;
  const catAxis = {
    type: "category" as const,
    data: horizontal ? [...cats].reverse() : cats,
    axisTick: { show: false },
    axisLine: { lineStyle: { color: ax.line } },
    axisLabel: {
      color: ax.text,
      fontSize: 11.5,
      interval: isLine ? ("auto" as const) : 0,
      hideOverlap: isLine,
      rotate: tilt ? 35 : 0,
      width: horizontal ? 150 : tilt ? 96 : undefined,
      overflow: "truncate" as const,
    },
    boundaryGap: !isLine,
  };
  const integers = yi.every((idx) => rows.every((r) => r[idx] === null || Number.isInteger(num(r[idx]))));
  const valAxis = {
    type: "value" as const,
    minInterval: integers ? 1 : undefined,
    splitLine: { lineStyle: { color: ax.line, type: "dashed" as const } },
    axisLabel: { color: ax.text, fontSize: 11.5, formatter: (v: number) => formatCompact(v, lang) },
  };
  const series = yi.map((idx, k) => {
    const values = rows.map((r) => num(r[idx]));
    const data = horizontal ? [...values].reverse() : values;
    if (isLine) {
      return {
        name: humanize(y[k]),
        type: "line" as const,
        data,
        smooth: 0.25,
        symbol: "circle",
        symbolSize: 6,
        showSymbol: rows.length <= 24,
        lineStyle: { width: 2.25 },
        areaStyle:
          yi.length === 1
            ? {
                color: {
                  type: "linear" as const,
                  x: 0,
                  y: 0,
                  x2: 0,
                  y2: 1,
                  colorStops: [
                    { offset: 0, color: pal[0] + "33" },
                    { offset: 1, color: pal[0] + "00" },
                  ],
                },
              }
            : undefined,
      };
    }
    return {
      name: humanize(y[k]),
      type: "bar" as const,
      data,
      barMaxWidth: 34,
      barGap: "18%",
      itemStyle: { borderRadius: horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0] },
    };
  });

  return {
    ...base,
    legend,
    tooltip: { ...tooltip, trigger: "axis", axisPointer: { type: isLine ? "line" : "shadow", shadowStyle: { color: theme === "dark" ? "rgba(255,255,255,0.04)" : "rgba(20,40,60,0.05)" }, lineStyle: { color: ax.line } } },
    grid: { left: 4, right: horizontal ? 20 : 16, top: legend ? 34 : 12, bottom: 4, containLabel: true },
    xAxis: horizontal ? valAxis : catAxis,
    yAxis: horizontal ? catAxis : valAxis,
    series,
  } as EChartsOption;
}

export function Chart({
  type,
  spec,
  columns,
  rows,
  height = 300,
  ariaLabel,
}: {
  type: ChartType;
  spec: ChartSpec | null;
  columns: ResultColumn[];
  rows: Cell[][];
  height?: number;
  ariaLabel?: string;
}) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<ECharts | null>(null);
  const { theme } = useTheme();
  const { lang } = useI18n();
  const option = useMemo(() => buildOption(type, spec, columns, rows, theme, lang), [type, spec, columns, rows, theme, lang]);

  useEffect(() => {
    let disposed = false;
    let ro: ResizeObserver | null = null;
    import("echarts").then((echarts) => {
      if (disposed || !el.current) return;
      if (!echarts.getMap(MOROCCO_MAP)) echarts.registerMap(MOROCCO_MAP, MOROCCO_GEOJSON as unknown as Parameters<typeof echarts.registerMap>[1]);
      inst.current = echarts.init(el.current, undefined, { renderer: "canvas" });
      inst.current.setOption(option, true);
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

  return <div ref={el} role="img" aria-label={ariaLabel ?? spec?.title ?? "chart"} style={{ height: chartHeight(type, rows.length, height) }} className="w-full min-w-0" />;
}

export function Kpi({ spec, columns, rows }: { spec: ChartSpec | null; columns: ResultColumn[]; rows: Cell[][] }) {
  const { lang } = useI18n();
  const { y } = resolveAxes(spec, columns);
  const idx = columns.findIndex((c) => c.name === (y[0] ?? columns[0]?.name));
  const v = rows[0]?.[idx];
  const n = typeof v === "number" ? v : Number(v);
  const money = /(^|_)(ca|chiffre|montant|revenue|revenu|marge|panier)/i.test(columns[idx]?.name ?? "");
  return (
    <div className="flex flex-col gap-1 py-6">
      <span className="text-[13px] text-ink-3">{spec?.title ?? humanize(columns[idx]?.name ?? "")}</span>
      <span className="tabular text-[2.75rem] leading-none font-semibold tracking-[-0.03em] text-ink">
        {/* U+202F (fr group separator) collapses under the tight tracking: use a regular NBSP */}
        {Number.isFinite(n) ? formatNumber(n, lang, 0).replace(/\u202f/g, "\u00a0") : String(v ?? "—")}
        {Number.isFinite(n) && money && <span className="ml-2 text-lg font-medium tracking-normal text-ink-3">MAD</span>}
      </span>
    </div>
  );
}
