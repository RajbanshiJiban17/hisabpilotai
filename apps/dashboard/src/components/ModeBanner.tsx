"use client";

import React from "react";
import { AlertTriangle, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";

import type { DataMode, SendMode } from "@/lib/api";

interface ModeBannerProps {
  dataMode: DataMode;
  sendMode: SendMode;
  goLiveApproved: boolean;
}

export function ModeBanner({ dataMode, sendMode, goLiveApproved }: ModeBannerProps) {
  const t = useTranslations("banner");
  const isLiveSend = sendMode === "live" && goLiveApproved;

  return (
    <div
      data-testid="mode-banner"
      className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2 text-xs font-medium ${
        isLiveSend
          ? "border-emerald-500/30 bg-emerald-50 text-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-200"
          : "border-amber-500/30 bg-amber-50 text-amber-950 dark:bg-amber-950/60 dark:text-amber-200"
      }`}
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="inline-flex items-center gap-1.5 font-semibold uppercase tracking-wide">
          {isLiveSend ? <ShieldCheck className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />}
          {t("dataMode")}: <span className="rounded bg-black/10 px-1.5 py-0.5 dark:bg-white/10">{dataMode}</span>
        </span>
        <span className="inline-flex items-center gap-1.5 font-semibold uppercase tracking-wide">
          {t("sendMode")}: <span className="rounded bg-black/10 px-1.5 py-0.5 dark:bg-white/10">{sendMode}</span>
        </span>
      </div>
      <span className="rounded-full border border-current/25 px-2.5 py-0.5 text-[11px] font-semibold">
        {goLiveApproved ? t("goLiveApproved") : t("goLivePending")}
      </span>
    </div>
  );
}
