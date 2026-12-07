"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Check, Moon, Sun } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";
import type { DevAccount } from "@/lib/types";
import { DemoBadge, initials } from "@/components/AppShell";
import { Logo } from "@/components/Logo";
import { SqlCode } from "@/components/SqlCode";
import { Button, Field, Input, Spinner, cx } from "@/components/ui";

/** Khatam tessellation: the zellige grid the brand mark comes from. Pure geometry, very low contrast. */
function ZelligeField() {
  return (
    <svg className="absolute inset-0 size-full" aria-hidden>
      <defs>
        <pattern id="khatam" width="56" height="56" patternUnits="userSpaceOnUse">
          <g fill="none" stroke="currentColor" strokeWidth="1">
            <rect x="16" y="16" width="24" height="24" />
            <rect x="16" y="16" width="24" height="24" transform="rotate(45 28 28)" />
            <path d="M0 28h4M52 28h4M28 0v4M28 52v4" />
          </g>
        </pattern>
        <radialGradient id="fade" cx="30%" cy="35%" r="80%">
          <stop offset="0" stopColor="white" stopOpacity="1" />
          <stop offset="1" stopColor="white" stopOpacity="0" />
        </radialGradient>
        <mask id="fade-mask">
          <rect width="100%" height="100%" fill="url(#fade)" />
        </mask>
      </defs>
      <rect width="100%" height="100%" fill="url(#khatam)" mask="url(#fade-mask)" />
    </svg>
  );
}

const PREVIEW_SQL = `SELECT SUM(ve.montant_ht) AS chiffre_affaires
FROM ventes ve JOIN villes v ON v.id = ve.ville_id
WHERE ve.statut <> 'annulee'
  AND v.nom = 'Casablanca'
  AND strftime('%Y', ve.date_vente) = '2025';`;

export default function LoginPage() {
  const { t, lang, setLang } = useI18n();
  const { theme, toggle } = useTheme();
  const { login, status } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [quick, setQuick] = useState<string | null>(null);
  const [accounts, setAccounts] = useState<DevAccount[] | null>(null);

  useEffect(() => {
    if (status === "authenticated") router.replace("/");
  }, [status, router]);

  useEffect(() => {
    api.auth
      .devAccounts()
      .then(setAccounts)
      .catch(() => setAccounts([]));
  }, []);

  const doLogin = async (e: string, p: string) => {
    setError(null);
    try {
      await login(e, p);
      router.replace("/");
    } catch (err) {
      const msg = errorMessage(err, (url) => t("common.offline", { url }));
      setError(msg.startsWith("HTTP 401") || /invalid|incorrect|identifiants/i.test(msg) ? t("login.error") : msg);
    }
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    await doLogin(email, password);
    setSubmitting(false);
  };

  const onQuick = async (a: DevAccount) => {
    setQuick(a.email);
    await doLogin(a.email, "password");
    setQuick(null);
  };

  return (
    <main className="grid min-h-dvh lg:grid-cols-[1.05fr_1fr]">
      {/* Brand side: the product itself, not a slogan */}
      <section className="relative hidden overflow-hidden bg-[oklch(0.25_0.035_215)] text-[oklch(0.95_0.01_90)] lg:flex lg:flex-col lg:justify-between lg:p-12 dark:bg-[oklch(0.2_0.03_215)]">
        <div className="text-[oklch(0.62_0.06_195)] opacity-[0.18]">
          <ZelligeField />
        </div>
        <div className="relative flex items-center gap-2.5">
          <svg viewBox="0 0 32 32" className="size-7" aria-hidden>
            <rect x="7" y="7" width="18" height="18" rx="2.2" fill="oklch(0.78 0.09 190)" />
            <rect x="7" y="7" width="18" height="18" rx="2.2" transform="rotate(45 16 16)" fill="oklch(0.78 0.09 190)" opacity="0.7" />
            <circle cx="16" cy="16" r="4.2" fill="oklch(0.25 0.035 215)" />
            <circle cx="16" cy="16" r="1.7" fill="oklch(0.8 0.13 75)" />
          </svg>
          <span className="text-[15px] font-semibold tracking-[-0.02em]">QueryMind</span>
        </div>

        <div className="relative max-w-xl">
          <h1 className="font-serif text-[3.1rem] leading-[1.05] tracking-[-0.01em] text-balance">{t("login.heroTitle")}</h1>
          <p className="mt-5 max-w-md text-[15px] leading-relaxed text-[oklch(0.84_0.02_200)]">{t("login.heroBody")}</p>

          <figure className="mt-10 max-w-md rounded-2xl border border-white/10 bg-[oklch(0.3_0.035_215/0.85)] p-5 shadow-[0_30px_60px_-30px_rgba(0,0,0,0.6)] backdrop-blur-sm">
            <p className="text-[13px] text-[oklch(0.8_0.02_200)]">
              <span className="mr-2 rounded bg-white/10 px-1.5 py-0.5 font-mono text-[10.5px] tracking-wide uppercase">darija</span>
              chhal bi3na f Casablanca f 2025?
            </p>
            <p className="mt-3 tabular text-[2rem] leading-none font-semibold tracking-[-0.03em]">
              30 218 832 <span className="text-base font-medium text-[oklch(0.78_0.02_200)]">MAD</span>
            </p>
            <p className="mt-1.5 text-[13px] text-[oklch(0.8_0.02_200)]">+15,1 % vs 2024 · confiance 87 %</p>
            <div className="mt-4 rounded-lg bg-black/20 px-3 py-2.5 [&_.sql-kw]:text-[oklch(0.82_0.09_190)] [&_.sql-str]:text-[oklch(0.84_0.1_140)] [&_.sql-fn]:text-[oklch(0.85_0.11_80)] [&_pre]:text-[oklch(0.86_0.015_200)]">
              <SqlCode sql={PREVIEW_SQL} className="!text-[11.5px]" />
            </div>
          </figure>
        </div>

        <ul className="relative flex flex-wrap gap-x-6 gap-y-2 text-[13px] text-[oklch(0.84_0.02_200)]">
          {(["login.point1", "login.point2", "login.point3"] as const).map((k) => (
            <li key={k} className="inline-flex items-center gap-1.5">
              <Check className="size-3.5 text-[oklch(0.8_0.13_75)]" aria-hidden /> {t(k)}
            </li>
          ))}
        </ul>
      </section>

      {/* Form side */}
      <section className="flex flex-col px-6 py-6 sm:px-10">
        <div className="flex items-center justify-between">
          <Logo className="lg:invisible" />
          <div className="flex items-center gap-1">
            <DemoBadge className="mr-2 hidden sm:inline-flex" />
            <button
              type="button"
              onClick={() => setLang(lang === "fr" ? "en" : "fr")}
              className="flex h-9 items-center rounded-lg px-2.5 font-mono text-[11px] font-semibold tracking-wide text-ink-3 uppercase hover:bg-surface-2 hover:text-ink"
              aria-label={t("nav.lang")}
            >
              {lang === "fr" ? "EN" : "FR"}
            </button>
            <button type="button" onClick={toggle} aria-label={t("nav.theme")} className="flex size-9 items-center justify-center rounded-lg text-ink-3 hover:bg-surface-2 hover:text-ink">
              {theme === "dark" ? <Sun className="size-[18px]" /> : <Moon className="size-[18px]" />}
            </button>
          </div>
        </div>

        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-10">
          <h2 className="text-2xl font-semibold tracking-[-0.02em] text-ink">{t("login.title")}</h2>
          <p className="mt-1.5 text-sm text-ink-3">{t("login.subtitle")}</p>

          <form onSubmit={onSubmit} className="mt-8 flex flex-col gap-4" noValidate>
            <Field label={t("login.email")}>{(id) => <Input id={id} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
            <Field label={t("login.password")}>
              {(id) => <Input id={id} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}
            </Field>
            {error && (
              <p role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-[13px] text-danger">
                {error}
              </p>
            )}
            <Button type="submit" variant="primary" loading={submitting} disabled={!email || !password} className="mt-1 w-full">
              {submitting ? t("login.submitting") : t("login.submit")}
            </Button>
          </form>

          {(accounts === null || accounts.length > 0) && (
            <div className="mt-10">
              <p className="text-[13px] font-medium text-ink-2">{t("login.quick")}</p>
              <p className="mt-0.5 text-xs text-ink-3">{t("login.quickHint")}</p>
              <div className="mt-3 flex flex-col gap-2">
                {accounts === null ? (
                  <div className="skeleton h-[60px]" />
                ) : (
                  accounts.map((a) => (
                    <button
                      key={a.email}
                      type="button"
                      onClick={() => onQuick(a)}
                      disabled={quick !== null}
                      className="group flex items-center gap-3 rounded-xl border border-line bg-surface px-3.5 py-3 text-left transition-[border-color,box-shadow,transform] duration-150 hover:border-accent-line hover:shadow-[var(--shadow-soft)] active:translate-y-px disabled:opacity-60"
                    >
                      <span
                        className={cx(
                          "flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                          a.role === "admin" ? "bg-ink text-bg" : a.role === "analyst" ? "bg-accent text-on-accent" : "bg-saffron-soft text-saffron-ink",
                        )}
                      >
                        {initials(a.name)}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-medium text-ink">{a.name}</span>
                        <span className="block truncate text-xs text-ink-3">{a.email}</span>
                      </span>
                      <span className="text-[11.5px] font-medium text-ink-3">{t(`role.${a.role}`)}</span>
                      {quick === a.email ? <Spinner /> : <ArrowRight className="size-4 text-ink-3 transition-transform group-hover:translate-x-0.5 group-hover:text-accent" aria-hidden />}
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
        <p className="text-center text-xs text-ink-3">{t("app.tagline")}</p>
      </section>
    </main>
  );
}
