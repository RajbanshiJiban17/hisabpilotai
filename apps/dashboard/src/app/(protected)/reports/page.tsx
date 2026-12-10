"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpDown, Columns2, Download, FileSpreadsheet, FileText, Layers, Rows3, X } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type ReconciliationReportRecord,
  type ReportDataRecord,
  type ReportTypeKey,
} from "@/lib/api";
import { formatAgingBucket, formatNpr, formatShortDate } from "@/lib/format";
import {
  DashboardSkeleton,
  DataTablePagination,
  ErrorState,
  PageHeader,
  paginateSlice,
  StatCell,
  StatusPill,
  TableSearchInput,
  TableSkeleton,
} from "@/components/ui/WorkspacePrimitives";

const REPORT_CATALOG: ReadonlyArray<{ key: ReportTypeKey; label: string; desc: string }> = [
  { key: "reconciliation", label: "Reconciliation", desc: "BUSY vs Ledger variance" },
  { key: "outstanding", label: "Outstanding", desc: "Open balances by customer" },
  { key: "due_overdue", label: "Due & Overdue", desc: "Bill ageing & disputes" },
  { key: "reminder_activity", label: "Reminder Activity", desc: "Queue & send history" },
  { key: "delivery_failure", label: "Delivery Failure", desc: "Failed & blocked sends" },
  { key: "import_sync_health", label: "Import & Sync Health", desc: "Jobs & BUSY freshness" },
  { key: "approval_exception", label: "Approval & Exception", desc: "Sign-off & dispute queue" },
  { key: "audit", label: "Audit Log", desc: "Tamper-evident hash chain" },
];

type PartySortKey = "code" | "name" | "bills" | "billed" | "paid" | "credits" | "outstanding" | "busy" | "variance";
type InvoiceSortKey = "invoice" | "date" | "customer" | "overdue" | "billed" | "paid" | "outstanding" | "busy" | "diff";
type SortDir = "asc" | "desc";

function num(v: string | number | null | undefined): number {
  if (typeof v === "number") return Number.isFinite(v) ? v : 0;
  if (!v) return 0;
  const parsed = Number.parseFloat(String(v));
  return Number.isFinite(parsed) ? parsed : 0;
}

function SortHeader({
  label,
  active,
  dir,
  align = "left",
  onClick,
}: {
  label: string;
  active: boolean;
  dir: SortDir;
  align?: "left" | "right";
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1 uppercase tracking-[0.06em] transition-colors hover:text-foreground ${
        align === "right" ? "ml-auto flex-row-reverse" : ""
      } ${active ? "text-primary" : ""}`}
    >
      <span>{label}</span>
      <ArrowUpDown className={`h-3 w-3 ${active ? "opacity-100" : "opacity-45"}`} />
      {active && <span className="text-[9px]">{dir === "asc" ? "▲" : "▼"}</span>}
    </button>
  );
}

export default function ReportsPage() {
  const [reportType, setReportType] = useState<ReportTypeKey>("reconciliation");
  const [asOfDate, setAsOfDate] = useState("");
  const [viewMode, setViewMode] = useState<"party" | "invoice" | "both">("party");
  const [compactRows, setCompactRows] = useState(true);

  // Customer Summary controls
  const [partySearch, setPartySearch] = useState("");
  const [partyFilter, setPartyFilter] = useState<"all" | "balance" | "variance" | "unapplied">("all");
  const [partySortKey, setPartySortKey] = useState<PartySortKey>("code");
  const [partySortDir, setPartySortDir] = useState<SortDir>("asc");
  const [partyPage, setPartyPage] = useState(1);
  const [partyPageSize, setPartyPageSize] = useState(15);

  // Bill-by-Bill Breakdown controls
  const [selectedPartyId, setSelectedPartyId] = useState<number | null>(null);
  const [invoiceSearch, setInvoiceSearch] = useState("");
  const [invoiceFilter, setInvoiceFilter] = useState<"all" | "overdue" | "disputed" | "variance">("all");
  const [invoiceSortKey, setInvoiceSortKey] = useState<InvoiceSortKey>("overdue");
  const [invoiceSortDir, setInvoiceSortDir] = useState<SortDir>("desc");
  const [invoicePage, setInvoicePage] = useState(1);
  const [invoicePageSize, setInvoicePageSize] = useState(15);

  // Other 7 PDF §11.4 reports controls
  const [structSearch, setStructSearch] = useState("");
  const [structSortKey, setStructSortKey] = useState<string>("");
  const [structSortDir, setStructSortDir] = useState<SortDir>("asc");
  const [structPage, setStructPage] = useState(1);
  const [structPageSize, setStructPageSize] = useState(15);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canExport = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );

  const qs = asOfDate ? `?as_of_date=${encodeURIComponent(asOfDate)}` : "";
  const exportQs = asOfDate ? `&as_of_date=${encodeURIComponent(asOfDate)}` : "";
  const structuredQs = `?limit=2000${exportQs}`;

  const reconciliationQuery = useQuery<ReconciliationReportRecord, ApiError>({
    queryKey: ["reports", "reconciliation", asOfDate],
    queryFn: () => apiFetch<ReconciliationReportRecord>(`/reports/reconciliation${qs}`),
    enabled: reportType === "reconciliation",
  });

  const structuredQuery = useQuery<ReportDataRecord, ApiError>({
    queryKey: ["reports", "structured", reportType, asOfDate],
    queryFn: () => apiFetch<ReportDataRecord>(`/reports/${reportType}${structuredQs}`),
    enabled: reportType !== "reconciliation",
  });

  const data = reconciliationQuery.data;

  const topPartyChart = useMemo(() => {
    if (!data) return [];
    return [...data.party_rows]
      .sort((a, b) => num(b.computed_outstanding) - num(a.computed_outstanding))
      .slice(0, 7)
      .map((p) => ({
        name: p.display_name.length > 16 ? `${p.display_name.slice(0, 15)}…` : p.display_name,
        outstanding: Math.round(num(p.computed_outstanding) * 100) / 100,
        paid: Math.round(num(p.allocated_amount) * 100) / 100,
      }));
  }, [data]);

  const selectedPartyLabel = useMemo(() => {
    if (!data || selectedPartyId === null) return null;
    const hit = data.party_rows.find((p) => p.party_id === selectedPartyId);
    return hit ? `${hit.display_name} (${hit.busy_party_code})` : `Party #${selectedPartyId}`;
  }, [data, selectedPartyId]);

  const filteredPartyRows = useMemo(() => {
    if (!data) return [];
    const term = partySearch.trim().toLowerCase();
    const list = data.party_rows.filter((r) => {
      if (partyFilter === "balance" && num(r.computed_outstanding) <= 0) return false;
      if (partyFilter === "variance" && Math.abs(num(r.variance_vs_busy)) < 0.01) return false;
      if (
        partyFilter === "unapplied" &&
        num(r.unapplied_payment_amount) <= 0 &&
        num(r.advance_amount) <= 0
      ) {
        return false;
      }
      if (!term) return true;
      return (
        r.display_name.toLowerCase().includes(term) ||
        r.busy_party_code.toLowerCase().includes(term)
      );
    });
    const mult = partySortDir === "asc" ? 1 : -1;
    return [...list].sort((a, b) => {
      switch (partySortKey) {
        case "name":
          return a.display_name.localeCompare(b.display_name) * mult;
        case "bills":
          return (a.invoice_count - b.invoice_count) * mult;
        case "billed":
          return (num(a.gross_invoice_amount) - num(b.gross_invoice_amount)) * mult;
        case "paid":
          return (num(a.allocated_amount) - num(b.allocated_amount)) * mult;
        case "credits":
          return (num(a.linked_credit_amount) - num(b.linked_credit_amount)) * mult;
        case "outstanding":
          return (num(a.computed_outstanding) - num(b.computed_outstanding)) * mult;
        case "busy":
          return (num(a.busy_pending_amount) - num(b.busy_pending_amount)) * mult;
        case "variance":
          return (num(a.variance_vs_busy) - num(b.variance_vs_busy)) * mult;
        case "code":
        default:
          return a.busy_party_code.localeCompare(b.busy_party_code) * mult;
      }
    });
  }, [data, partySearch, partyFilter, partySortKey, partySortDir]);

  const pagedParties = useMemo(
    () => paginateSlice(filteredPartyRows, partyPage, partyPageSize),
    [filteredPartyRows, partyPage, partyPageSize],
  );

  const filteredInvoiceRows = useMemo(() => {
    if (!data) return [];
    const term = invoiceSearch.trim().toLowerCase();
    const list = data.invoice_rows.filter((r) => {
      if (selectedPartyId !== null && r.party_id !== selectedPartyId) return false;
      if (invoiceFilter === "overdue" && r.days_overdue <= 0) return false;
      if (invoiceFilter === "disputed" && !r.is_disputed) return false;
      if (invoiceFilter === "variance" && Math.abs(num(r.variance_vs_busy)) < 0.01) return false;
      if (!term) return true;
      return (
        r.invoice_number.toLowerCase().includes(term) ||
        r.busy_voucher_key.toLowerCase().includes(term) ||
        r.party_name.toLowerCase().includes(term) ||
        r.busy_party_code.toLowerCase().includes(term)
      );
    });
    const mult = invoiceSortDir === "asc" ? 1 : -1;
    return [...list].sort((a, b) => {
      switch (invoiceSortKey) {
        case "invoice":
          return a.invoice_number.localeCompare(b.invoice_number) * mult;
        case "date":
          return a.invoice_date.localeCompare(b.invoice_date) * mult;
        case "customer":
          return a.party_name.localeCompare(b.party_name) * mult;
        case "billed":
          return (num(a.invoice_amount) - num(b.invoice_amount)) * mult;
        case "paid":
          return (num(a.allocated_amount) - num(b.allocated_amount)) * mult;
        case "outstanding":
          return (num(a.computed_outstanding) - num(b.computed_outstanding)) * mult;
        case "busy":
          return (num(a.busy_pending_amount) - num(b.busy_pending_amount)) * mult;
        case "diff":
          return (num(a.variance_vs_busy) - num(b.variance_vs_busy)) * mult;
        case "overdue":
        default:
          return (a.days_overdue - b.days_overdue) * mult;
      }
    });
  }, [data, selectedPartyId, invoiceSearch, invoiceFilter, invoiceSortKey, invoiceSortDir]);

  const pagedInvoices = useMemo(
    () => paginateSlice(filteredInvoiceRows, invoicePage, invoicePageSize),
    [filteredInvoiceRows, invoicePage, invoicePageSize],
  );

  const filteredStructRows = useMemo(() => {
    const rows = structuredQuery.data?.rows ?? [];
    const cols = structuredQuery.data?.columns ?? [];
    const term = structSearch.trim().toLowerCase();
    const list = term
      ? rows.filter((row) =>
          cols.some((c) => String(row[c.key] ?? "").toLowerCase().includes(term)),
        )
      : rows;
    if (!structSortKey) return list;
    const mult = structSortDir === "asc" ? 1 : -1;
    return [...list].sort((a, b) => {
      const av = a[structSortKey];
      const bv = b[structSortKey];
      const an = Number.parseFloat(String(av ?? ""));
      const bn = Number.parseFloat(String(bv ?? ""));
      if (!Number.isNaN(an) && !Number.isNaN(bn) && /^\s*-?\d+(\.\d+)?\s*$/.test(String(av ?? ""))) {
        return (an - bn) * mult;
      }
      return String(av ?? "").localeCompare(String(bv ?? "")) * mult;
    });
  }, [structuredQuery.data, structSearch, structSortKey, structSortDir]);

  const pagedStructRows = useMemo(
    () => paginateSlice(filteredStructRows, structPage, structPageSize),
    [filteredStructRows, structPage, structPageSize],
  );

  const togglePartySort = (key: PartySortKey) => {
    if (partySortKey === key) {
      setPartySortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setPartySortKey(key);
      setPartySortDir(key === "code" || key === "name" ? "asc" : "desc");
    }
    setPartyPage(1);
  };

  const toggleInvoiceSort = (key: InvoiceSortKey) => {
    if (invoiceSortKey === key) {
      setInvoiceSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setInvoiceSortKey(key);
      setInvoiceSortDir(key === "invoice" || key === "customer" ? "asc" : "desc");
    }
    setInvoicePage(1);
  };

  const toggleStructSort = (key: string) => {
    if (structSortKey === key) {
      setStructSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setStructSortKey(key);
      setStructSortDir("asc");
    }
    setStructPage(1);
  };

  const activeError =
    reportType === "reconciliation" ? reconciliationQuery.error : structuredQuery.error;
  const tableClass = compactRows ? "khata-table khata-table-compact" : "khata-table";

  const renderPartyTable = () => {
    if (!data) return null;
    return (
      <section className="khata-sheet overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border bg-surface-subtle/30 px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xs font-bold uppercase tracking-wider text-foreground">
              Customer Summary ({filteredPartyRows.length.toLocaleString("en-IN")}
              {filteredPartyRows.length !== data.party_rows.length
                ? ` / ${data.party_rows.length.toLocaleString("en-IN")}`
                : ""}
              )
            </h2>
            <TableSearchInput
              value={partySearch}
              onChange={(v) => {
                setPartySearch(v);
                setPartyPage(1);
              }}
              placeholder="Search customer or PTY code..."
              ariaLabel="Search customer summary"
            />
          </div>
          <div className="flex flex-wrap items-center gap-1">
            {(
              [
                ["all", "All"],
                ["balance", "Open Balance"],
                ["variance", "Variance ≠ 0"],
                ["unapplied", "Unapplied / Adv"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setPartyFilter(key);
                  setPartyPage(1);
                }}
                className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                  partyFilter === key
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border bg-card text-muted-foreground hover:text-foreground"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="khata-table-viewport">
          <table className={tableClass}>
            <thead>
              <tr>
                <th className="whitespace-nowrap">
                  <SortHeader
                    label="Code"
                    active={partySortKey === "code"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("code")}
                  />
                </th>
                <th className="min-w-[200px]">
                  <SortHeader
                    label="Customer"
                    active={partySortKey === "name"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("name")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Bills"
                    align="right"
                    active={partySortKey === "bills"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("bills")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Billed"
                    align="right"
                    active={partySortKey === "billed"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("billed")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Matched Paid"
                    align="right"
                    active={partySortKey === "paid"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("paid")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Credits"
                    align="right"
                    active={partySortKey === "credits"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("credits")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Net Balance"
                    align="right"
                    active={partySortKey === "outstanding"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("outstanding")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="BUSY Export"
                    align="right"
                    active={partySortKey === "busy"}
                    dir={partySortDir}
                    onClick={() => togglePartySort("busy")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">Unapplied / Advance</th>
                <th className="whitespace-nowrap text-right">Drill-down</th>
              </tr>
            </thead>
            <tbody>
              {pagedParties.items.length === 0 ? (
                <tr>
                  <td colSpan={10} className="py-8 text-center text-xs text-muted-foreground">
                    No customers match your current filter.
                  </td>
                </tr>
              ) : (
                pagedParties.items.map((r) => {
                  const isFocused = selectedPartyId === r.party_id;
                  return (
                    <tr
                      key={r.party_id}
                      onClick={() => {
                        setSelectedPartyId(isFocused ? null : r.party_id);
                        setInvoicePage(1);
                      }}
                      className={`cursor-pointer ${
                        isFocused
                          ? "bg-primary/[0.08] shadow-[inset_3px_0_0_hsl(var(--primary))]"
                          : ""
                      }`}
                    >
                      <td className="whitespace-nowrap font-mono text-[11px] text-muted-foreground">
                        {r.busy_party_code}
                      </td>
                      <td className="max-w-[260px] truncate font-medium text-foreground" title={r.display_name}>
                        {r.display_name}
                      </td>
                      <td className="ledger-nums whitespace-nowrap text-right font-mono">
                        {r.invoice_count}
                      </td>
                      <td className="ledger-nums whitespace-nowrap text-right font-mono">
                        {formatNpr(r.gross_invoice_amount, false)}
                      </td>
                      <td className="ledger-nums whitespace-nowrap text-right font-mono text-emerald-700 dark:text-emerald-400">
                        {formatNpr(r.allocated_amount, false)}
                      </td>
                      <td className="ledger-nums whitespace-nowrap text-right font-mono">
                        {formatNpr(r.linked_credit_amount, false)}
                      </td>
                      <td className="ledger-nums whitespace-nowrap text-right font-mono font-bold text-primary">
                        {formatNpr(r.computed_outstanding)}
                      </td>
                      <td className="ledger-nums whitespace-nowrap text-right font-mono text-muted-foreground">
                        {formatNpr(r.busy_pending_amount, false)}
                      </td>
                      <td className="ledger-nums whitespace-nowrap text-right font-mono text-accent-warm">
                        {formatNpr(r.unapplied_payment_amount, false)} /{" "}
                        {formatNpr(r.advance_amount, false)}
                      </td>
                      <td className="whitespace-nowrap text-right" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedPartyId(r.party_id);
                            setInvoicePage(1);
                            if (viewMode === "party") setViewMode("invoice");
                          }}
                          className="rounded border border-border bg-card px-2 py-0.5 text-[11px] font-medium text-primary hover:bg-primary/10"
                        >
                          Bills ({r.invoice_count})
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <DataTablePagination
          page={pagedParties.currentPage}
          totalPages={pagedParties.totalPages}
          total={pagedParties.total}
          pageSize={partyPageSize}
          onPageChange={setPartyPage}
          onPageSizeChange={(n) => {
            setPartyPageSize(n);
            setPartyPage(1);
          }}
          itemLabel="customers"
        />
      </section>
    );
  };

  const renderInvoiceTable = () => {
    if (!data) return null;
    return (
      <section className="khata-sheet overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border bg-surface-subtle/30 px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xs font-bold uppercase tracking-wider text-foreground">
              Bill-by-Bill Breakdown ({filteredInvoiceRows.length.toLocaleString("en-IN")}
              {filteredInvoiceRows.length !== data.invoice_rows.length
                ? ` / ${data.invoice_rows.length.toLocaleString("en-IN")}`
                : ""}
              )
            </h2>
            <TableSearchInput
              value={invoiceSearch}
              onChange={(v) => {
                setInvoiceSearch(v);
                setInvoicePage(1);
              }}
              placeholder="Search invoice #, voucher, or customer..."
              ariaLabel="Search bill-by-bill breakdown"
            />
            {selectedPartyLabel && (
              <span className="inline-flex items-center gap-1 rounded-full border border-primary/30 bg-primary/10 px-2.5 py-0.5 text-[11px] font-semibold text-primary">
                <span>Customer: {selectedPartyLabel}</span>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedPartyId(null);
                    setInvoicePage(1);
                  }}
                  aria-label="Clear customer filter"
                  className="rounded-full p-0.5 hover:bg-primary/20"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1">
            {(
              [
                ["all", "All"],
                ["overdue", "Overdue"],
                ["disputed", "Disputed"],
                ["variance", "Variance ≠ 0"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setInvoiceFilter(key);
                  setInvoicePage(1);
                }}
                className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                  invoiceFilter === key
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border bg-card text-muted-foreground hover:text-foreground"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="khata-table-viewport">
          <table className={tableClass}>
            <thead>
              <tr>
                <th className="whitespace-nowrap">
                  <SortHeader
                    label="Invoice #"
                    active={invoiceSortKey === "invoice"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("invoice")}
                  />
                </th>
                <th className="whitespace-nowrap">
                  <SortHeader
                    label="Bill Date"
                    active={invoiceSortKey === "date"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("date")}
                  />
                </th>
                <th className="min-w-[180px]">
                  <SortHeader
                    label="Customer"
                    active={invoiceSortKey === "customer"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("customer")}
                  />
                </th>
                <th className="whitespace-nowrap">
                  <SortHeader
                    label="Ageing Status"
                    active={invoiceSortKey === "overdue"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("overdue")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Billed"
                    align="right"
                    active={invoiceSortKey === "billed"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("billed")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Paid"
                    align="right"
                    active={invoiceSortKey === "paid"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("paid")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Net Balance"
                    align="right"
                    active={invoiceSortKey === "outstanding"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("outstanding")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="BUSY Pending"
                    align="right"
                    active={invoiceSortKey === "busy"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("busy")}
                  />
                </th>
                <th className="whitespace-nowrap text-right">
                  <SortHeader
                    label="Difference"
                    align="right"
                    active={invoiceSortKey === "diff"}
                    dir={invoiceSortDir}
                    onClick={() => toggleInvoiceSort("diff")}
                  />
                </th>
              </tr>
            </thead>
            <tbody>
              {pagedInvoices.items.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-xs text-muted-foreground">
                    No invoices match your current filter.
                  </td>
                </tr>
              ) : (
                pagedInvoices.items.map((r) => (
                  <tr key={r.invoice_id}>
                    <td className="whitespace-nowrap font-mono font-semibold text-foreground">
                      {r.invoice_number}
                    </td>
                    <td className="whitespace-nowrap font-mono text-[11px] text-muted-foreground">
                      {formatShortDate(r.invoice_date)}
                    </td>
                    <td className="max-w-[240px] truncate" title={`${r.party_name} (${r.busy_party_code})`}>
                      <span className="font-medium text-foreground">{r.party_name}</span>{" "}
                      <span className="font-mono text-[10px] text-muted-foreground">
                        {r.busy_party_code}
                      </span>
                    </td>
                    <td className="whitespace-nowrap">
                      <StatusPill
                        label={formatAgingBucket(r.aging_bucket)}
                        tone={
                          r.aging_bucket === "current" || r.aging_bucket === "upcoming"
                            ? "success"
                            : r.aging_bucket === "1_7" ||
                                r.aging_bucket === "1-7" ||
                                r.aging_bucket === "due_today"
                              ? "warning"
                              : "danger"
                        }
                      />
                    </td>
                    <td className="ledger-nums whitespace-nowrap text-right font-mono">
                      {formatNpr(r.invoice_amount, false)}
                    </td>
                    <td className="ledger-nums whitespace-nowrap text-right font-mono text-emerald-700 dark:text-emerald-400">
                      {formatNpr(r.allocated_amount, false)}
                    </td>
                    <td className="ledger-nums whitespace-nowrap text-right font-mono font-bold text-primary">
                      {formatNpr(r.computed_outstanding)}
                    </td>
                    <td className="ledger-nums whitespace-nowrap text-right font-mono text-muted-foreground">
                      {formatNpr(r.busy_pending_amount, false)}
                    </td>
                    <td
                      className={`ledger-nums whitespace-nowrap text-right font-mono ${
                        Math.abs(num(r.variance_vs_busy)) >= 0.01
                          ? "font-semibold text-accent-warm"
                          : "text-muted-foreground"
                      }`}
                    >
                      {formatNpr(r.variance_vs_busy, false)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <DataTablePagination
          page={pagedInvoices.currentPage}
          totalPages={pagedInvoices.totalPages}
          total={pagedInvoices.total}
          pageSize={invoicePageSize}
          onPageChange={setInvoicePage}
          onPageSizeChange={(n) => {
            setInvoicePageSize(n);
            setInvoicePage(1);
          }}
          itemLabel="bills"
        />
      </section>
    );
  };

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="PDF §11.4 Operational Reporting & Exports"
        title="Reports & Export Centre"
        subtitle="8 audit-ready reports exported safely to UTF-8 CSV, styled XLSX, and Devanagari-capable PDF (with formula-injection protection)."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label
              className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground"
              htmlFor="as-of-date"
            >
              As-of Date
            </label>
            <input
              id="as-of-date"
              type="date"
              value={asOfDate}
              onChange={(e) => {
                setAsOfDate(e.target.value);
                setPartyPage(1);
                setInvoicePage(1);
                setStructPage(1);
              }}
              className="khata-input py-1 text-xs"
            />
            {canExport && (
              <>
                <a
                  href={`/api/v1/reports/${reportType}/export?format=csv${exportQs}`}
                  download
                  className="khata-btn-outline text-xs"
                >
                  <Download className="h-3.5 w-3.5 text-primary" />
                  CSV
                </a>
                <a
                  href={`/api/v1/reports/${reportType}/export?format=xlsx${exportQs}`}
                  download
                  className="khata-btn-outline text-xs"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
                  XLSX
                </a>
                <a
                  href={`/api/v1/reports/${reportType}/export?format=pdf${exportQs}`}
                  download
                  className="khata-btn-primary text-xs"
                >
                  <FileText className="h-3.5 w-3.5" />
                  PDF
                </a>
              </>
            )}
          </div>
        }
      />

      {/* 8-Report Selector Grid */}
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {REPORT_CATALOG.map((item) => {
          const active = reportType === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => {
                setReportType(item.key);
                setStructSearch("");
                setStructSortKey("");
                setStructPage(1);
              }}
              className={`khata-sheet p-3.5 text-left transition-colors ${
                active
                  ? "border-primary bg-primary/[0.06] shadow-[inset_3px_0_0_hsl(var(--primary))]"
                  : "hover:bg-surface-subtle/60"
              }`}
            >
              <div className="text-xs font-bold text-foreground">{item.label}</div>
              <div className="mt-0.5 text-[11px] text-muted-foreground">{item.desc}</div>
            </button>
          );
        })}
      </div>

      {activeError && (
        <ErrorState
          message={activeError.message}
          onRetry={() =>
            void (reportType === "reconciliation"
              ? reconciliationQuery.refetch()
              : structuredQuery.refetch())
          }
        />
      )}

      {reportType === "reconciliation" ? (
        reconciliationQuery.isLoading || !data ? (
          <DashboardSkeleton />
        ) : (
          <>
            <section className="khata-strip grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
              <StatCell
                label={`Total Billed (${data.totals.total_invoices_count.toLocaleString("en-IN")} bills)`}
                value={formatNpr(data.totals.gross_invoice_amount)}
                subtext={`As of ${formatShortDate(data.totals.as_of_date)}`}
              />
              <StatCell
                label="Net Outstanding"
                value={formatNpr(data.totals.computed_net_outstanding)}
                subtext={`BUSY Pending: ${formatNpr(data.totals.busy_exported_pending_amount)}`}
                tone="primary"
              />
              <StatCell
                label="Receipts + Credits"
                value={formatNpr(data.totals.total_allocations_applied)}
                subtext={`Credits: ${formatNpr(data.totals.total_linked_credits)} • Unlinked: ${formatNpr(data.totals.total_unlinked_adjustments)}`}
                tone="success"
              />
              <StatCell
                label="Unapplied & Advance"
                value={formatNpr(data.totals.total_unapplied_receipts)}
                subtext={`Advances: ${formatNpr(data.totals.total_advance_receipts)} • ${
                  data.totals.reconciliation_balanced ? "Ledger Balanced ✓" : "Check Variance"
                }`}
                tone={data.totals.reconciliation_balanced ? "warning" : "danger"}
              />
            </section>

            {topPartyChart.length > 0 && (
              <section className="khata-sheet p-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                  <div>
                    <h2 className="text-sm font-bold tracking-tight">
                      Top Customer Exposure vs Settled
                    </h2>
                    <p className="text-xs text-muted-foreground">
                      Highest open NPR balances paired with matched collections.
                    </p>
                  </div>
                  <StatusPill
                    label={
                      data.totals.reconciliation_balanced
                        ? "Matched to BUSY Pending"
                        : "Variance Detected"
                    }
                    tone={data.totals.reconciliation_balanced ? "success" : "warning"}
                  />
                </div>
                <div className="mt-4 h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={topPartyChart}
                      margin={{ top: 8, right: 12, left: 0, bottom: 4 }}
                    >
                      <CartesianGrid
                        strokeDasharray="3 3"
                        vertical={false}
                        stroke="hsl(var(--border))"
                      />
                      <XAxis
                        dataKey="name"
                        tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <YAxis
                        tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                        axisLine={false}
                        tickLine={false}
                        width={64}
                        tickFormatter={(v: number) =>
                          v >= 100000 ? `${(v / 100000).toFixed(1)}L` : `${Math.round(v / 1000)}k`
                        }
                      />
                      <Tooltip
                        formatter={(val) => formatNpr(String(val ?? 0))}
                        contentStyle={{
                          backgroundColor: "hsl(var(--card))",
                          borderColor: "hsl(var(--border))",
                          borderRadius: "6px",
                          fontSize: "12px",
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: "11px" }} />
                      <Bar
                        dataKey="outstanding"
                        name="Net Balance"
                        fill="#C25934"
                        radius={[4, 4, 0, 0]}
                        maxBarSize={32}
                      />
                      <Bar
                        dataKey="paid"
                        name="Paid"
                        fill="#0F5C4D"
                        radius={[4, 4, 0, 0]}
                        maxBarSize={32}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </section>
            )}

            {/* Table Switcher & Row Density Controls */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex flex-wrap rounded-md border border-border bg-surface-subtle p-1">
                <button
                  type="button"
                  onClick={() => setViewMode("party")}
                  className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                    viewMode === "party"
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Customer Summary ({data.party_rows.length.toLocaleString("en-IN")})
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("invoice")}
                  className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                    viewMode === "invoice"
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Bill-by-Bill Breakdown ({data.invoice_rows.length.toLocaleString("en-IN")})
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("both")}
                  className={`inline-flex items-center gap-1.5 rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                    viewMode === "both"
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  <Columns2 className="h-3.5 w-3.5" />
                  Both Tables (Dual)
                </button>
              </div>

              <div className="flex items-center gap-2 text-xs">
                <span className="text-[11px] font-medium text-muted-foreground">Row View:</span>
                <button
                  type="button"
                  onClick={() => setCompactRows(true)}
                  className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-[11px] font-medium ${
                    compactRows
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-border bg-card text-muted-foreground hover:text-foreground"
                  }`}
                >
                  <Rows3 className="h-3.5 w-3.5" />
                  Compact
                </button>
                <button
                  type="button"
                  onClick={() => setCompactRows(false)}
                  className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-[11px] font-medium ${
                    !compactRows
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-border bg-card text-muted-foreground hover:text-foreground"
                  }`}
                >
                  <Layers className="h-3.5 w-3.5" />
                  Comfortable
                </button>
              </div>
            </div>

            {viewMode === "party" && renderPartyTable()}
            {viewMode === "invoice" && renderInvoiceTable()}
            {viewMode === "both" && (
              <div className="space-y-4">
                {renderPartyTable()}
                {renderInvoiceTable()}
              </div>
            )}
          </>
        )
      ) : (
        <section className="khata-sheet overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3.5">
            <div>
              <h2 className="text-sm font-bold tracking-tight">
                {structuredQuery.data?.title || "Report Preview"}
              </h2>
              <p className="text-xs text-muted-foreground">
                {structuredQuery.data?.subtitle || "Loading report rows..."}
              </p>
            </div>
            {structuredQuery.data && (
              <div className="flex flex-wrap gap-2">
                {Object.entries(structuredQuery.data.totals).map(([k, v]) => (
                  <StatusPill
                    key={k}
                    label={`${k.replaceAll("_", " ")}: ${String(v)}`}
                    tone="neutral"
                  />
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface-subtle/30 px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <TableSearchInput
                value={structSearch}
                onChange={(v) => {
                  setStructSearch(v);
                  setStructPage(1);
                }}
                placeholder="Search across all columns..."
                ariaLabel="Search report rows"
              />
              {(structuredQuery.data?.rows.length ?? 0) >= 2000 && (
                <StatusPill
                  label="Preview capped at 2,000 rows — use CSV/XLSX/PDF export for full ledger"
                  tone="warning"
                />
              )}
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setCompactRows(true)}
                className={`rounded border px-2.5 py-1 text-[11px] font-medium ${
                  compactRows
                    ? "border-primary bg-primary/10 text-primary"
                    : "border-border bg-card text-muted-foreground hover:text-foreground"
                }`}
              >
                Compact Rows
              </button>
              <button
                type="button"
                onClick={() => setCompactRows(false)}
                className={`rounded border px-2.5 py-1 text-[11px] font-medium ${
                  !compactRows
                    ? "border-primary bg-primary/10 text-primary"
                    : "border-border bg-card text-muted-foreground hover:text-foreground"
                }`}
              >
                Comfortable
              </button>
            </div>
          </div>

          <div className="khata-table-viewport">
            <table className={tableClass}>
              <thead>
                <tr>
                  {(structuredQuery.data?.columns ?? []).map((col) => (
                    <th
                      key={col.key}
                      className={`whitespace-nowrap ${col.align === "right" ? "text-right" : ""}`}
                    >
                      <SortHeader
                        label={col.label}
                        align={col.align === "right" ? "right" : "left"}
                        active={structSortKey === col.key}
                        dir={structSortDir}
                        onClick={() => toggleStructSort(col.key)}
                      />
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {structuredQuery.isLoading ? (
                  <TableSkeleton rows={10} cols={6} />
                ) : pagedStructRows.items.length === 0 ? (
                  <tr>
                    <td
                      colSpan={Math.max(1, structuredQuery.data?.columns.length ?? 1)}
                      className="py-10 text-center text-xs text-muted-foreground"
                    >
                      No records matched this report period or search.
                    </td>
                  </tr>
                ) : (
                  pagedStructRows.items.map((row, rIdx) => (
                    <tr key={rIdx}>
                      {(structuredQuery.data?.columns ?? []).map((col) => (
                        <td
                          key={col.key}
                          className={`whitespace-nowrap text-xs ${
                            col.align === "right" ? "ledger-nums text-right font-mono" : ""
                          }`}
                        >
                          {String(row[col.key] ?? "—")}
                        </td>
                      ))}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {structuredQuery.data && (
            <DataTablePagination
              page={pagedStructRows.currentPage}
              totalPages={pagedStructRows.totalPages}
              total={pagedStructRows.total}
              pageSize={structPageSize}
              onPageChange={setStructPage}
              onPageSizeChange={(n) => {
                setStructPageSize(n);
                setStructPage(1);
              }}
              itemLabel="rows"
            />
          )}
        </section>
      )}
    </div>
  );
}
