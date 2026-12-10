import React from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  RefreshCw,
  Search,
  X,
} from "lucide-react";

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
    wrap: "border-border bg-surface-subtle text-foreground/85",
    dot: "bg-muted-foreground",
  },
  primary: {
    wrap: "border-primary/25 bg-primary/10 text-primary",
    dot: "bg-primary",
  },
  success: {
    wrap: "border-emerald-600/25 bg-emerald-600/10 text-emerald-800 dark:text-emerald-300",
    dot: "bg-emerald-500",
  },
  warning: {
    wrap: "border-amber-600/30 bg-amber-500/10 text-amber-900 dark:text-amber-300",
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
        ? "border-amber-600/40 border-l-4 border-l-amber-600 bg-amber-500/10 text-amber-900 dark:text-amber-200"
        : "border-emerald-600/40 border-l-4 border-l-emerald-600 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200";
  return (
    <div
      className={`flex items-center justify-between gap-3 rounded-md border px-3.5 py-2.5 text-xs font-medium ${styles}`}
    >
      <div>{children}</div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="rounded p-0.5 opacity-75 transition-opacity hover:opacity-100"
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

export function ErrorState({
  title = "Unable to load data",
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="khata-sheet flex flex-col items-center justify-center gap-3 border-l-4 border-l-destructive p-8 text-center"
    >
      <AlertTriangle className="h-6 w-6 text-destructive" />
      <div className="space-y-1">
        <div className="text-sm font-bold text-foreground">{title}</div>
        <p className="text-xs text-muted-foreground">{message}</p>
      </div>
      {onRetry && (
        <button type="button" onClick={onRetry} className="khata-btn-outline">
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </button>
      )}
    </div>
  );
}

export function Skeleton({ className = "h-4 w-full" }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded bg-surface-subtle ${className}`}
    />
  );
}

export function DashboardSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading dashboard">
      <div className="khata-strip grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="space-y-2 p-5">
            <Skeleton className="h-3 w-28" />
            <Skeleton className="h-7 w-36" />
            <Skeleton className="h-3 w-24" />
          </div>
        ))}
      </div>
      <div className="grid gap-5 lg:grid-cols-12">
        <div className="khata-sheet p-5 lg:col-span-7 space-y-4">
          <Skeleton className="h-4 w-48" />
          <Skeleton className="h-56 w-full" />
        </div>
        <div className="khata-sheet p-5 lg:col-span-5 space-y-3">
          <Skeleton className="h-4 w-40" />
          {[0, 1, 2, 3, 4].map((r) => (
            <Skeleton key={r} className="h-9 w-full" />
          ))}
        </div>
      </div>
    </div>
  );
}

export function TableSkeleton({ rows = 6, cols = 6 }: { rows?: number; cols?: number }) {
  return (
    <>
      {Array.from({ length: rows }).map((_, rIdx) => (
        <tr key={rIdx} aria-hidden="true">
          {Array.from({ length: cols }).map((__, cIdx) => (
            <td key={cIdx} className="px-4 py-3">
              <Skeleton className="h-4 w-full max-w-[140px]" />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

export function DataTablePagination({
  page,
  totalPages,
  total,
  pageSize,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = [10, 15, 25, 50, 100],
  itemLabel = "records",
}: {
  page: number;
  totalPages: number;
  total: number;
  pageSize: number;
  onPageChange: (nextPage: number) => void;
  onPageSizeChange?: (nextSize: number) => void;
  pageSizeOptions?: number[];
  itemLabel?: string;
}) {
  const safeTotalPages = Math.max(1, totalPages);
  const safePage = Math.min(Math.max(1, page), safeTotalPages);
  const startIdx = total === 0 ? 0 : (safePage - 1) * pageSize + 1;
  const endIdx = total === 0 ? 0 : Math.min(total, safePage * pageSize);

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border bg-surface-subtle/40 px-4 py-2.5 text-xs">
      <div className="text-muted-foreground">
        Showing{" "}
        <span className="ledger-nums font-mono font-semibold text-foreground">
          {startIdx.toLocaleString("en-IN")}–{endIdx.toLocaleString("en-IN")}
        </span>{" "}
        of{" "}
        <span className="ledger-nums font-mono font-semibold text-foreground">
          {total.toLocaleString("en-IN")}
        </span>{" "}
        {itemLabel} · Page{" "}
        <span className="ledger-nums font-mono font-semibold text-foreground">{safePage}</span>/
        <span className="ledger-nums font-mono">{safeTotalPages}</span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {onPageSizeChange && (
          <label className="mr-1 flex items-center gap-1.5 text-muted-foreground">
            <span>Rows</span>
            <select
              aria-label="Rows per page"
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="khata-input py-1 text-xs"
            >
              {pageSizeOptions.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        )}
        <button
          type="button"
          disabled={safePage <= 1}
          onClick={() => onPageChange(1)}
          className="khata-btn-outline px-2 py-1"
          aria-label="First page"
          title="First page"
        >
          <ChevronsLeft className="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          disabled={safePage <= 1}
          onClick={() => onPageChange(safePage - 1)}
          className="khata-btn-outline px-2.5 py-1"
          aria-label="Previous page"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          Prev
        </button>
        {safeTotalPages > 2 && (
          <label className="flex items-center gap-1 px-1 text-[11px] text-muted-foreground">
            <span>Go</span>
            <input
              type="number"
              min={1}
              max={safeTotalPages}
              aria-label="Jump to page"
              value={safePage}
              onChange={(e) => {
                const v = Number.parseInt(e.target.value, 10);
                if (!Number.isNaN(v)) {
                  onPageChange(Math.min(Math.max(1, v), safeTotalPages));
                }
              }}
              className="khata-input ledger-nums w-14 py-1 text-center font-mono text-xs"
            />
          </label>
        )}
        <button
          type="button"
          disabled={safePage >= safeTotalPages}
          onClick={() => onPageChange(safePage + 1)}
          className="khata-btn-outline px-2.5 py-1"
          aria-label="Next page"
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          disabled={safePage >= safeTotalPages}
          onClick={() => onPageChange(safeTotalPages)}
          className="khata-btn-outline px-2 py-1"
          aria-label="Last page"
          title="Last page"
        >
          <ChevronsRight className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}

export function paginateSlice<T>(
  rows: readonly T[],
  page: number,
  pageSize: number,
): { items: T[]; total: number; totalPages: number; currentPage: number } {
  const total = rows.length;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const currentPage = Math.min(Math.max(1, page), totalPages);
  const start = (currentPage - 1) * pageSize;
  return {
    items: rows.slice(start, start + pageSize),
    total,
    totalPages,
    currentPage,
  };
}

export function TableSearchInput({
  value,
  onChange,
  placeholder = "Search records...",
  ariaLabel = "Search table",
}: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  ariaLabel?: string;
}) {
  return (
    <div className="relative min-w-[200px] flex-1 max-w-xs">
      <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
      <input
        type="text"
        aria-label={ariaLabel}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="khata-input w-full py-1.5 pl-8 pr-7 text-xs"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:text-foreground"
        >
          <X className="h-3 w-3" />
        </button>
      )}
    </div>
  );
}

export function StatCell({
  label,
  value,
  subtext,
  icon,
  interactive = false,
  tone = "default",
}: {
  label: string;
  value: React.ReactNode;
  subtext?: string;
  icon?: React.ReactNode;
  interactive?: boolean;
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

  const accentBar =
    tone === "primary"
      ? "border-t-2 border-t-primary"
      : tone === "success"
        ? "border-t-2 border-t-emerald-600"
        : tone === "warning"
          ? "border-t-2 border-t-amber-500"
          : tone === "danger"
            ? "border-t-2 border-t-destructive"
            : "border-t-2 border-t-transparent";

  return (
    <div
      className={`group relative h-full p-4 md:px-5 md:py-4 transition-colors ${accentBar} ${
        interactive ? "hover:bg-surface-subtle/60" : ""
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
          {label}
        </div>
        {icon && (
          <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-border/80 bg-surface-subtle/70 text-muted-foreground transition-colors group-hover:border-primary/30 group-hover:text-primary">
            {icon}
          </span>
        )}
      </div>
      <div className={`ledger-nums mt-1.5 text-xl font-bold tracking-tight ${valueClass}`}>
        {value}
      </div>
      {subtext && <div className="mt-1.5 text-[11px] leading-snug text-muted-foreground">{subtext}</div>}
    </div>
  );
}
