"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ArrowUpRight,
  ChartColumn,
  ChartLine,
  ChartPie,
  Check,
  MapPinned,
  ChevronDown,
  CircleHelp,
  Code2,
  Compass,
  Copy,
  Download,
  EyeOff,
  Pencil,
  Pin,
  Plus,
  ShieldAlert,
  Table2,
  ThumbsDown,
  ThumbsUp,
  TrendingDown,
  TrendingUp,
  Sparkles,
  TriangleAlert,
} from "lucide-react";
import { api, ApiError, errorMessage } from "@/lib/api";
import { canEditSql, useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { downloadBlob, formatNumber } from "@/lib/format";
import type { ChartType, ChatMessage, DashboardSummary } from "@/lib/types";
import { Chart, Kpi, chartable, geoColumns, ordinalX } from "./Chart";
import { DataTable } from "./DataTable";
import { SqlCode, formatSql } from "./SqlCode";
import { useToast } from "./Toast";
import { Badge, Button, IconButton, Input, MenuItem, Popover, Segmented, Spinner, Textarea, cx } from "./ui";

type View = "bar" | "line" | "pie" | "map" | "table";

function initialView(m: ChatMessage): View | "kpi" | "scatter" {
  const ct = m.chart?.type;
  if (!chartable(m.columns, m.rows) || !ct || ct === "table") return "table";
  if (ct === "map") return geoColumns(m.columns) ? "map" : "bar";
  if (ct === "line" && !ordinalX(m.chart, m.columns)) return "bar";
  return ct;
}

export function AnswerCard({ message, onFollowUp, onUpdate }: { message: ChatMessage; onFollowUp: (q: string) => void; onUpdate: (m: ChatMessage) => void }) {
  const m = message;
  const { t } = useI18n();

  if (m.status === "clarification") {
    return (
      <div className="animate-settle rounded-2xl border border-saffron/35 bg-saffron-soft/60 p-5">
        <div className="flex items-center gap-2 text-[13px] font-medium text-saffron-ink">
          <CircleHelp className="size-4" aria-hidden /> {t("answer.clarification")}
        </div>
        <p className="mt-2 font-serif text-[1.35rem] leading-snug text-ink">{m.clarification_question ?? m.summary}</p>
        {m.follow_ups.length > 0 && <FollowUps items={m.follow_ups} onPick={onFollowUp} tone="saffron" />}
      </div>
    );
  }

  if (m.status === "off_topic") {
    return (
      <div className="animate-settle rounded-2xl border border-dashed border-line-strong bg-surface-2/50 p-5">
        <div className="flex items-center gap-2 text-[13px] font-medium text-ink-3">
          <Compass className="size-4" aria-hidden /> {t("answer.offTopic")}
        </div>
        <p className="mt-2 text-[15px] leading-relaxed text-ink-2">{m.summary ?? m.error}</p>
        {m.follow_ups.length > 0 && <FollowUps items={m.follow_ups} onPick={onFollowUp} />}
      </div>
    );
  }

  if (m.status === "error") {
    return (
      <div className="animate-settle rounded-2xl border border-danger/30 bg-danger-soft/50 p-5">
        <div className="flex items-center gap-2 text-[13px] font-medium text-danger">
          <ShieldAlert className="size-4" aria-hidden /> {t("answer.error")}
        </div>
        <p className="mt-2 text-[15px] leading-relaxed text-ink">{m.error ?? m.summary}</p>
        {m.sql && (
          <div className="mt-4">
            <SqlSection message={m} onUpdate={onUpdate} defaultOpen />
          </div>
        )}
        {m.follow_ups.length > 0 && <FollowUps items={m.follow_ups} onPick={onFollowUp} />}
      </div>
    );
  }

  return <OkAnswer message={m} onFollowUp={onFollowUp} onUpdate={onUpdate} />;
}

function OkAnswer({ message: m, onFollowUp, onUpdate }: { message: ChatMessage; onFollowUp: (q: string) => void; onUpdate: (m: ChatMessage) => void }) {
  const { t, lang } = useI18n();
  const [view, setView] = useState<View | "kpi" | "scatter">(() => initialView(m));
  const canChart = chartable(m.columns, m.rows);
  const canLine = ordinalX(m.chart, m.columns);
  const canMap = !!geoColumns(m.columns);
  const conf = Math.round(m.confidence * 100);
  const confTone = m.confidence >= 0.8 ? "success" : m.confidence >= 0.6 ? "saffron" : "danger";
  const showTable = view === "table" || (m.rows.length > 1 && view !== "kpi") || (view === "kpi" && m.columns.length > 1);

  return (
    <article className="animate-settle overflow-hidden rounded-2xl border border-line bg-surface shadow-[var(--shadow-soft)]">
      <div className="px-5 pt-5 sm:px-6">
        {m.summary && <p className="max-w-[68ch] font-serif text-[1.4rem] leading-[1.35] text-balance text-ink">{m.summary}</p>}
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs text-ink-3">
          <Badge tone={confTone} title={t("answer.confidence")}>
            {t("answer.confidence")} {conf} %
          </Badge>
          <Badge>
            {m.row_count === 1 ? t("answer.row") : t("answer.rows", { n: formatNumber(m.row_count, lang) })}
            {m.truncated && ` · ${t("answer.truncated")}`}
          </Badge>
          <Badge>{t("answer.latency", { s: formatNumber(m.latency_ms / 1000, lang, 1) })}</Badge>
          {m.attempts > 1 && <Badge tone="saffron">{t("answer.attempts", { n: m.attempts })}</Badge>}
          {m.tables_used.length > 0 && (
            <span className="ml-1 hidden font-mono text-[11.5px] text-ink-3 sm:inline">{m.tables_used.join(" · ")}</span>
          )}
        </div>
        {m.insights.length > 0 && (
          <ul className="mt-4 flex flex-wrap gap-2">
            {m.insights.map((ins, i) => (
              <li key={i} className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[12.5px] text-ink-2">
                {ins.kind === "peak" ? (
                  <TrendingUp className="size-3.5 text-accent" aria-hidden />
                ) : ins.kind === "drop" ? (
                  <TrendingDown className="size-3.5 text-danger" aria-hidden />
                ) : ins.kind === "anomaly" ? (
                  <TriangleAlert className="size-3.5 text-saffron-ink" aria-hidden />
                ) : (
                  <Sparkles className="size-3.5 text-accent" aria-hidden />
                )}
                {ins.text}
              </li>
            ))}
          </ul>
        )}
      </div>

      {m.rows.length === 0 ? (
        <p className="mx-5 mt-5 rounded-xl border border-dashed border-line px-4 py-6 text-center text-sm text-ink-3 sm:mx-6">{t("answer.noRows")}</p>
      ) : (
        <div className="mt-5 px-5 sm:px-6">
          {canChart && view !== "kpi" && (
            <div className="mb-3 flex items-center justify-between gap-3">
              <h3 className="truncate text-[13px] font-medium text-ink-2">{m.chart?.title}</h3>
              <Segmented<View>
                label={t("answer.chart")}
                value={view === "scatter" ? "bar" : view}
                onChange={setView}
                options={[
                  ...(canMap ? [{ value: "map" as const, label: t("answer.map"), icon: <MapPinned className="size-3.5" /> }] : []),
                  { value: "bar" as const, label: t("answer.bar"), icon: <ChartColumn className="size-3.5" /> },
                  ...(canLine ? [{ value: "line" as const, label: t("answer.line"), icon: <ChartLine className="size-3.5" /> }] : []),
                  { value: "pie" as const, label: t("answer.pie"), icon: <ChartPie className="size-3.5" /> },
                  { value: "table" as const, label: t("answer.table"), icon: <Table2 className="size-3.5" /> },
                ]}
              />
            </div>
          )}
          {view === "kpi" ? (
            <Kpi spec={m.chart} columns={m.columns} rows={m.rows} />
          ) : view !== "table" ? (
            <Chart type={view as ChartType} spec={m.chart} columns={m.columns} rows={m.rows} height={view === "map" ? 440 : m.rows.length > 10 ? 340 : 290} />
          ) : null}
          {showTable && (
            <div className={view === "table" ? "" : "mt-4"}>
              <DataTable columns={m.columns} rows={m.rows} masked={m.masked_columns} />
            </div>
          )}
        </div>
      )}

      {m.masked_columns.length > 0 && (
        <p className="mx-5 mt-4 flex items-start gap-2 rounded-lg bg-saffron-soft/70 px-3 py-2 text-[12.5px] text-saffron-ink sm:mx-6">
          <EyeOff className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {t("answer.masked", { cols: m.masked_columns.join(", ") })}
        </p>
      )}

      {m.sql && (
        <div className="mt-5 border-t border-line">
          <SqlSection message={m} onUpdate={onUpdate} />
        </div>
      )}

      <div className="border-t border-line px-5 py-4 sm:px-6">
        {m.follow_ups.length > 0 && <FollowUps items={m.follow_ups} onPick={onFollowUp} label={t("answer.followUps")} />}
        <ActionBar message={m} onUpdate={onUpdate} />
      </div>
    </article>
  );
}

function FollowUps({ items, onPick, label, tone }: { items: string[]; onPick: (q: string) => void; label?: string; tone?: "saffron" }) {
  return (
    <div className="mt-1">
      {label && <p className="mb-2 text-xs font-medium text-ink-3">{label}</p>}
      <div className={cx("flex flex-wrap gap-2", !label && "mt-3")}>
        {items.slice(0, 3).map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => onPick(q)}
            className={cx(
              "group inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-left text-[13px] transition-colors duration-150",
              tone === "saffron" ? "border-saffron/40 bg-surface text-ink hover:border-saffron" : "border-line bg-surface text-ink-2 hover:border-accent-line hover:text-ink",
            )}
          >
            {q}
            <ArrowUpRight className="size-3.5 text-ink-3 transition-transform duration-150 group-hover:translate-x-px group-hover:-translate-y-px group-hover:text-accent" aria-hidden />
          </button>
        ))}
      </div>
    </div>
  );
}

function SqlSection({ message: m, onUpdate, defaultOpen }: { message: ChatMessage; onUpdate: (m: ChatMessage) => void; defaultOpen?: boolean }) {
  const { t } = useI18n();
  const { user } = useAuth();
  const toast = useToast();
  const [open, setOpen] = useState(!!defaultOpen);
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(m.sql ?? "");
  const [saving, setSaving] = useState(false);

  const copy = async () => {
    await navigator.clipboard.writeText(m.sql ?? "");
    setCopied(true);
    setTimeout(() => setCopied(false), 1400);
  };

  const run = async () => {
    setSaving(true);
    try {
      const updated = await api.messages.correct(m.id, draft);
      onUpdate(updated);
      setEditing(false);
      toast(t("answer.corrected"), "success");
    } catch (e) {
      toast(errorMessage(e, (url) => t("common.offline", { url })), "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center gap-2 px-5 py-3 text-left text-[13px] font-medium text-ink-2 transition-colors hover:text-ink sm:px-6"
      >
        <Code2 className="size-4 text-ink-3" aria-hidden />
        {t("answer.sql")}
        <ChevronDown className={cx("ml-auto size-4 text-ink-3 transition-transform duration-200", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <div className="px-5 pb-5 sm:px-6">
          {m.sql_explanation && (
            <div className="mb-3 rounded-xl bg-accent-soft/70 px-4 py-3">
              <p className="text-xs font-medium text-accent">{t("answer.explanation")}</p>
              <p className="mt-1 text-[13.5px] leading-relaxed text-ink">{m.sql_explanation}</p>
            </div>
          )}
          {editing ? (
            <div className="flex flex-col gap-2">
              <Textarea
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                rows={Math.min(18, Math.max(8, draft.split("\n").length + 1))}
                className="resize-y font-mono text-[12.5px] leading-[1.7]"
                spellCheck={false}
                autoFocus
                aria-label={t("answer.editSql")}
              />
              <div className="flex justify-end gap-2">
                <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                  {t("answer.cancel")}
                </Button>
                <Button size="sm" variant="primary" loading={saving} onClick={run} disabled={!draft.trim()}>
                  {t("answer.runSql")}
                </Button>
              </div>
            </div>
          ) : (
            <div className="overflow-hidden rounded-xl border border-line bg-surface-2/70">
              <div className="flex items-center gap-1 border-b border-line/70 py-1 pr-1.5 pl-4">
                <span className="flex-1 font-mono text-[10.5px] font-medium tracking-wider text-ink-3 uppercase">{t("answer.sqlReadOnly")}</span>
                {canEditSql(user) && (
                  <IconButton
                    size="sm"
                    label={t("answer.editSql")}
                    onClick={() => {
                      setDraft(formatSql(m.sql ?? ""));
                      setEditing(true);
                    }}
                  >
                    <Pencil className="size-3.5" />
                  </IconButton>
                )}
                <IconButton size="sm" label={copied ? t("answer.copied") : t("answer.copy")} onClick={copy}>
                  {copied ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
                </IconButton>
              </div>
              <SqlCode sql={m.sql ?? ""} pretty className="px-4 py-3" />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ActionBar({ message: m, onUpdate }: { message: ChatMessage; onUpdate: (m: ChatMessage) => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [exportOpen, setExportOpen] = useState(false);
  const [pinOpen, setPinOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const offline = useCallback((url: string) => t("common.offline", { url }), [t]);

  const feedback = async (rating: 1 | -1) => {
    const prev = m.feedback;
    onUpdate({ ...m, feedback: rating });
    try {
      await api.messages.feedback(m.id, rating);
      toast(t("answer.thanks"), "success");
    } catch (e) {
      onUpdate({ ...m, feedback: prev });
      toast(errorMessage(e, offline), "error");
    }
  };

  const doExport = async (fmt: "csv" | "xlsx" | "pdf") => {
    setExportOpen(false);
    setBusy(fmt);
    try {
      const { blob, filename } = await api.messages.exportFile(m.id, fmt);
      downloadBlob(blob, filename);
    } catch (e) {
      if (e instanceof ApiError && e.message.startsWith("EXPORT_UNAVAILABLE")) toast(t("answer.exportUnavailable", { fmt: fmt.toUpperCase() }), "info");
      else toast(errorMessage(e, offline), "error");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="mt-4 flex flex-wrap items-center gap-1">
      <IconButton label={t("answer.helpful")} active={m.feedback === 1} onClick={() => feedback(1)} aria-pressed={m.feedback === 1}>
        <ThumbsUp className="size-4" />
      </IconButton>
      <IconButton label={t("answer.notHelpful")} active={m.feedback === -1} onClick={() => feedback(-1)} aria-pressed={m.feedback === -1} className={m.feedback === -1 ? "!bg-danger-soft !text-danger" : ""}>
        <ThumbsDown className="size-4" />
      </IconButton>
      <span className="mx-1 h-5 w-px bg-line" aria-hidden />
      <div className="relative">
        <Button size="sm" variant="ghost" icon={<Pin className="size-3.5" />} onClick={() => setPinOpen((o) => !o)} aria-expanded={pinOpen}>
          {t("answer.pin")}
        </Button>
        <PinPopover open={pinOpen} onClose={() => setPinOpen(false)} message={m} />
      </div>
      <div className="relative">
        <Button size="sm" variant="ghost" icon={busy ? <Spinner className="size-3.5" /> : <Download className="size-3.5" />} onClick={() => setExportOpen((o) => !o)} aria-expanded={exportOpen}>
          {t("answer.export")}
        </Button>
        <Popover open={exportOpen} onClose={() => setExportOpen(false)} side="top" className="min-w-40">
          {(["csv", "xlsx", "pdf"] as const).map((f) => (
            <MenuItem key={f} onClick={() => doExport(f)}>
              <span className="font-mono text-xs uppercase">{f}</span>
            </MenuItem>
          ))}
        </Popover>
      </div>
      <span className="ml-auto hidden text-[11.5px] text-ink-3 sm:inline">
        {m.provider} · {m.model}
      </span>
    </div>
  );
}

function PinPopover({ open, onClose, message }: { open: boolean; onClose: () => void; message: ChatMessage }) {
  const { t } = useI18n();
  const toast = useToast();
  const [boards, setBoards] = useState<DashboardSummary[] | null>(null);
  const [title, setTitle] = useState(message.chart?.title ?? message.question);
  const [newName, setNewName] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    api.dashboards
      .list()
      .then((b) => alive && setBoards(b))
      .catch(() => alive && setBoards([]));
    return () => {
      alive = false;
    };
  }, [open]);

  const pin = async (board: DashboardSummary | null) => {
    setSaving(true);
    try {
      const target = board ?? (await api.dashboards.create(newName.trim()));
      await api.dashboards.addWidget(target.id, message.id, title.trim() || message.question);
      toast(t("pin.done", { name: target.name }), "success");
      onClose();
      setNewName("");
    } catch (e) {
      toast(errorMessage(e, (url) => t("common.offline", { url })), "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Popover open={open} onClose={onClose} side="top" className="w-72 p-3">
      <p className="text-[13px] font-medium text-ink">{t("pin.title")}</p>
      <label className="mt-3 block text-xs text-ink-3" htmlFor={`pin-title-${message.id}`}>
        {t("pin.widgetTitle")}
      </label>
      <Input id={`pin-title-${message.id}`} value={title} onChange={(e) => setTitle(e.target.value)} className="mt-1 h-9" />
      <p className="mt-3 mb-1 text-xs text-ink-3">{t("pin.choose")}</p>
      <div className="max-h-40 overflow-y-auto">
        {boards === null ? (
          <div className="flex justify-center py-3">
            <Spinner />
          </div>
        ) : (
          boards.map((b) => (
            <MenuItem key={b.id} onClick={() => pin(b)} disabled={saving} icon={<Pin className="size-3.5" />}>
              <span className="truncate">{b.name}</span>
            </MenuItem>
          ))
        )}
      </div>
      <form
        className="mt-2 flex gap-1.5 border-t border-line pt-2.5"
        onSubmit={(e) => {
          e.preventDefault();
          if (newName.trim()) pin(null);
        }}
      >
        <Input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder={t("pin.newName")} aria-label={t("pin.newName")} className="h-9 text-[13px]" />
        <IconButton type="submit" label={t("pin.new")} disabled={!newName.trim() || saving} className="border border-line">
          <Plus className="size-4" />
        </IconButton>
      </form>
    </Popover>
  );
}
