"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { NextIntlClientProvider } from "next-intl";

import enMessages from "@/messages/en.json";
import neMessages from "@/messages/ne.json";

export type AppLocale = "en" | "ne";

interface LocaleContextValue {
  locale: AppLocale;
  toggleLocale: () => void;
}

const LocaleContext = createContext<LocaleContextValue>({
  locale: "en",
  toggleLocale: () => {},
});

const MESSAGES: Record<AppLocale, typeof enMessages> = {
  en: enMessages,
  ne: neMessages,
};

export function LocaleProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocale] = useState<AppLocale>("en");

  useEffect(() => {
    const saved = window.localStorage.getItem("hp_locale");
    if (saved === "ne" || saved === "en") {
      setLocale(saved);
    }
  }, []);

  const toggleLocale = () => {
    setLocale((prev) => {
      const next: AppLocale = prev === "en" ? "ne" : "en";
      window.localStorage.setItem("hp_locale", next);
      return next;
    });
  };

  return (
    <LocaleContext.Provider value={{ locale, toggleLocale }}>
      <NextIntlClientProvider locale={locale} messages={MESSAGES[locale]} timeZone="Asia/Kathmandu">
        {children}
      </NextIntlClientProvider>
    </LocaleContext.Provider>
  );
}

export function useAppLocale() {
  return useContext(LocaleContext);
}
