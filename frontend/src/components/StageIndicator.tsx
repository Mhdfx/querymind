"use client";

import { Check } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { Stage } from "@/lib/types";
import { cx } from "./ui";

export const PIPELINE: Exclude<Stage, "correct">[] = ["routing", "schema", "sql", "guard", "execute", "analyze"];

/** Pipeline progress: routing → schema → sql → guard → execute → analyze. "correct" shows as a retry on execute. */
export function StageIndicator({ stage, message, correcting }: { stage: Stage | null; message?: string; correcting?: boolean }) {
  const { t } = useI18n();
  const effective = stage === "correct" ? "execute" : stage;
  const idx = effective ? PIPELINE.indexOf(effective) : -1;
  return (
    <div className="animate-settle rounded-2xl border border-line bg-surface px-4 py-4 sm:px-5" role="status" aria-live="polite">
      <ol className="flex items-center gap-0">
        {PIPELINE.map((s, i) => {
          const done = i < idx;
          const active = i === idx;
          return (
            <li key={s} className={cx("flex items-center", i < PIPELINE.length - 1 && "flex-1")}>
              <div className="flex flex-col items-center gap-1.5">
                <span
                  className={cx(
                    "flex size-5 items-center justify-center rounded-full border transition-all duration-300",
                    done && "border-accent bg-accent text-on-accent",
                    active && "animate-pulse-dot border-accent bg-accent-soft",
                    !done && !active && "border-line-strong bg-surface",
                  )}
                >
                  {done ? <Check className="size-3" strokeWidth={3} /> : active ? <span className="size-1.5 rounded-full bg-accent" /> : null}
                </span>
                <span className={cx("hidden text-[11px] whitespace-nowrap sm:block", active ? "font-medium text-ink" : done ? "text-ink-2" : "text-ink-3")}>
                  {active && s === "execute" && (correcting || stage === "correct") ? t("stage.correct") : t(`stage.${s}`)}
                </span>
              </div>
              {i < PIPELINE.length - 1 && (
                <span className="mx-1.5 mb-0 h-px flex-1 bg-line sm:mb-5">
                  <span className="block h-px bg-accent transition-[width] duration-500 ease-out" style={{ width: done ? "100%" : "0%" }} />
                </span>
              )}
            </li>
          );
        })}
      </ol>
      {message && <p className="mt-3 text-[13px] text-ink-3 sm:text-center">{message.replace(/\s*(…|\.{3})\s*$/, "")}…</p>}
    </div>
  );
}
