"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Database, MessageSquareText, PanelLeft, Plus, Search, Star, Trash2, X } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { SHOWCASE_FOLLOW_UP, SHOWCASE_QUESTIONS } from "@/lib/showcase";
import type { ChatMessage, ConversationSummary, DataSource, Stage } from "@/lib/types";
import { AnswerCard } from "@/components/AnswerCard";
import { AppShell, DemoBadge } from "@/components/AppShell";
import { Composer, type ComposerHandle } from "@/components/Composer";
import { StageIndicator } from "@/components/StageIndicator";
import { useToast } from "@/components/Toast";
import { IconButton, Select, Spinner, cx } from "@/components/ui";

interface Pending {
  question: string;
  stage: Stage | null;
  message?: string;
  corrected: boolean;
}

const LANG_TAG: Record<number, string> = { 0: "FR", 1: "FR", 2: "EN", 3: "EN", 4: "DARIJA", 5: "DARIJA" };

function errorAsMessage(question: string, error: string): ChatMessage {
  return {
    id: -Date.now(),
    conversation_id: -1,
    created_at: new Date().toISOString(),
    feedback: null,
    status: "error",
    question,
    language: "fr",
    intent: "data",
    sql: null,
    sql_explanation: null,
    columns: [],
    rows: [],
    row_count: 0,
    truncated: false,
    chart: null,
    summary: null,
    follow_ups: [],
    insights: [],
    confidence: 0,
    attempts: 0,
    tables_used: [],
    masked_columns: [],
    clarification_question: null,
    error,
    latency_ms: 0,
    tokens: { input: 0, output: 0 },
    provider: "",
    model: "",
    demo_mode: false,
  };
}

function ChatScreen() {
  const { t, lang } = useI18n();
  const toast = useToast();
  const [sources, setSources] = useState<DataSource[]>([]);
  const [dsId, setDsId] = useState<number | null>(null);
  const [convs, setConvs] = useState<ConversationSummary[] | null>(null);
  const [query, setQuery] = useState("");
  const [convId, setConvId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingConv, setLoadingConv] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [drawer, setDrawer] = useState(false);
  const composer = useRef<ComposerHandle>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const newest = useRef<HTMLDivElement>(null);
  const seenCount = useRef(0);
  const abort = useRef<AbortController | null>(null);

  const offline = useCallback((url: string) => t("common.offline", { url }), [t]);

  useEffect(() => {
    api.datasources
      .list()
      .then((ds) => {
        setSources(ds);
        setDsId((cur) => cur ?? ds[0]?.id ?? null);
      })
      .catch((e) => toast(errorMessage(e, offline), "error"));
  }, [toast, offline]);

  const refreshConvs = useCallback(
    (q: string) =>
      api.conversations
        .list(q || undefined)
        .then(setConvs)
        .catch(() => setConvs([])),
    [],
  );

  useEffect(() => {
    const h = setTimeout(() => refreshConvs(query), query ? 220 : 0);
    return () => clearTimeout(h);
  }, [query, refreshConvs]);

  // While a question runs, keep the stage indicator in view. When an answer lands, bring the new
  // question + answer to the top of the viewport so the summary is read first (not the SQL footer).
  const isPending = !!pending;
  useEffect(() => {
    if (isPending) {
      bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    } else if (messages.length > seenCount.current) {
      newest.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    seenCount.current = messages.length;
  }, [messages.length, isPending]);

  const openConversation = async (id: number) => {
    abort.current?.abort();
    setPending(null);
    setDrawer(false);
    setConvId(id);
    setLoadingConv(true);
    try {
      const c = await api.conversations.get(id);
      setMessages(c.messages);
      if (c.datasource_id) setDsId(c.datasource_id);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
    } finally {
      setLoadingConv(false);
    }
  };

  const newChat = () => {
    abort.current?.abort();
    setPending(null);
    setConvId(null);
    setMessages([]);
    setDrawer(false);
    composer.current?.focus();
  };

  const ask = async (question: string) => {
    if (pending || dsId === null) return;
    const ctrl = new AbortController();
    abort.current = ctrl;
    setPending({ question, stage: null, corrected: false });
    try {
      const m = await api.chat.askStream({ question, datasource_id: dsId, conversation_id: convId, ui_language: lang }, (e) => {
        if (e.type === "stage") setPending((p) => (p ? { ...p, stage: e.stage, message: e.message, corrected: p.corrected || e.stage === "correct" } : p));
      }, ctrl.signal);
      setMessages((ms) => [...ms, m]);
      if (m.conversation_id !== convId) setConvId(m.conversation_id);
      refreshConvs(query);
    } catch (e) {
      if ((e as Error).name !== "AbortError") setMessages((ms) => [...ms, errorAsMessage(question, errorMessage(e, offline))]);
    } finally {
      if (abort.current === ctrl) setPending(null);
    }
  };

  const updateMessage = (m: ChatMessage) => setMessages((ms) => ms.map((x) => (x.id === m.id ? m : x)));

  const toggleFav = async (c: ConversationSummary) => {
    setConvs((cs) => cs?.map((x) => (x.id === c.id ? { ...x, favorite: !x.favorite } : x)) ?? null);
    try {
      await api.conversations.update(c.id, { favorite: !c.favorite });
    } catch (e) {
      toast(errorMessage(e, offline), "error");
      refreshConvs(query);
    }
  };

  const removeConv = async (c: ConversationSummary) => {
    setConvs((cs) => cs?.filter((x) => x.id !== c.id) ?? null);
    if (convId === c.id) newChat();
    try {
      await api.conversations.remove(c.id);
    } catch (e) {
      toast(errorMessage(e, offline), "error");
      refreshConvs(query);
    }
  };

  const favorites = useMemo(() => convs?.filter((c) => c.favorite) ?? [], [convs]);
  const recent = useMemo(() => convs?.filter((c) => !c.favorite) ?? [], [convs]);
  const title = convId ? (convs?.find((c) => c.id === convId)?.title ?? messages[0]?.question) : t("chat.new");
  const empty = messages.length === 0 && !pending && !loadingConv;

  const sidebar = (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 p-3">
        <button
          type="button"
          onClick={newChat}
          className="flex h-9 flex-1 items-center gap-2 rounded-[10px] border border-line bg-surface px-3 text-[13px] font-medium text-ink shadow-[var(--shadow-soft)] transition-colors hover:border-accent-line"
        >
          <Plus className="size-4 text-accent" /> {t("chat.new")}
        </button>
        <IconButton label={t("chat.closeSidebar")} onClick={() => setDrawer(false)} className="lg:hidden">
          <X className="size-4" />
        </IconButton>
      </div>
      <div className="relative px-3">
        <Search className="pointer-events-none absolute top-1/2 left-5.5 size-3.5 -translate-y-1/2 text-ink-3" aria-hidden />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("chat.search")}
          aria-label={t("chat.search")}
          className="h-8 w-full rounded-lg border border-transparent bg-surface-2 pr-2 pl-8 text-[13px] text-ink placeholder:text-ink-3 focus:border-accent-line focus:bg-surface focus:outline-none"
        />
      </div>
      <div className="mt-2 flex-1 overflow-y-auto px-2 pb-4">
        {convs === null ? (
          <div className="flex flex-col gap-2 p-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="skeleton h-7" />
            ))}
          </div>
        ) : convs.length === 0 ? (
          <p className="px-3 py-6 text-center text-[13px] text-ink-3">{query ? t("chat.noMatch") : t("chat.empty")}</p>
        ) : (
          <>
            {favorites.length > 0 && <ConvGroup label={t("chat.favorites")} items={favorites} active={convId} onOpen={openConversation} onFav={toggleFav} onDelete={removeConv} />}
            {recent.length > 0 && <ConvGroup label={t("chat.recent")} items={recent} active={convId} onOpen={openConversation} onFav={toggleFav} onDelete={removeConv} />}
          </>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex min-h-0 flex-1">
      {/* conversation sidebar: static on lg, drawer below */}
      <aside className="hidden w-[272px] shrink-0 border-r border-line bg-bg lg:block lg:h-dvh lg:sticky lg:top-0">{sidebar}</aside>
      {drawer && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button type="button" aria-label={t("chat.closeSidebar")} className="absolute inset-0 bg-ink/25 backdrop-blur-[2px]" onClick={() => setDrawer(false)} />
          <aside className="animate-settle absolute inset-y-0 left-0 w-[290px] max-w-[85vw] border-r border-line bg-bg shadow-[var(--shadow-lift)]">{sidebar}</aside>
        </div>
      )}

      <main className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-14 z-20 flex h-14 items-center gap-2 border-b border-line bg-bg/90 px-3 backdrop-blur sm:px-5 md:top-0">
          <IconButton label={t("chat.openSidebar")} onClick={() => setDrawer(true)} className="lg:hidden">
            <PanelLeft className="size-[18px]" />
          </IconButton>
          <h1 className="min-w-0 flex-1 truncate text-[14px] font-medium text-ink">{title}</h1>
          <DemoBadge className="hidden sm:inline-flex" />
          <div className="relative flex items-center">
            <Database className="pointer-events-none absolute left-2.5 size-3.5 text-ink-3" aria-hidden />
            <label htmlFor="ds-picker" className="sr-only">
              {t("chat.datasource")}
            </label>
            <Select
              id="ds-picker"
              value={dsId ?? ""}
              onChange={(e) => setDsId(Number(e.target.value))}
              className="h-8 max-w-[220px] truncate rounded-lg pl-8 text-[13px]"
              disabled={!sources.length}
            >
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </div>
        </header>

        <div className="flex-1 px-4 sm:px-6">
          <div className="mx-auto w-full max-w-[860px] pt-8 pb-6">
            {empty && <EmptyChat onPick={ask} />}
            {loadingConv && (
              <div className="flex justify-center py-20">
                <Spinner className="size-5" />
              </div>
            )}
            <div className="flex flex-col gap-10">
              {messages.map((m, i) => (
                <div key={m.id} ref={i === messages.length - 1 ? newest : undefined} className="flex scroll-mt-32 flex-col gap-4 md:scroll-mt-20">
                  <Question text={m.question} />
                  <AnswerCard message={m} onFollowUp={ask} onUpdate={updateMessage} />
                </div>
              ))}
              {pending && (
                <div className="flex flex-col gap-4">
                  <Question text={pending.question} />
                  <StageIndicator stage={pending.stage ?? "routing"} message={pending.message} correcting={pending.corrected} />
                </div>
              )}
            </div>
            <div ref={bottom} />
          </div>
        </div>

        <div className="sticky bottom-0 z-10 bg-gradient-to-t from-bg from-60% to-transparent px-4 pt-6 pb-4 sm:px-6">
          <div className="mx-auto w-full max-w-[860px]">
            <Composer ref={composer} onSubmit={ask} busy={!!pending || dsId === null} />
          </div>
        </div>
      </main>
    </div>
  );
}

function Question({ text }: { text: string }) {
  const { t } = useI18n();
  return (
    <div className="flex items-start gap-3">
      <span className="mt-0.5 rounded-md bg-surface-3 px-1.5 py-0.5 text-[10.5px] font-semibold tracking-wide text-ink-3 uppercase">{t("chat.you")}</span>
      <p className="text-[15.5px] leading-relaxed font-medium text-ink">{text}</p>
    </div>
  );
}

function ConvGroup({
  label,
  items,
  active,
  onOpen,
  onFav,
  onDelete,
}: {
  label: string;
  items: ConversationSummary[];
  active: number | null;
  onOpen: (id: number) => void;
  onFav: (c: ConversationSummary) => void;
  onDelete: (c: ConversationSummary) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="mt-3">
      <p className="px-2.5 pb-1 text-[11.5px] font-medium text-ink-3">{label}</p>
      <ul>
        {items.map((c) => (
          <li key={c.id} className="group relative">
            <button
              type="button"
              onClick={() => onOpen(c.id)}
              aria-current={active === c.id ? "true" : undefined}
              className={cx(
                "flex w-full items-center gap-2 rounded-lg py-1.5 pr-16 pl-2.5 text-left text-[13px] transition-colors",
                active === c.id ? "bg-surface-3 text-ink" : "text-ink-2 hover:bg-surface-2 hover:text-ink",
              )}
            >
              <MessageSquareText className="size-3.5 shrink-0 text-ink-3" aria-hidden />
              <span className="truncate">{c.title}</span>
            </button>
            <div className={cx("absolute top-1/2 right-1 flex -translate-y-1/2 gap-0.5", c.favorite ? "" : "opacity-0 group-focus-within:opacity-100 group-hover:opacity-100")}>
              <IconButton size="sm" label={c.favorite ? t("chat.unfavorite") : t("chat.favorite")} onClick={() => onFav(c)}>
                <Star className={cx("size-3.5", c.favorite && "fill-saffron text-saffron")} />
              </IconButton>
              <IconButton size="sm" label={t("chat.delete")} onClick={() => onDelete(c)} className="opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 hover:!text-danger">
                <Trash2 className="size-3.5" />
              </IconButton>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function EmptyChat({ onPick }: { onPick: (q: string) => void }) {
  const { t } = useI18n();
  return (
    <div className="pt-[6vh] pb-6">
      <h2 className="max-w-xl font-serif text-[2.4rem] leading-[1.1] text-balance text-ink sm:text-[2.75rem]">{t("chat.emptyTitle")}</h2>
      <p className="mt-3 max-w-lg text-[15px] leading-relaxed text-ink-3">{t("chat.emptyBody")}</p>
      <ul className="mt-8 grid gap-2.5 sm:grid-cols-2">
        {SHOWCASE_QUESTIONS.map((q, i) => (
          <li key={q}>
            <button
              type="button"
              onClick={() => onPick(q)}
              className="group flex h-full w-full flex-col gap-2 rounded-xl border border-line bg-surface px-4 py-3.5 text-left transition-[border-color,box-shadow,transform] duration-200 hover:-translate-y-px hover:border-accent-line hover:shadow-[var(--shadow-soft)]"
            >
              <span className="font-mono text-[10.5px] font-medium tracking-wider text-ink-3 group-hover:text-accent">{LANG_TAG[i]}</span>
              <span className="text-[14px] leading-snug text-ink">{q}</span>
              {i === 0 && (
                <span className="text-xs text-ink-3">
                  {t("chat.followUpExample")} : « {SHOWCASE_FOLLOW_UP} »
                </span>
              )}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function Page() {
  return (
    <AppShell>
      <ChatScreen />
    </AppShell>
  );
}
