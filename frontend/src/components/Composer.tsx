"use client";

import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { ArrowUp, Mic, Square } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { useToast } from "./Toast";
import { cx } from "./ui";

/* Minimal typing for the Web Speech API (not in lib.dom for all TS versions). */
interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  start: () => void;
  stop: () => void;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
}
type SRCtor = new () => SpeechRecognitionLike;

function getRecognition(): SRCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: SRCtor; webkitSpeechRecognition?: SRCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export interface ComposerHandle {
  focus: () => void;
  setValue: (v: string) => void;
}

export const Composer = forwardRef<ComposerHandle, { onSubmit: (q: string) => void; busy: boolean }>(function Composer({ onSubmit, busy }, ref) {
  const { t, lang } = useI18n();
  const toast = useToast();
  const [value, setValue] = useState("");
  const [listening, setListening] = useState(false);
  const [speechOk, setSpeechOk] = useState(true);
  const ta = useRef<HTMLTextAreaElement>(null);
  const rec = useRef<SpeechRecognitionLike | null>(null);
  const baseText = useRef("");

  useImperativeHandle(ref, () => ({ focus: () => ta.current?.focus(), setValue }), []);

  useEffect(() => {
    setSpeechOk(getRecognition() !== null);
  }, []);

  // auto-grow
  useEffect(() => {
    const el = ta.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  const submit = () => {
    const q = value.trim();
    if (!q || busy) return;
    rec.current?.stop();
    onSubmit(q);
    setValue("");
  };

  const toggleMic = () => {
    if (listening) {
      rec.current?.stop();
      return;
    }
    const Ctor = getRecognition();
    if (!Ctor) {
      toast(t("chat.micUnsupported"), "info");
      return;
    }
    const r = new Ctor();
    r.lang = lang === "fr" ? "fr-FR" : "en-US";
    r.interimResults = true;
    r.continuous = false;
    baseText.current = value ? value.trimEnd() + " " : "";
    r.onresult = (e) => {
      let text = "";
      for (let i = 0; i < e.results.length; i++) text += e.results[i][0].transcript;
      setValue(baseText.current + text);
    };
    r.onend = () => {
      setListening(false);
      ta.current?.focus();
    };
    r.onerror = () => setListening(false);
    rec.current = r;
    setListening(true);
    r.start();
  };

  return (
    <div className="rounded-2xl border border-line bg-surface shadow-[var(--shadow-lift)] transition-[border-color,box-shadow] duration-200 focus-within:border-accent-line">
      <label htmlFor="qm-composer" className="sr-only">
        {t("chat.placeholder")}
      </label>
      <textarea
        id="qm-composer"
        ref={ta}
        value={value}
        rows={1}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
        placeholder={listening ? "…" : t("chat.placeholder")}
        className="block max-h-[200px] w-full resize-none bg-transparent px-4 pt-3.5 pb-1 text-[15px] leading-relaxed text-ink placeholder:text-ink-3 focus:outline-none focus-visible:outline-none"
      />
      <div className="flex items-center gap-2 px-2.5 pb-2.5">
        <p className="hidden pl-1.5 text-[11.5px] text-ink-3 sm:block">{t("chat.hint")}</p>
        <div className="ml-auto flex items-center gap-1.5">
          <button
            type="button"
            onClick={toggleMic}
            aria-label={listening ? t("chat.micStop") : t("chat.mic")}
            title={speechOk ? (listening ? t("chat.micStop") : t("chat.mic")) : t("chat.micUnsupported")}
            aria-pressed={listening}
            className={cx(
              "relative flex size-9 items-center justify-center rounded-xl transition-colors",
              listening ? "bg-danger-soft text-danger" : "text-ink-3 hover:bg-surface-2 hover:text-ink",
              !speechOk && "opacity-50",
            )}
          >
            {listening ? <Square className="size-3.5 fill-current" /> : <Mic className="size-4" />}
            {listening && <span className="absolute inset-0 animate-ping rounded-xl border border-danger/40" aria-hidden />}
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={!value.trim() || busy}
            aria-label={t("chat.send")}
            className="flex size-9 items-center justify-center rounded-xl bg-accent text-on-accent transition-[background-color,opacity,transform] hover:bg-accent-strong active:scale-95 disabled:opacity-35"
          >
            <ArrowUp className="size-4" strokeWidth={2.5} />
          </button>
        </div>
      </div>
    </div>
  );
});
