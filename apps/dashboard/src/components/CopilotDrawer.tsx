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
    <div className="space-y-0.5 text-[11px] leading-snug text-foreground/90">
      {text.split("\n").map((rawLine, idx) => {
        const line = rawLine.trimEnd();
        if (!line.trim()) {
          return <div key={idx} className="h-0.5" />;
        }
        if (line.startsWith("> ")) {
          return (
            <blockquote
              key={idx}
              className="rounded border-l-2 border-primary bg-surface-subtle px-2 py-1 text-[10.5px] italic text-foreground"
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
      {!open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-label="Open HisabPilot AI Copilot"
          className="fixed bottom-4 right-4 z-40 inline-flex items-center gap-1.5 rounded-full bg-primary px-3 py-1.5 text-[11px] font-semibold text-primary-foreground shadow-lg transition hover:opacity-95 focus:outline-none focus:ring-2 focus:ring-ring"
        >
          <Bot className="h-3.5 w-3.5" />
          <span>{appLocale === "ne" ? "AI सहायक" : "AI Copilot"}</span>
        </button>
      )}

      {open && (
        <aside
          className="fixed bottom-4 right-4 z-50 flex h-[375px] max-h-[68vh] w-[305px] max-w-[calc(100vw-1.5rem)] flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl"
          aria-label="HisabPilot Grounded Receivables Copilot"
        >
          <div className="flex items-center justify-between border-b border-border bg-surface-subtle/50 px-3 py-2">
            <div className="flex items-center gap-1.5">
              <div className="flex h-6 w-6 items-center justify-center rounded-md bg-primary/15 text-primary">
                <Sparkles className="h-3 w-3" />
              </div>
              <span className="text-xs font-bold text-foreground">HisabPilot AI</span>
              <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-500/15 px-1.5 py-0.5 text-[9px] font-medium text-emerald-700 dark:text-emerald-300">
                <ShieldCheck className="h-2.5 w-2.5" />
                Live DB
              </span>
            </div>
            <div className="flex items-center gap-1">
              <select
                aria-label="Copilot reply language"
                value={chatLang}
                onChange={(e) => setChatLang(e.target.value as "auto" | "en" | "ne")}
                className="rounded border border-border bg-background px-1 py-0.5 text-[10px] font-medium"
              >
                <option value="auto">Auto</option>
                <option value="ne">ने</option>
                <option value="en">EN</option>
              </select>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close Copilot"
                className="rounded p-0.5 text-muted-foreground hover:bg-surface-subtle hover:text-foreground"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

            <div className="flex-1 space-y-2 overflow-y-auto p-2.5">
              {messages.length === 0 && (
                <div className="space-y-2 rounded-lg border border-border bg-surface-subtle/50 p-2.5">
                  <div className="text-[11px] font-medium text-foreground">
                    {displayLang === "ne"
                      ? "नमस्ते! हिसाब, due वा म्यासेज स्थिति सोध्नुहोस्:"
                      : "Ask about dues, collections, or messages:"}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {starterPrompts.map((p) => (
                      <button
                        key={p}
                        type="button"
                        onClick={() => submitQuestion(p)}
                        className="rounded-full border border-border bg-card px-2 py-0.5 text-left text-[10px] font-medium text-foreground hover:border-primary hover:text-primary"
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
                  className={`flex flex-col gap-1 ${
                    m.role === "user" ? "items-end" : "items-start"
                  }`}
                >
                  <div
                    className={`max-w-[92%] rounded-lg px-2.5 py-1.5 ${
                      m.role === "user"
                        ? "bg-primary text-[11px] text-primary-foreground"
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
                    <div className="w-[92%] space-y-1">
                      {m.cards.slice(0, 4).map((c, idx) => (
                        <div
                          key={`${m.id}-c-${idx}`}
                          className="flex items-center justify-between gap-1.5 rounded border border-border bg-surface-subtle/50 px-2 py-1 text-[10.5px]"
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
                              <div className="truncate text-[10px] text-muted-foreground">
                                {c.subtitle}
                              </div>
                            )}
                          </div>
                          <div className="shrink-0 text-right">
                            {c.amount_npr && (
                              <div className="font-mono text-[10.5px] font-bold text-foreground">
                                {c.amount_npr}
                              </div>
                            )}
                            {c.badge && (
                              <span
                                className={`inline-block rounded-full px-1.5 py-0.5 text-[9px] font-semibold ${badgeToneClass(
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
                    <div className="flex w-[92%] flex-wrap gap-1">
                      {m.actions.map((act, idx) => {
                        if (act.action_id === "open_link" && act.href) {
                          return (
                            <Link
                              key={`${m.id}-a-${idx}`}
                              href={act.href}
                              onClick={() => setOpen(false)}
                              className="inline-flex items-center gap-1 rounded border border-border bg-card px-2 py-1 text-[10px] font-semibold text-foreground hover:border-primary hover:text-primary"
                            >
                              <span>{act.label}</span>
                              <ArrowUpRight className="h-2.5 w-2.5" />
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
                            className="inline-flex items-center gap-1 rounded bg-primary px-2 py-1 text-[10px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-60"
                          >
                            <CheckCircle2 className="h-2.5 w-2.5" />
                            <span>{act.label}</span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              ))}

              {chatMut.isPending && (
                <div className="inline-flex items-center gap-1.5 rounded border border-border bg-background px-2.5 py-1.5 text-[10.5px] text-muted-foreground">
                  <Loader2 className="h-3 w-3 animate-spin text-primary" />
                  <span>
                    {displayLang === "ne" ? "जाँच गर्दैछु..." : "Checking ledger..."}
                  </span>
                </div>
              )}

              {actionMsg && (
                <div className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-1.5 text-[10px] text-emerald-700 dark:text-emerald-300">
                  {actionMsg}
                </div>
              )}
              <div ref={endRef} />
            </div>

            {messages.length > 0 && (
              <div className="flex gap-1 overflow-x-auto border-t border-border bg-surface-subtle/40 px-2 py-1.5">
                {starterPrompts.map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => submitQuestion(p)}
                    className="shrink-0 rounded-full border border-border bg-card px-2 py-0.5 text-[9.5px] font-medium text-muted-foreground hover:border-primary hover:text-foreground"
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
              className="flex items-center gap-1.5 border-t border-border p-2"
            >
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={
                  displayLang === "ne"
                    ? "प्रश्न सोध्नुहोस्..."
                    : "Ask a question..."
                }
                className="flex-1 rounded border border-border bg-background px-2.5 py-1.5 text-[11px] outline-none focus:border-primary"
              />
              <button
                type="submit"
                disabled={chatMut.isPending || !input.trim()}
                aria-label="Send message to Copilot"
                className="inline-flex items-center rounded bg-primary px-2.5 py-1.5 text-[11px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                <Send className="h-3 w-3" />
              </button>
            </form>
        </aside>
      )}
    </>
  );
}
