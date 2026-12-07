import React from "react";
import { X } from "lucide-react";

interface PageHeaderProps {
  eyebrow?: string;
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
}

export function PageHeader({ eyebrow, title, subtitle, actions }: PageHeaderProps) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-border pb-4">
      <div className="min-w-0 space-y-1">
        {eyebrow && (
          <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-accent-warm">
            {eyebrow}
          </div>
        )}
        <h1 className="text-2xl font-bold tracking-[-0.025em] text-foreground">{title}</h1>
        {subtitle && <p className="max-w-2xl text-[13px] text-muted-foreground">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export type PillTone = "neutral" | "success" | "warning" | "danger" | "primary";

const TONE_MAP: Record<PillTone, { wrap: string; dot: string }> = {
  neutral: {
    wrap: "border-border bg-surface-subtle text-muted-foreground",
    dot: "bg-muted-foreground",
  },
  primary: {
    wrap: "border-primary/25 bg-primary/10 text-primary",
    dot: "bg-primary",
  },
  success: {
    wrap: "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:text-emerald-300",
    dot: "bg-emerald-500",
  },
  warning: {
    wrap: "border-amber-600/30 bg-amber-500/10 text-amber-800 dark:text-amber-300",
    dot: "bg-amber-500",
  },
  danger: {
    wrap: "border-destructive/30 bg-destructive/10 text-destructive",
    dot: "bg-destructive",
  },
};

export function StatusPill({
  label,
  tone = "neutral",
  pulse = false,
}: {
  label: string;
  tone?: PillTone;
  pulse?: boolean;
}) {
  const styles = TONE_MAP[tone];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold leading-4 ${styles.wrap}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${styles.dot} ${pulse ? "animate-pulse" : ""}`} />
      <span>{label}</span>
    </span>
  );
}

export function NoticeBar({
  tone = "success",
  onDismiss,
  children,
}: {
  tone?: "success" | "warning" | "danger";
  onDismiss?: () => void;
  children: React.ReactNode;
}) {
  const styles =
    tone === "danger"
      ? "border-destructive/40 border-l-4 border-l-destructive bg-destructive/10 text-destructive"
      : tone === "warning"
        ? "border-amber-600/40 border-l-4 border-l-amber-600 bg-amber-500/10 text-amber-800 dark:text-amber-200"
        : "border-emerald-600/40 border-l-4 border-l-emerald-600 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200";
  return (
    <div
      className={`flex items-center justify-between gap-3 rounded-md border px-3.5 py-2.5 text-xs font-medium ${styles}`}
    >
      <div>{children}</div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="rounded p-0.5 opacity-70 transition-opacity hover:opacity-100"
          aria-label="Dismiss notification"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-10 text-center">
      {icon && (
        <div className="flex h-10 w-10 items-center justify-center rounded-full border border-border bg-surface-subtle text-muted-foreground">
          {icon}
        </div>
      )}
      <div className="text-xs font-semibold text-foreground">{title}</div>
      {description && <p className="max-w-sm text-[11px] text-muted-foreground">{description}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function StatCell({
  label,
  value,
  subtext,
  tone = "default",
}: {
  label: string;
  value: React.ReactNode;
  subtext?: string;
  tone?: "default" | "primary" | "success" | "warning" | "danger";
}) {
  const valueClass =
    tone === "primary"
      ? "text-primary"
      : tone === "success"
        ? "text-emerald-700 dark:text-emerald-400"
        : tone === "warning"
          ? "text-accent-warm dark:text-amber-400"
          : tone === "danger"
            ? "text-destructive"
            : "text-foreground";

  return (
    <div className="p-4 md:px-5 md:py-4">
      <div className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
        {label}
      </div>
      <div className={`ledger-nums mt-1.5 text-xl font-bold tracking-tight ${valueClass}`}>
        {value}
      </div>
      {subtext && <div className="mt-1 text-[11px] text-muted-foreground">{subtext}</div>}
    </div>
  );
}
