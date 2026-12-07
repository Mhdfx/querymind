import { cx } from "./ui";

/** Khatam (8-point star from two squares) — a zellige primitive, drawn as exact geometry. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cx("size-7", className)} aria-hidden>
      <rect x="7" y="7" width="18" height="18" rx="2.2" className="fill-accent" />
      <rect x="7" y="7" width="18" height="18" rx="2.2" transform="rotate(45 16 16)" className="fill-accent" opacity="0.72" />
      <circle cx="16" cy="16" r="4.2" className="fill-bg" />
      <circle cx="16" cy="16" r="1.7" className="fill-saffron" />
    </svg>
  );
}

export function Logo({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <span className={cx("inline-flex items-center gap-2.5", className)}>
      <LogoMark />
      {!compact && <span className="text-[15px] font-semibold tracking-[-0.02em] text-ink">QueryMind</span>}
    </span>
  );
}
