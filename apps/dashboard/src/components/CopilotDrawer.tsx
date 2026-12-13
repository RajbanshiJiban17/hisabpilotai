"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowUpRight,
  Bot,
  CheckCircle2,
  Loader2,
  Send,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";

import {
  ApiError,
  apiFetch,
  type ChatbotActionResponse,
  type ChatbotActionSuggestion,
  type ChatbotCardRow,
  type ChatbotQueryResponse,
} from "@/lib/api";

interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  text: string;
  language?: "en" | "ne";
  cards?: ChatbotCardRow[];
  actions?: ChatbotActionSuggestion[];
  actionResult?: string;
}

const STARTER_PROMPTS = {
  ne: [
    "कसको कति बाँकी छ?",
    "आज कसलाई payment reminder पठाउने?",
    "म्यासेज किन आइरहेको छैन?",
    "समग्र हिसाब र सुझाव दिनुहोस्",
  ],
  en: [
    "Who owes how much right now?",
    "Who should we collect payments from today?",
    "Why aren't messages going out?",
    "Today's summary & collection suggestions",
  ],
};

function renderBoldSegments(line: string): React.ReactNode {
  const parts = line.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={i} className="font-semibold text-foreground">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

function FormattedReply({ text }: { text: string }) {
  return (
    <div className="space-y-1 text-xs leading-relaxed text-foreground/90">
      {text.split("\n").map((rawLine, idx) => {
        const line = rawLine.trimEnd();
        if (!line.trim()) {
          return <div key={idx} className="h-1" />;
        }
        if (line.startsWith("> ")) {
          return (
            <blockquote
              key={idx}
              className="rounded border-l-2 border-primary bg-surface-subtle px-2.5 py-1.5 text-[11px] italic text-foreground"
            >
              {renderBoldSegments(line.slice(2))}
            </blockquote>
          );
        }
        return <div key={idx}>{renderBoldSegments(line)}</div>;
      })}
    </div>
  );
}

function badgeToneClass(tone: ChatbotCardRow["badge_tone"]): string {
  if (tone === "danger") return "bg-rose-500/15 text-rose-700 dark:text-rose-300";
  if (tone === "warn") return "bg-amber-500/15 text-amber-700 dark:text-amber-300";
  if (tone === "good") return "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
  return "bg-muted text-muted-foreground";
}

export function CopilotDrawer({ appLocale }: { appLocale: "en" | "ne" }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [chatLang, setChatLang] = useState<"auto" | "en" | "ne">("auto");
  const [input, setInput] = useState("");
  const [activePartyId, setActivePartyId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") {
        e.preventDefault();
        setOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, open]);

  const chatMut = useMutation({
    mutationFn: (text: string) =>
      apiFetch<ChatbotQueryResponse>("/assistant/chat", {
        method: "POST",
        body: JSON.stringify({
          message: text,
          language: chatLang,
          context_party_id: activePartyId,
          history: messages.slice(-6).map((m) => ({ role: m.role, content: m.text })),
        }),
      }),
    onSuccess: (res) => {
      if (res.active_party_id) {
        setActivePartyId(res.active_party_id);
      }
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          text: res.reply,
          language: res.language,
          cards: res.cards,
          actions: res.recommended_actions,
        },
      ]);
    },
    onError: (err: Error) => {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "assistant",
          text:
            err instanceof ApiError
              ? err.message
              : "Unable to query receivables data right now.",
        },
      ]);
    },
  });

  const actionMut = useMutation({
    mutationFn: (act: ChatbotActionSuggestion) =>
      apiFetch<ChatbotActionResponse>("/assistant/action", {
        method: "POST",
        body: JSON.stringify({
          action_id: act.action_id,
          party_id: act.party_id ?? null,
          language: chatLang === "ne" || appLocale === "ne" ? "ne" : "en",
        }),
      }),
    onSuccess: (res) => {
      setActionMsg(res.summary);
      setMessages((prev) => [
        ...prev,
        {
          id: `act-${Date.now()}`,
          role: "assistant",
          text: res.summary,
          actionResult: "Executed",
        },
      ]);
      void qc.invalidateQueries({ queryKey: ["notifications"] });
      void qc.invalidateQueries({ queryKey: ["approvals"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err: Error) => {
      setActionMsg(err instanceof ApiError ? err.message : "Action failed");
    },
  });

  const submitQuestion = (rawText?: string) => {
    const q = (rawText ?? input).trim();
    if (!q || chatMut.isPending) return;
    setActionMsg(null);
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: "user", text: q },
    ]);
    if (!rawText) setInput("");
    chatMut.mutate(q);
  };

  const displayLang = chatLang === "auto" ? appLocale : chatLang;
  const starterPrompts = STARTER_PROMPTS[displayLang];

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Open HisabPilot AI Copilot"
        className="fixed bottom-5 right-5 z-40 inline-flex items-center gap-2 rounded-full bg-primary px-4 py-2.5 text-xs font-semibold text-primary-foreground shadow-lg transition hover:opacity-95 focus:outline-none focus:ring-2 focus:ring-ring"
      >
        <Bot className="h-4 w-4" />
        <span>{appLocale === "ne" ? "HisabPilot सहायक" : "HisabPilot Copilot"}</span>
        <span className="hidden rounded bg-white/15 px-1.5 py-0.5 font-mono text-[10px] sm:inline">
          Ctrl J
        </span>
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/35 backdrop-blur-[1px]"
          onClick={() => setOpen(false)}
        >
          <aside
            className="flex h-full w-full max-w-lg flex-col border-l border-border bg-card shadow-2xl"
            onClick={(e) => e.stopPropagation()}
            aria-label="HisabPilot Grounded Receivables Copilot"
          >
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/15 text-primary">
                  <Sparkles className="h-4 w-4" />
                </div>
                <div>
                  <div className="flex items-center gap-1.5 text-sm font-bold text-foreground">
                    <span>HisabPilot Copilot</span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300">
                      <ShieldCheck className="h-3 w-3" />
                      DB Grounded
                    </span>
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Zero-hallucination ledger answers · EN / नेपाली
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <select
                  aria-label="Copilot reply language"
                  value={chatLang}
                  onChange={(e) => setChatLang(e.target.value as "auto" | "en" | "ne")}
                  className="rounded border border-border bg-background px-2 py-1 text-[11px] font-medium"
                >
                  <option value="auto">Auto (EN/NE)</option>
                  <option value="ne">नेपाली</option>
                  <option value="en">English</option>
                </select>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  aria-label="Close Copilot"
                  className="rounded p-1.5 text-muted-foreground hover:bg-surface-subtle hover:text-foreground"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-4">
              {messages.length === 0 && (
                <div className="space-y-3 rounded-lg border border-border bg-surface-subtle/60 p-3.5">
                  <div className="text-xs font-semibold text-foreground">
                    {displayLang === "ne"
                      ? "नमस्ते! म तपाईँको वास्तविक खाता (MySQL Ledger) बाट तुरुन्त हिसाब र सुझाव दिन्छु:"
                      : "Ask anything about live customer dues, collection priorities, or message delivery:"}
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    {displayLang === "ne"
                      ? "कुनै अनुमान वा काल्पनिक अंक हुँदैन — हरेक उत्तर प्रत्यक्ष बिल, भुक्तानी र नीति जाँचमा आधारित हुन्छ।"
                      : "Every balance, overdue count, and diagnostic comes straight from live ledger records with zero fabricated numbers."}
                  </p>
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {starterPrompts.map((p) => (
                      <button
                        key={p}
                        type="button"
                        onClick={() => submitQuestion(p)}
                        className="rounded-full border border-border bg-card px-2.5 py-1 text-left text-[11px] font-medium text-foreground hover:border-primary hover:text-primary"
                      >
                        {p}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex flex-col gap-1.5 ${
                    m.role === "user" ? "items-end" : "items-start"
                  }`}
                >
                  <div
                    className={`max-w-[92%] rounded-xl px-3.5 py-2.5 ${
                      m.role === "user"
                        ? "bg-primary text-xs text-primary-foreground"
                        : "border border-border bg-background text-foreground"
                    }`}
                  >
                    {m.role === "user" ? (
                      <span>{m.text}</span>
                    ) : (
                      <FormattedReply text={m.text} />
                    )}
                  </div>

                  {m.cards && m.cards.length > 0 && (
                    <div className="w-[92%] space-y-1.5">
                      {m.cards.map((c, idx) => (
                        <div
                          key={`${m.id}-c-${idx}`}
                          className="flex items-center justify-between gap-2 rounded-lg border border-border bg-surface-subtle/50 px-3 py-2 text-xs"
                        >
                          <div className="min-w-0">
                            <div className="truncate font-semibold text-foreground">
                              {c.href ? (
                                <Link
                                  href={c.href}
                                  onClick={() => setOpen(false)}
                                  className="hover:text-primary hover:underline"
                                >
                                  {c.title}
                                </Link>
                              ) : (
                                c.title
                              )}
                            </div>
                            {c.subtitle && (
                              <div className="truncate text-[11px] text-muted-foreground">
                                {c.subtitle}
                              </div>
                            )}
                          </div>
                          <div className="shrink-0 text-right">
                            {c.amount_npr && (
                              <div className="font-mono text-[11px] font-bold text-foreground">
                                {c.amount_npr}
                              </div>
                            )}
                            {c.badge && (
                              <span
                                className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold ${badgeToneClass(
                                  c.badge_tone,
                                )}`}
                              >
                                {c.badge}
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {m.actions && m.actions.length > 0 && (
                    <div className="flex w-[92%] flex-wrap gap-1.5">
                      {m.actions.map((act, idx) => {
                        if (act.action_id === "open_link" && act.href) {
                          return (
                            <Link
                              key={`${m.id}-a-${idx}`}
                              href={act.href}
                              onClick={() => setOpen(false)}
                              className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2.5 py-1.5 text-[11px] font-semibold text-foreground hover:border-primary hover:text-primary"
                            >
                              <span>{act.label}</span>
                              <ArrowUpRight className="h-3 w-3" />
                            </Link>
                          );
                        }
                        if (!act.allowed_for_user) return null;
                        return (
                          <button
                            key={`${m.id}-a-${idx}`}
                            type="button"
                            disabled={actionMut.isPending}
                            onClick={() => actionMut.mutate(act)}
                            className="inline-flex items-center gap-1.5 rounded-md bg-primary px-2.5 py-1.5 text-[11px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-60"
                          >
                            <CheckCircle2 className="h-3 w-3" />
                            <span>{act.label}</span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              ))}

              {chatMut.isPending && (
                <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs text-muted-foreground">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
                  <span>
                    {displayLang === "ne"
                      ? "वास्तविक खाता र नीति जाँच गर्दैछु..."
                      : "Checking live ledger & policy records..."}
                  </span>
                </div>
              )}

              {actionMsg && (
                <div className="rounded border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-[11px] text-emerald-700 dark:text-emerald-300">
                  {actionMsg}
                </div>
              )}
              <div ref={endRef} />
            </div>

            {messages.length > 0 && (
              <div className="flex gap-1.5 overflow-x-auto border-t border-border bg-surface-subtle/40 px-3 py-2">
                {starterPrompts.map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => submitQuestion(p)}
                    className="shrink-0 rounded-full border border-border bg-card px-2.5 py-1 text-[10px] font-medium text-muted-foreground hover:border-primary hover:text-foreground"
                  >
                    {p}
                  </button>
                ))}
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitQuestion();
              }}
              className="flex items-center gap-2 border-t border-border p-3"
            >
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={
                  displayLang === "ne"
                    ? "सोध्नुहोस्: kasko kati baki xa / payment uthaunu paryo..."
                    : "Ask: Who owes what? / Why aren't messages going?"
                }
                className="flex-1 rounded-md border border-border bg-background px-3 py-2 text-xs outline-none focus:border-primary"
              />
              <button
                type="submit"
                disabled={chatMut.isPending || !input.trim()}
                aria-label="Send message to Copilot"
                className="inline-flex items-center gap-1 rounded-md bg-primary px-3 py-2 text-xs font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
              </button>
            </form>
          </aside>
        </div>
      )}
    </>
  );
}
