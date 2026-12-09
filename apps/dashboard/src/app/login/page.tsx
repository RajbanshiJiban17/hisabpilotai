"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ArrowRight, CheckCircle2, Eye, EyeOff, Globe, Lock, Moon, Sun } from "lucide-react";
import { useTranslations } from "next-intl";

import { ApiError, apiFetch, type AuthStatus } from "@/lib/api";
import { HisabMark } from "@/components/HisabMark";
import { useAppLocale } from "@/components/LocaleProvider";
import { useTheme } from "@/components/ThemeProvider";

const loginSchema = z.object({
  email: z.string().email(),
  password: z.string().min(1),
});

type LoginFormValues = z.infer<typeof loginSchema>;

export default function LoginPage() {
  const router = useRouter();
  const t = useTranslations("auth");
  const tCommon = useTranslations("common");
  const { theme, toggleTheme } = useTheme();
  const { toggleLocale } = useAppLocale();
  const [showPassword, setShowPassword] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
  });

  const onSubmit = async (values: LoginFormValues) => {
    setServerError(null);
    try {
      await apiFetch<AuthStatus>("/auth/login", {
        method: "POST",
        body: JSON.stringify(values),
      });
      router.replace("/");
    } catch (err) {
      if (err instanceof ApiError) {
        setServerError(err.message);
      } else {
        setServerError(t("invalidCredentials"));
      }
    }
  };

  return (
    <div className="grid min-h-screen bg-background text-foreground lg:grid-cols-12">
      {/* Left Architectural Khata Showcase */}
      <section className="relative hidden flex-col justify-between overflow-hidden bg-rail px-10 py-10 text-rail-foreground lg:col-span-7 lg:flex xl:px-14">
        <div
          className="pointer-events-none absolute inset-0 opacity-20"
          style={{
            backgroundImage:
              "radial-gradient(circle at 18% 20%, rgba(194, 89, 52, 0.35), transparent 45%), linear-gradient(to right, rgba(255,255,255,0.04) 1px, transparent 1px), linear-gradient(to bottom, rgba(255,255,255,0.04) 1px, transparent 1px)",
            backgroundSize: "100% 100%, 44px 44px, 44px 44px",
          }}
        />

        <div className="relative flex items-center gap-3">
          <HisabMark className="h-9 w-9" />
          <div>
            <div className="text-base font-bold tracking-tight text-white">HisabPilot AI</div>
            <div className="text-[11px] uppercase tracking-[0.14em] text-white/75">
              Kathmandu • BUSY Receivables Ledger
            </div>
          </div>
        </div>

        <div className="relative my-auto max-w-xl space-y-7 py-10">
          <div className="space-y-3">
            <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 px-3 py-1 text-[11px] font-medium text-[#E6A37E]">
              <Lock className="h-3 w-3" />
              Policy-Checked Collections • Zero Blind Sends
            </div>
            <h2 className="text-3xl font-bold leading-tight tracking-[-0.03em] text-white xl:text-4xl">
              Clear khata balances, verified BUSY sync, and controlled customer follow-ups.
            </h2>
            <p className="text-sm leading-relaxed text-white/70">
              Built for Nepali distributors and wholesale teams. Reconcile bills to the paisa,
              enforce quiet hours and disputed holds automatically, and route high-value reminders
              for supervisor sign-off before anything goes out.
            </p>
          </div>

          {/* Authentic Sample Ledger Card */}
          <div className="rounded-lg border border-white/15 bg-[#192420]/90 p-5 shadow-2xl backdrop-blur-sm">
            <div className="flex items-center justify-between border-b border-white/10 pb-3 text-[11px] uppercase tracking-[0.08em] text-white/75">
              <span>Daily Reconciliation Pipeline</span>
              <span className="font-mono text-emerald-300">11 / 11 STAGES OK</span>
            </div>
            <div className="mt-4 grid grid-cols-3 gap-4 border-b border-white/10 pb-4">
              <div>
                <div className="text-[11px] text-white/75">Net Receivable</div>
                <div className="ledger-nums mt-1 font-mono text-base font-bold text-white">
                  NPR 14,85,200
                </div>
              </div>
              <div>
                <div className="text-[11px] text-white/75">Dispute / DNC Holds</div>
                <div className="ledger-nums mt-1 font-mono text-base font-bold text-[#E6A37E]">
                  100% Suppressed
                </div>
              </div>
              <div>
                <div className="text-[11px] text-white/75">Append-Only Audit</div>
                <div className="ledger-nums mt-1 font-mono text-base font-bold text-emerald-300">
                  Tamper-Evident
                </div>
              </div>
            </div>
            <div className="mt-3 space-y-1.5 text-xs text-white/75">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                <span>Stale-sync circuit breaker pauses outreach automatically</span>
              </div>
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                <span>English + नेपाली templates checked against exact invoice totals</span>
              </div>
            </div>
          </div>
        </div>

        <div className="relative grid grid-cols-3 gap-4 border-t border-white/10 pt-5 text-[11px] text-white/75">
          <div>
            <div className="font-semibold text-white/90">Decimal Exact</div>
            <div>NUMERIC(18,2) NPR math</div>
          </div>
          <div>
            <div className="font-semibold text-white/90">Pilot-Safe Mode</div>
            <div>Sandbox &amp; Go-Live lock</div>
          </div>
          <div>
            <div className="font-semibold text-white/90">5 RBAC Roles</div>
            <div>Least-privilege access</div>
          </div>
        </div>
      </section>

      {/* Right Sign-In Desk */}
      <section className="flex flex-col justify-between px-6 py-6 sm:px-10 lg:col-span-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 lg:hidden">
            <HisabMark className="h-7 w-7" />
            <span className="text-sm font-bold tracking-tight">HisabPilot AI</span>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" onClick={toggleLocale} className="khata-btn-outline text-[11px]">
              <Globe className="h-3.5 w-3.5" />
              {tCommon("language")}
            </button>
            <button type="button" onClick={toggleTheme} className="khata-btn-outline text-[11px]">
              {theme === "dark" ? (
                <Sun className="h-3.5 w-3.5" />
              ) : (
                <Moon className="h-3.5 w-3.5" />
              )}
              {theme === "dark" ? tCommon("light") : tCommon("dark")}
            </button>
          </div>
        </div>

        <main className="mx-auto my-auto w-full max-w-sm py-10">
          <div className="mb-7 space-y-1.5">
            <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-accent-warm">
              Workspace Access
            </div>
            <h1 className="text-2xl font-bold tracking-[-0.025em]">{t("signInTitle")}</h1>
            <p className="text-[13px] text-muted-foreground">{t("signInSubtitle")}</p>
          </div>

          {serverError && (
            <div
              role="alert"
              className="mb-5 rounded-md border border-destructive/40 border-l-4 border-l-destructive bg-destructive/10 px-3.5 py-2.5 text-xs font-medium text-destructive"
            >
              {serverError}
            </div>
          )}

          <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
            <div>
              <label
                htmlFor="email"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.04em] text-muted-foreground"
              >
                {t("email")}
              </label>
              <input
                id="email"
                type="email"
                autoComplete="email"
                {...register("email")}
                className="khata-input w-full py-2"
                placeholder="owner@himalayan.example.com"
              />
              {errors.email && (
                <p className="mt-1 text-xs text-destructive">{errors.email.message}</p>
              )}
            </div>

            <div>
              <label
                htmlFor="password"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.04em] text-muted-foreground"
              >
                {t("password")}
              </label>
              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  {...register("password")}
                  className="khata-input w-full py-2 pr-10"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="absolute right-1.5 top-1.5 flex h-7 w-7 items-center justify-center rounded text-muted-foreground hover:text-foreground"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              {errors.password && (
                <p className="mt-1 text-xs text-destructive">{errors.password.message}</p>
              )}
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="khata-btn-primary mt-2 w-full py-2.5 text-sm"
            >
              <span>{isSubmitting ? t("signingIn") : t("signInButton")}</span>
              <ArrowRight className="h-4 w-4" />
            </button>
          </form>

          <div className="mt-8 rounded-md border border-border bg-surface-subtle/60 px-3.5 py-3 text-[11px] text-muted-foreground">
            Protected with Argon2id sessions, role-scoped permissions, and CSRF tokens. Need demo
            access? Sign in with your workspace operator account.
          </div>
        </main>

        <div className="text-center text-[11px] text-muted-foreground lg:text-left">
          HisabPilot AI • Local-first BUSY Receivables &amp; Audit Desk
        </div>
      </section>
    </div>
  );
}
