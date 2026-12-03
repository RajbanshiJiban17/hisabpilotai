"use client";

import React from "react";
import { useTranslations } from "next-intl";

import type { NavKey } from "@/lib/rbac";

export function ModulePlaceholder({
  navKey,
  scheduledDay,
}: {
  navKey: NavKey;
  scheduledDay: string;
}) {
  const tNav = useTranslations("nav");
  return (
    <div className="rounded-xl border border-border bg-card p-6">
      <h1 className="text-xl font-bold tracking-tight">{tNav(navKey)}</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        Scheduled module ({scheduledDay}). Navigation, authentication, and RBAC shell active.
      </p>
    </div>
  );
}
