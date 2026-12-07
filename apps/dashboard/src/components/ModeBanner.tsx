"use client";

import React from "react";
import { Lock, Radio } from "lucide-react";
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
      className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-1.5 text-[11px] ${
        isLiveSend
          ? "border-emerald-700/20 bg-emerald-950/5 text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200"
          : "border-border bg-surface-subtle text-foreground/85"
      }`}
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="inline-flex items-center gap-1.5 font-medium">
          <span
            className={`h-2 w-2 rounded-full ${isLiveSend ? "bg-emerald-500 animate-pulse" : "bg-accent-warm"}`}
          />
          <span className="uppercase tracking-[0.06em] text-muted-foreground">{t("dataMode")}:</span>
          <span className="font-mono font-semibold uppercase text-foreground">{dataMode}</span>
        </span>
        <span className="text-border">|</span>
        <span className="inline-flex items-center gap-1.5 font-medium">
          <Radio className="h-3 w-3 text-muted-foreground" />
          <span className="uppercase tracking-[0.06em] text-muted-foreground">{t("sendMode")}:</span>
          <span className="font-mono font-semibold uppercase text-foreground">{sendMode}</span>
        </span>
      </div>

      <span
        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-semibold tracking-wide ${
          goLiveApproved
            ? "bg-emerald-600/15 text-emerald-700 dark:text-emerald-300"
            : "bg-amber-600/15 text-amber-800 dark:text-amber-300"
        }`}
      >
        <Lock className="h-2.5 w-2.5" />
        {goLiveApproved ? t("goLiveApproved") : t("goLivePending")}
      </span>
    </div>
  );
}
