import type { Cell, ResultColumn } from "./types";
import type { Lang, TFn } from "./i18n";

const locale = (lang: Lang) => (lang === "fr" ? "fr-FR" : "en-US");

export function formatNumber(v: number, lang: Lang, maxFrac = 2): string {
  return new Intl.NumberFormat(locale(lang), { maximumFractionDigits: maxFrac }).format(v);
}

/** Compact form for axes and KPI tiles: 18,5 M / 18.5M */
export function formatCompact(v: number, lang: Lang): string {
  return new Intl.NumberFormat(locale(lang), { notation: "compact", maximumFractionDigits: 1 }).format(v);
}

export function formatCell(v: Cell, col: ResultColumn | undefined, lang: Lang): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") {
    if (Number.isInteger(v)) return formatNumber(v, lang, 0);
    return new Intl.NumberFormat(locale(lang), { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v);
  }
  if (typeof v === "boolean") return v ? "1" : "0";
  if (col?.type === "number" && v !== "" && !Number.isNaN(Number(v))) return formatNumber(Number(v), lang);
  return String(v);
}

/** Column names like chiffre_affaires → "Chiffre affaires" */
const ACRONYMS = new Set(["ca", "ht", "ttc", "id", "kpi", "t1", "t2", "t3", "t4", "mad", "cin", "p90"]);
export function humanize(name: string): string {
  const words = name.replace(/_/g, " ").trim().split(/\s+/);
  return words
    .map((w, i) => (ACRONYMS.has(w.toLowerCase()) ? w.toUpperCase() : i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w))
    .join(" ");
}

export function relativeTime(iso: string | null | undefined, t: TFn): string {
  if (!iso) return "";
  const diff = Math.max(0, Date.now() - new Date(iso).getTime());
  const min = Math.floor(diff / 60_000);
  if (min < 1) return t("time.now");
  if (min < 60) return t("time.min", { n: min });
  const h = Math.floor(min / 60);
  if (h < 24) return t("time.hour", { n: h });
  return t("time.day", { n: Math.floor(h / 24) });
}

export function formatDateTime(iso: string, lang: Lang): string {
  return new Intl.DateTimeFormat(locale(lang), { dateStyle: "short", timeStyle: "short" }).format(new Date(iso));
}

export function toCsv(columns: ResultColumn[], rows: Cell[][]): string {
  const esc = (v: Cell) => {
    if (v === null || v === undefined) return "";
    const s = String(v);
    return /[",;\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [columns.map((c) => esc(c.name)).join(","), ...rows.map((r) => r.map(esc).join(","))].join("\n");
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
