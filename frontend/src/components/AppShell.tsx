"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { LayoutDashboard, LogOut, MessageSquareText, Moon, Settings2, Sun, WifiOff } from "lucide-react";
import { MOCK } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";
import type { Role } from "@/lib/types";
import { LogoMark } from "./Logo";
import { Popover, Spinner, cx } from "./ui";

export function DemoBadge({ className }: { className?: string }) {
  const { health } = useAuth();
  const { t } = useI18n();
  // className goes on a wrapper so callers can hide/show it without fighting the badge display.
  if (MOCK)
    return (
      <span className={className}>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface-2 px-2.5 py-1 text-[11.5px] font-medium whitespace-nowrap text-ink-2">
          <span className="size-1.5 rounded-full bg-ink-3" aria-hidden />
          {t("app.mockBadge")}
        </span>
      </span>
    );
  if (!health?.demo_mode) return null;
  return (
    <span className={className}>
      <span title={t("app.demoBadgeHint")} className="inline-flex items-center gap-1.5 rounded-full border border-saffron/40 bg-saffron-soft px-2.5 py-1 text-[11.5px] font-medium whitespace-nowrap text-saffron-ink">
        <WifiOff className="size-3" aria-hidden />
        {t("app.demoBadge")}
      </span>
    </span>
  );
}

export function initials(name: string) {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

/** Auth guard + navigation rail (desktop) / top bar (mobile). */
export function AppShell({ children, roles }: { children: ReactNode; roles?: Role[] }) {
  const { status, user, logout } = useAuth();
  const { t, lang, setLang } = useI18n();
  const { theme, toggle } = useTheme();
  const router = useRouter();
  const pathname = usePathname();
  const [menu, setMenu] = useState(false);

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
    else if (status === "authenticated" && roles && user && !roles.includes(user.role)) router.replace("/");
  }, [status, user, roles, router]);

  if (status !== "authenticated" || !user || (roles && !roles.includes(user.role))) {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner className="size-5" />
      </div>
    );
  }

  const nav = [
    { href: "/", label: t("nav.chat"), icon: MessageSquareText, show: true },
    { href: "/dashboards", label: t("nav.dashboards"), icon: LayoutDashboard, show: true },
    { href: "/admin", label: t("nav.admin"), icon: Settings2, show: user.role !== "metier" },
  ].filter((n) => n.show);

  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

  return (
    <div className="flex min-h-dvh flex-col md:flex-row">
      <nav aria-label="Navigation" className="sticky top-0 z-30 flex h-14 shrink-0 items-center gap-1 border-b border-line bg-bg/95 px-3 backdrop-blur md:h-dvh md:w-[60px] md:flex-col md:border-r md:border-b-0 md:px-0 md:py-3">
        <Link href="/" className="mr-2 flex size-9 items-center justify-center rounded-lg md:mr-0 md:mb-4" aria-label="QueryMind">
          <LogoMark />
        </Link>
        {nav.map(({ href, label, icon: Icon }) => (
          <Link
            key={href}
            href={href}
            title={label}
            aria-label={label}
            aria-current={isActive(href) ? "page" : undefined}
            className={cx(
              "flex size-9 items-center justify-center rounded-lg transition-colors duration-150",
              isActive(href) ? "bg-accent-soft text-accent" : "text-ink-3 hover:bg-surface-2 hover:text-ink",
            )}
          >
            <Icon className="size-[18px]" />
          </Link>
        ))}
        <div className="ml-auto flex items-center gap-1 md:mt-auto md:ml-0 md:flex-col">
          <button
            type="button"
            onClick={() => setLang(lang === "fr" ? "en" : "fr")}
            title={t("nav.lang")}
            aria-label={t("nav.lang")}
            className="flex size-9 items-center justify-center rounded-lg font-mono text-[11px] font-semibold tracking-wide text-ink-3 uppercase hover:bg-surface-2 hover:text-ink"
          >
            {lang === "fr" ? "EN" : "FR"}
          </button>
          <button type="button" onClick={toggle} title={t("nav.theme")} aria-label={t("nav.theme")} className="flex size-9 items-center justify-center rounded-lg text-ink-3 hover:bg-surface-2 hover:text-ink">
            {theme === "dark" ? <Sun className="size-[18px]" /> : <Moon className="size-[18px]" />}
          </button>
          <div className="relative md:mt-2">
            <button
              type="button"
              onClick={() => setMenu((m) => !m)}
              aria-label={user.name}
              aria-expanded={menu}
              className="flex size-8 items-center justify-center rounded-full bg-ink text-[11px] font-semibold text-bg ring-2 ring-transparent transition hover:ring-accent-line"
            >
              {initials(user.name)}
            </button>
            <Popover open={menu} onClose={() => setMenu(false)} align="end" className="md:top-auto md:right-auto md:bottom-0 md:left-full md:mt-0 md:ml-2">
              <div className="px-2.5 pt-1.5 pb-2.5">
                <p className="text-sm font-medium text-ink">{user.name}</p>
                <p className="text-xs text-ink-3">{user.email}</p>
                <span className="mt-2 inline-block rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-medium text-accent">{t(`role.${user.role}`)}</span>
              </div>
              <div className="border-t border-line pt-1">
                <button
                  type="button"
                  onClick={() => {
                    setMenu(false);
                    logout();
                    router.replace("/login");
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-ink-2 hover:bg-surface-2 hover:text-ink"
                >
                  <LogOut className="size-4 text-ink-3" />
                  {t("nav.logout")}
                </button>
              </div>
            </Popover>
          </div>
        </div>
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">{children}</div>
    </div>
  );
}
