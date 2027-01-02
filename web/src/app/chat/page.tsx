"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowUp,
  Bot,
  CheckCircle2,
  CircleAlert,
  History,
  LoaderCircle,
  MessageCircle,
  RefreshCw,
  RotateCcw,
  Search,
  Server,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  UserRound,
  Wrench,
} from "lucide-react";

import {
  MockBadge,
  PageHeader,
  StatusDot,
} from "@/components/demo/shared";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { OrderCard } from "@/components/chat/order-card";
import { PurchasePlanPanel } from "@/components/chat/purchase-plan-panel";
import { ProcurementSpecPanel } from "@/components/chat/procurement-spec-panel";
import { USER_STORAGE_KEY, useOrders } from "@/lib/orders";
import {
  ConversationHistoryPanel,
  type ConversationSummary,
} from "@/components/chat/conversation-history";
import { ReplyProgress } from "@/components/chat/reply-progress";
import {
  isToolStep,
  readChatStream,
  type ReplyPhase,
  type ToolStep,
} from "@/lib/chat-stream";
import {
  isProcurementSpec,
  type ProcurementSpec,
} from "@/lib/procurement-spec";
import {
  isPurchasePlan,
  type PlanSpecChanges,
  type PlanStateResponse,
  type PurchasePlan,
} from "@/lib/plan";
import { cn } from "@/lib/utils";

const STORAGE_KEY = "mall-agent.chat.v1";
const CONVERSATION_ID_PATTERN = /^[A-Za-z0-9_-]{8,64}$/;

type HealthStatus = "checking" | "online" | "unconfigured" | "offline";

interface AgentHealth {
  status: string;
  model: string;
  base_url: string;
  wire_api?: string;
  mall_transport?: "http" | "mcp";
  configured: boolean;
  sdk: string;
  session_store?: string;
}

interface UiMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolsUsed?: string[];
  steps?: ToolStep[];
}

interface ConversationListResponse {
  conversations: ConversationSummary[];
}

interface ConversationDetailResponse {
  conversation_id: string;
  title: string;
  messages: Array<Omit<UiMessage, "id">>;
  spec?: ProcurementSpec | null;
  plan?: PurchasePlan | null;
}

interface StoredChat {
  conversationId: string | null;
  messages: UiMessage[];
  spec?: ProcurementSpec | null;
  plan?: PurchasePlan | null;
}

const suggestions = [
  "预算 1 万元内，主要开发和玩游戏，优先性能",
  "想要轻薄通勤本，预算 8000 元以内",
  "帮我比较 9000 元左右的笔记本和库存",
  "有没有适合学生、6000 元左右的电脑？",
];

const mockTools = [
  { name: "prepare_order", detail: "核对商品与数量，生成下单确认卡" },
  { name: "search_products", detail: "按已保存 SPEC 过滤并排序 Mock 商品" },
  { name: "get_product_detail", detail: "读取商品卖点、重量与完整参数" },
  { name: "get_product_inventory", detail: "核对指定 SKU 的当前模拟库存" },
];

function nextId() {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

async function readErrorDetail(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: unknown };
    if (typeof payload.detail === "string" && payload.detail) {
      return payload.detail;
    }
  } catch {
    // Fall back to the status code when the upstream body is not JSON.
  }
  return `请求失败（HTTP ${response.status}）`;
}

function renderInline(text: string) {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
    .filter(Boolean)
    .map((part, index) => {
      if (part.startsWith("**") && part.endsWith("**")) {
        return (
          <strong key={index} className="font-semibold text-[var(--ink)]">
            {part.slice(2, -2)}
          </strong>
        );
      }
      if (part.startsWith("`") && part.endsWith("`")) {
        return (
          <code
            key={index}
            className="rounded bg-[#f1efe8] px-1 py-0.5 font-mono text-[0.92em] text-[#49445f]"
          >
            {part.slice(1, -1)}
          </code>
        );
      }
      return <Fragment key={index}>{part}</Fragment>;
    });
}

function RichText({ content }: { content: string }) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  return (
    <div className="space-y-1.5">
      {lines.map((line, index) => {
        if (!line.trim()) {
          return <div key={index} className="h-1" aria-hidden="true" />;
        }

        const heading = line.match(/^#{1,6}\s+(.+)$/);
        if (heading) {
          return (
            <p key={index} className="font-semibold text-[var(--ink)]">
              {renderInline(heading[1])}
            </p>
          );
        }

        const bullet = line.match(/^\s*[-*•]\s+(.+)$/);
        if (bullet) {
          return (
            <div key={index} className="flex gap-2">
              <span className="mt-[0.62em] size-1.5 shrink-0 rounded-full bg-[var(--violet)]" />
              <span>{renderInline(bullet[1])}</span>
            </div>
          );
        }

        const numbered = line.match(/^\s*(\d+)[.、)]\s+(.+)$/);
        if (numbered) {
          return (
            <div key={index} className="flex gap-2">
              <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded bg-[var(--violet-wash)] text-[10px] font-semibold text-[var(--violet-strong)] data-number">
                {numbered[1]}
              </span>
              <span>{renderInline(numbered[2])}</span>
            </div>
          );
        }

        return <p key={index}>{renderInline(line)}</p>;
      })}
    </div>
  );
}

function AssistantAvatar() {
  return (
    <span className="relative mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-[var(--violet)] text-white shadow-sm">
      <Sparkles className="size-3.5" />
      <span className="absolute -bottom-0.5 -right-0.5 size-2 rounded-full border-2 border-[var(--surface)] bg-[#67b39a]" />
    </span>
  );
}

function MessageItem({ message, streaming, active, store, phase }: {
  message: UiMessage;
  streaming: boolean;
  active: boolean;
  store: ReturnType<typeof useOrders>;
  phase?: ReplyPhase | null;
}) {
  if (message.role === "user") {
    return (
      <div className="reveal flex justify-end gap-2.5">
        <div className="max-w-[84%] whitespace-pre-wrap rounded-[15px_15px_5px_15px] bg-[var(--ink)] px-3.5 py-2.5 text-[12.5px] leading-6 text-white shadow-sm">
          {message.content}
        </div>
        <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full border border-[var(--line)] bg-white text-[var(--muted-foreground)]">
          <UserRound className="size-3.5" />
        </span>
      </div>
    );
  }

  const preview = message.steps?.filter((step) => step.tool === "prepare_order").at(-1)?.order_preview;
  return (
    <div className="reveal flex items-start gap-2.5">
      <AssistantAvatar />
      <div className="min-w-0 max-w-[88%]">
        <div className="rounded-[15px_15px_15px_5px] border border-[var(--line)] bg-white px-3.5 py-2.5 text-[12.5px] leading-6 text-[#44434b] shadow-[0_2px_10px_rgba(37,35,48,0.025)]">
          <ReplyProgress
            steps={message.steps}
            streaming={streaming}
            hasText={!!message.content}
            phase={phase}
          />
          {message.content && <RichText content={message.content} />}
          {!streaming && preview && <OrderCard preview={preview} active={active} store={store} />}
        </div>
        {message.toolsUsed && message.toolsUsed.length > 0 && (
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 px-1">
            <span className="inline-flex items-center gap-1 text-[9.5px] text-[var(--faint)]">
              <Wrench className="size-3" />
              本轮调用
            </span>
            {message.toolsUsed.map((tool) => (
              <code
                key={tool}
                className="rounded-md border border-[var(--line)] bg-[#f5f3ed] px-1.5 py-0.5 font-mono text-[9px] text-[#5e5a69]"
              >
                {tool}
              </code>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function EmptyConversation({
  onSuggestion,
  disabled,
}: {
  onSuggestion: (prompt: string) => void;
  disabled: boolean;
}) {
  return (
    <div className="surface-grid flex min-h-full items-center justify-center rounded-xl px-2 py-8">
      <div className="mx-auto max-w-[740px] text-center">
        <div className="relative mx-auto flex size-14 items-center justify-center rounded-2xl border border-[#d7d1f2] bg-white text-[var(--violet)] shadow-[0_12px_30px_rgba(74,62,180,0.1)]">
          <MessageCircle className="size-6" strokeWidth={1.8} />
          <span className="absolute -right-1 -top-1 flex size-5 items-center justify-center rounded-full border-2 border-[var(--surface)] bg-[#eaf5ef] text-[var(--success)]">
            <Sparkles className="size-2.5" />
          </span>
        </div>
        <Badge variant="violet" className="mt-4">
          OpenAI Agents SDK · 多轮对话
        </Badge>
        <h2 className="mt-3 text-[24px] font-semibold tracking-[-0.035em] text-[var(--ink)] sm:text-[28px]">
          告诉我你想买什么
        </h2>
        <p className="mx-auto mt-2 max-w-[560px] text-[12px] leading-5 text-[var(--muted-foreground)]">
          我会先了解预算、用途和关键偏好，再通过本地
          <code className="mx-1 rounded bg-[#efede7] px-1.5 py-0.5 font-mono text-[10.5px]">
            mall-service
          </code>
          查询商品与库存，并在后续轮次记住你的要求。
        </p>

        <div className="mt-6 grid gap-2 text-left sm:grid-cols-2">
          {suggestions.map((prompt) => (
            <button
              key={prompt}
              type="button"
              onClick={() => onSuggestion(prompt)}
              disabled={disabled}
              className="group flex items-center gap-3 rounded-xl border border-[var(--line)] bg-white/90 px-3.5 py-3 text-left text-[11.5px] leading-5 text-[#4c4b55] shadow-[0_2px_8px_rgba(37,35,48,0.025)] transition-all hover:-translate-y-0.5 hover:border-[#c8c0ee] hover:text-[var(--ink)] hover:shadow-[0_8px_20px_rgba(58,47,128,0.07)] disabled:pointer-events-none disabled:opacity-55"
            >
              <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-[var(--violet-wash)] text-[var(--violet-strong)] transition-colors group-hover:bg-[var(--violet-wash-strong)]">
                <Search className="size-3.5" />
              </span>
              <span className="flex-1">{prompt}</span>
            </button>
          ))}
        </div>

        <div className="mx-auto mt-5 flex max-w-[590px] items-start gap-2 rounded-lg border border-[#dceadf] bg-[var(--success-bg)] px-3 py-2 text-left text-[10px] leading-4 text-[#3b6759]">
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
          <span>
            每轮消息先提取并保存采购 SPEC 快照，再按 SPEC 检索推荐；SQLiteSession
            延续多轮上下文，商品与库存均为教学用 Mock 数据。
          </span>
        </div>
      </div>
    </div>
  );
}

export default function ChatPage() {
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [spec, setSpec] = useState<ProcurementSpec | null>(null);
  const [plan, setPlan] = useState<PurchasePlan | null>(null);
  const [replyPhase, setReplyPhase] = useState<ReplyPhase | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [streamingReply, setStreamingReply] = useState<UiMessage | null>(null);
  const activeRequest = useRef<AbortController | null>(null);
  const visibleMessages = streamingReply ? [...messages, streamingReply] : messages;
  const [error, setError] = useState<string | null>(null);
  const [hydrated, setHydrated] = useState(false);
  const [health, setHealth] = useState<AgentHealth | null>(null);
  const [healthStatus, setHealthStatus] = useState<HealthStatus>("checking");
  const [userId, setUserId] = useState<string | null>(null);
  const store = useOrders(userId, conversationId);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [switchingId, setSwitchingId] = useState<string | null>(null);
  const [currentTitle, setCurrentTitle] = useState<string | null>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const specLookupRef = useRef<Set<string>>(new Set());

  const refreshHealth = useCallback(async () => {
    setHealthStatus("checking");
    try {
      const response = await fetch("/api/agent/health", { cache: "no-store" });
      if (!response.ok) throw new Error("health check failed");
      const payload = (await response.json()) as AgentHealth;
      setHealth(payload);
      setHealthStatus(payload.configured ? "online" : "unconfigured");
    } catch {
      setHealth(null);
      setHealthStatus("offline");
    }
  }, []);

  useEffect(() => {
    void refreshHealth();
  }, [refreshHealth]);

  useEffect(() => () => activeRequest.current?.abort(), []);

  useEffect(() => {
    try {
      let stored = window.localStorage.getItem(USER_STORAGE_KEY);
      if (!stored || !CONVERSATION_ID_PATTERN.test(stored)) {
        stored = nextId();
        window.localStorage.setItem(USER_STORAGE_KEY, stored);
      }
      setUserId(stored);
    } catch {
      setUserId(nextId());
    }
  }, []);

  const refreshConversations = useCallback(
    async (targetUserId?: string, silent = false) => {
      const resolvedUserId = targetUserId ?? userId;
      if (!resolvedUserId) return;
      if (!silent) setHistoryLoading(true);
      try {
        const response = await fetch("/api/agent/conversations", {
          headers: { "x-user-id": resolvedUserId },
          cache: "no-store",
        });
        if (!response.ok) throw new Error(await readErrorDetail(response));
        const payload = (await response.json()) as Partial<ConversationListResponse>;
        if (!Array.isArray(payload.conversations)) {
          throw new Error("历史会话返回的数据格式不正确");
        }
        setConversations(payload.conversations);
        setHistoryError(null);
      } catch (cause) {
        setHistoryError(
          cause instanceof Error ? cause.message : "加载历史会话失败",
        );
      } finally {
        if (!silent) setHistoryLoading(false);
      }
    },
    [userId],
  );

  useEffect(() => {
    if (userId) void refreshConversations(userId);
  }, [refreshConversations, userId]);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const stored = JSON.parse(raw) as Partial<StoredChat>;
        if (
          typeof stored.conversationId === "string" &&
          CONVERSATION_ID_PATTERN.test(stored.conversationId)
        ) {
          setConversationId(stored.conversationId);
        }
        if (Array.isArray(stored.messages)) {
          const restored = stored.messages
            .filter(
              (message): message is UiMessage =>
                Boolean(message) &&
                typeof message.id === "string" &&
                (message.role === "user" || message.role === "assistant") &&
                typeof message.content === "string",
            )
            .map((message) => ({
              ...message,
              steps: Array.isArray(message.steps) ? message.steps.filter(isToolStep) : undefined,
              toolsUsed: Array.isArray(message.toolsUsed)
                ? message.toolsUsed.filter(
                    (tool): tool is string => typeof tool === "string",
                  )
                : undefined,
            }));
          if (restored.length > 0) setMessages(restored);
        }
        if (isProcurementSpec(stored.spec)) {
          setSpec(stored.spec);
        }
        if (isPurchasePlan(stored.plan)) {
          setPlan(stored.plan);
        }
      }
    } catch {
      window.localStorage.removeItem(STORAGE_KEY);
    } finally {
      setHydrated(true);
    }
  }, []);

  useEffect(() => {
    if (!hydrated || sending) return;
    if (!conversationId && messages.length === 0) {
      window.localStorage.removeItem(STORAGE_KEY);
      return;
    }
    const state: StoredChat = { conversationId, messages, spec, plan };
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  }, [conversationId, hydrated, messages, plan, sending, spec]);

  useEffect(() => {
    if (!hydrated || !userId || !conversationId || spec || sending) return;
    if (specLookupRef.current.has(conversationId)) return;
    specLookupRef.current.add(conversationId);
    let cancelled = false;
    void (async () => {
      try {
        const response = await fetch(
          `/api/agent/conversations/${encodeURIComponent(conversationId)}`,
          { headers: { "x-user-id": userId }, cache: "no-store" },
        );
        if (!response.ok) return;
        const payload = (await response.json()) as Partial<ConversationDetailResponse>;
        if (!cancelled && isProcurementSpec(payload.spec)) setSpec(payload.spec);
        if (!cancelled && isPurchasePlan(payload.plan)) setPlan(payload.plan);
      } catch {
        // The chat can still continue; the next turn will emit a fresh SPEC snapshot.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [conversationId, hydrated, sending, spec, userId]);

  useEffect(() => {
    if (!conversationId) {
      setCurrentTitle(null);
      return;
    }
    const current = conversations.find(
      (item) => item.conversation_id === conversationId,
    );
    if (current) setCurrentTitle(current.title);
  }, [conversationId, conversations]);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 132)}px`;
  }, [draft]);

  useEffect(() => {
    if (!scrollerRef.current || (messages.length === 0 && !sending)) return;
    const frame = window.requestAnimationFrame(() => {
      const scroller = scrollerRef.current;
      if (!scroller) return;
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      scroller.scrollTo({
        top: scroller.scrollHeight,
        behavior: reduced || sending ? "auto" : "smooth",
      });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [messages, sending, streamingReply]);

  const newConversation = () => {
    if (sending) return;
    setConversationId(null);
    setCurrentTitle(null);
    setSpec(null);
    setPlan(null);
    setReplyPhase(null);
    setMessages([]);
    setDraft("");
    setError(null);
    setHistoryOpen(false);
    window.localStorage.removeItem(STORAGE_KEY);
    textareaRef.current?.focus();
  };

  const sendMessage = async (preset?: string) => {
    const text = (preset ?? draft).trim();
    if (!text || sending || switchingId || activeRequest.current) return;
    if (!userId) {
      setError("正在初始化本机用户标识，请稍后重试。");
      return;
    }

    if (healthStatus === "unconfigured" || (health && !health.configured)) {
      setError("尚未配置 OPENAI_API_KEY，请填写 agent-service/.env 后重启服务。");
      return;
    }
    if (healthStatus === "offline") {
      setError("无法连接 agent-service，请先启动服务并重新检测。");
      return;
    }

    const userMessage: UiMessage = {
      id: nextId(),
      role: "user",
      content: text,
    };
    const replyId = nextId();
    const controller = new AbortController();
    activeRequest.current = controller;
    setDraft("");
    setError(null);
    setSending(true);
    setStreamingReply({ id: replyId, role: "assistant", content: "" });
    setReplyPhase("extracting_spec");
    setMessages((current) => [...current, userMessage]);

    try {
      const response = await fetch("/api/agent/chat", {
        method: "POST",
        signal: controller.signal,
        headers: {
          accept: "text/event-stream",
          "content-type": "application/json",
          "x-user-id": userId,
        },
        body: JSON.stringify({
          message: text,
          ...(conversationId ? { conversation_id: conversationId } : {}),
        }),
      });
      if (!response.ok) {
        throw new Error(await readErrorDetail(response));
      }

      const payload = await readChatStream(response, (content, steps, nextSpec, nextPhase, nextPlan) => {
        setStreamingReply({ id: replyId, role: "assistant", content, steps });
        setReplyPhase(nextPhase);
        if (nextSpec) {
          setSpec(nextSpec);
          setConversationId((current) => current ?? nextSpec.conversation_id);
        }
        if (nextPlan) setPlan(nextPlan);
      });

      setConversationId(payload.conversation_id);
      setCurrentTitle(payload.title);
      if (payload.spec) setSpec(payload.spec);
      if (payload.plan) setPlan(payload.plan);
      setMessages((current) => [
        ...current,
        {
          id: replyId,
          role: "assistant",
          content: payload.output,
          steps: payload.steps,
          toolsUsed: payload.tools_used,
        },
      ]);
      void refreshConversations(userId, true);
    } catch (cause) {
      if (controller.signal.aborted) return;
      setMessages((current) =>
        current.filter((message) => message.id !== userMessage.id),
      );
      setDraft(text);
      setError(cause instanceof TypeError || cause instanceof SyntaxError
        ? "回复传输异常，请重新发送"
        : cause instanceof Error ? cause.message : "发送失败，请稍后重试");
    } finally {
      activeRequest.current = null;
      setStreamingReply(null);
      setReplyPhase(null);
      setSending(false);
    }
  };

  const selectConversation = async (conversation: ConversationSummary) => {
    if (!userId || sending || switchingId) return;
    setHistoryOpen(false);
    if (conversation.conversation_id === conversationId) return;

    setSwitchingId(conversation.conversation_id);
    specLookupRef.current.add(conversation.conversation_id);
    setError(null);
    try {
      const response = await fetch(
        `/api/agent/conversations/${encodeURIComponent(conversation.conversation_id)}`,
        {
          headers: { "x-user-id": userId },
          cache: "no-store",
        },
      );
      if (!response.ok) throw new Error(await readErrorDetail(response));
      const payload = (await response.json()) as Partial<ConversationDetailResponse>;
      if (!Array.isArray(payload.messages)) {
        throw new Error("会话内容格式不正确");
      }

      setConversationId(conversation.conversation_id);
      setCurrentTitle(payload.title ?? conversation.title);
      setSpec(isProcurementSpec(payload.spec) ? payload.spec : null);
      setPlan(isPurchasePlan(payload.plan) ? payload.plan : null);
      setReplyPhase(null);
      setMessages(
        payload.messages.map((message) => ({
          id: nextId(),
          role: message.role,
          content: message.content,
          steps: message.steps,
        })),
      );
      setDraft("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "切换会话失败");
      void refreshConversations(userId, true);
    } finally {
      setSwitchingId(null);
    }
  };

  const renameConversation = async (targetId: string, title: string) => {
    if (!userId) throw new Error("用户标识尚未初始化");
    const response = await fetch(
      `/api/agent/conversations/${encodeURIComponent(targetId)}`,
      {
        method: "PATCH",
        headers: {
          "content-type": "application/json",
          "x-user-id": userId,
        },
        body: JSON.stringify({ title }),
      },
    );
    if (!response.ok) throw new Error(await readErrorDetail(response));
    const updated = (await response.json()) as ConversationSummary;
    setConversations((current) =>
      current
        .map((item) =>
          item.conversation_id === targetId ? updated : item,
        )
        .sort((left, right) => right.updated_at.localeCompare(left.updated_at)),
    );
    if (targetId === conversationId) setCurrentTitle(updated.title);
  };

  const deleteConversation = async (targetId: string) => {
    if (!userId) throw new Error("用户标识尚未初始化");
    if (sending) throw new Error("正在生成回复，请稍后再删除会话");
    const response = await fetch(
      `/api/agent/conversations/${encodeURIComponent(targetId)}`,
      {
        method: "DELETE",
        headers: { "x-user-id": userId },
      },
    );
    if (!response.ok) throw new Error(await readErrorDetail(response));
    setConversations((current) =>
      current.filter((item) => item.conversation_id !== targetId),
    );
    if (targetId === conversationId) {
      setConversationId(null);
      setCurrentTitle(null);
      setSpec(null);
      setPlan(null);
      setReplyPhase(null);
      setMessages([]);
      setDraft("");
      setError(null);
      window.localStorage.removeItem(STORAGE_KEY);
    }
  };

  const updatePlanRequirements = async (changes: PlanSpecChanges) => {
    if (!userId || !plan || !spec) throw new Error("采购计划尚未准备好");
    const response = await fetch(`/api/agent/plans/${encodeURIComponent(plan.plan_id)}`, {
      method: "PATCH",
      headers: {
        "content-type": "application/json",
        "x-user-id": userId,
      },
      body: JSON.stringify({
        base_plan_version: plan.version,
        base_spec_version: spec.version,
        changes,
      }),
    });
    if (!response.ok) throw new Error(await readErrorDetail(response));
    const payload = (await response.json()) as PlanStateResponse;
    if (!isPurchasePlan(payload.plan) || !isProcurementSpec(payload.spec)) {
      throw new Error("采购计划返回格式不正确");
    }
    setPlan(payload.plan);
    setSpec(payload.spec);
  };

  const statusBadge =
    healthStatus === "online" ? (
      <Badge variant="success">
        <StatusDot tone="success" pulse />
        模型已连接
      </Badge>
    ) : healthStatus === "unconfigured" ? (
      <Badge variant="warning">
        <StatusDot tone="warning" />
        待配置 Key
      </Badge>
    ) : healthStatus === "offline" ? (
      <Badge variant="danger">
        <StatusDot tone="danger" />
        服务未连接
      </Badge>
    ) : (
      <Badge>
        <StatusDot tone="neutral" pulse />
        检测中
      </Badge>
    );

  const sidebarTone =
    healthStatus === "online"
      ? "success"
      : healthStatus === "checking"
        ? "neutral"
        : healthStatus === "unconfigured"
          ? "warning"
          : "danger";
  const sidebarLabel =
    healthStatus === "online"
      ? "运行中"
      : healthStatus === "checking"
        ? "检测中"
        : healthStatus === "unconfigured"
          ? "待配置"
          : "未连接";

  return (
    <div className="flex h-[calc(100dvh-3.5rem)] min-h-[624px] flex-col overflow-hidden lg:h-dvh lg:min-h-[680px]">
      <PageHeader
        section="实时导购"
        title="多轮购物顾问"
        description="每轮先提取并保存采购 SPEC，再由 OpenAI Agents SDK 按 SPEC 编排工具与推荐"
        status={statusBadge}
        actions={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="lg:hidden"
              onClick={() => setHistoryOpen(true)}
            >
              <History className="size-3.5" />
              历史
              {conversations.length > 0 && (
                <span className="rounded-full bg-[#eae6dd] px-1.5 text-[9px] text-[var(--muted-foreground)] data-number">
                  {conversations.length}
                </span>
              )}
            </Button>
            <span className="hidden sm:inline-flex">
              <MockBadge compact />
            </span>
            <Link href="/orders" aria-label="我的订单" className={buttonVariants({ variant: "outline", size: "sm" })}>
              <ShoppingBag /><span className="hidden sm:inline">我的订单</span>
            </Link>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={newConversation}
              disabled={sending || (!conversationId && messages.length === 0)}
            >
              <RotateCcw className="size-3.5" />
              新对话
            </Button>
          </>
        }
      />

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside className="hidden w-[256px] shrink-0 border-r border-[var(--line)] lg:block">
          <ConversationHistoryPanel
            conversations={conversations}
            activeId={conversationId}
            loading={historyLoading}
            switchingId={switchingId}
            error={historyError}
            userId={userId}
            onNew={newConversation}
            onRetry={() => {
              if (userId) void refreshConversations(userId);
            }}
            onDismissError={() => setHistoryError(null)}
            onSelect={selectConversation}
            onRename={renameConversation}
            onDelete={deleteConversation}
          />
        </aside>

        <section className="flex min-h-0 min-w-0 flex-1 flex-col bg-[var(--surface)]">
          {messages.length > 0 && (
            <div className="flex h-10 shrink-0 items-center justify-between border-b border-[var(--line)] bg-[rgba(250,249,245,0.92)] px-4 text-[10px] text-[var(--muted-foreground)] sm:px-6">
              <span className="flex min-w-0 items-center gap-1.5">
                <MessageCircle className="size-3.5 shrink-0 text-[var(--violet)]" />
                <span className="max-w-[260px] truncate font-medium text-[var(--ink)] sm:max-w-[420px]">
                  {currentTitle ?? "当前会话"}
                </span>
                <span className="hidden shrink-0 sm:inline">· 多轮上下文已启用</span>
              </span>
              <code
                className="rounded bg-[#efede7] px-1.5 py-0.5 font-mono text-[9.5px] text-[#777280]"
                title={conversationId ?? undefined}
              >
                {conversationId ? `#${conversationId.slice(0, 8)}` : "新会话"}
              </code>
            </div>
          )}

          <div
            ref={scrollerRef}
            className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6"
            role="log"
            aria-live="polite"
            aria-label="导购对话记录"
          >
            {messages.length === 0 && !sending ? (
              <EmptyConversation
                onSuggestion={(prompt) => void sendMessage(prompt)}
                disabled={sending}
              />
            ) : (
              <div className="mx-auto flex max-w-[820px] flex-col gap-5">
                {visibleMessages.map((message) => (
                  <MessageItem
                    key={message.id}
                    message={message}
                    streaming={message.id === streamingReply?.id}
                    active={message === visibleMessages.at(-1)}
                    store={store}
                    phase={message.id === streamingReply?.id ? replyPhase : null}
                  />
                ))}
              </div>
            )}
          </div>

          <div className="border-t border-[var(--line)] bg-[rgba(252,251,247,0.97)] px-4 pb-3 pt-3 sm:px-6">
            <div className="mx-auto max-w-[820px]">
              {healthStatus === "unconfigured" && (
                <div className="mb-2 flex items-start gap-2 rounded-lg border border-[var(--warning-line)] bg-[var(--warning-bg)] px-3 py-2 text-[10.5px] leading-4 text-[var(--warning)]">
                  <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
                  <span>
                    服务已启动，但尚未配置模型密钥。请在
                    <code className="mx-1 rounded bg-white/65 px-1 py-0.5 font-mono text-[9.5px]">
                      agent-service/.env
                    </code>
                    中设置
                    <code className="mx-1 rounded bg-white/65 px-1 py-0.5 font-mono text-[9.5px]">
                      OPENAI_API_KEY
                    </code>
                    ，然后重启服务并点击重新检测。
                  </span>
                </div>
              )}
              {healthStatus === "offline" && (
                <div className="mb-2 flex items-center gap-2 rounded-lg border border-[var(--danger-line)] bg-[var(--danger-bg)] px-3 py-2 text-[10.5px] text-[var(--danger)]">
                  <CircleAlert className="size-3.5 shrink-0" />
                  <span className="flex-1">无法连接 agent-service，请确认服务已经启动。</span>
                  <button
                    type="button"
                    onClick={() => void refreshHealth()}
                    className="font-medium underline underline-offset-2"
                  >
                    重新检测
                  </button>
                </div>
              )}
              {error && (
                <div
                  role="alert"
                  className="mb-2 flex items-start gap-2 rounded-lg border border-[var(--danger-line)] bg-[var(--danger-bg)] px-3 py-2 text-[10.5px] leading-4 text-[var(--danger)]"
                >
                  <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
                  <span className="flex-1">{error}</span>
                  <button
                    type="button"
                    onClick={() => setError(null)}
                    className="shrink-0 font-medium underline underline-offset-2"
                  >
                    关闭
                  </button>
                </div>
              )}

              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  void sendMessage();
                }}
                className="flex items-end gap-2 rounded-xl border border-[var(--line-strong)] bg-white p-1.5 pl-3 shadow-[0_4px_16px_rgba(36,34,47,0.04)] transition-[border,box-shadow] focus-within:border-[#bbb4e8] focus-within:shadow-[0_5px_20px_rgba(72,56,162,0.08)]"
              >
                <textarea
                  ref={textareaRef}
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (
                      event.key === "Enter" &&
                      !event.shiftKey &&
                      !event.nativeEvent.isComposing
                    ) {
                      event.preventDefault();
                      void sendMessage();
                    }
                  }}
                  rows={1}
                  maxLength={4000}
                  disabled={sending}
                  aria-label="输入导购消息"
                  placeholder={
                    healthStatus === "unconfigured"
                      ? "配置 OPENAI_API_KEY 后即可开始对话…"
                      : "描述需求，或输入「帮我下单极光 Studio 16」…"
                  }
                  className="min-h-9 flex-1 resize-none bg-transparent py-1.5 text-[12px] leading-6 text-[var(--ink)] outline-none placeholder:text-[var(--faint)] disabled:opacity-60"
                />
                <Button
                  type="submit"
                  variant="accent"
                  size="icon"
                  className="size-9 shrink-0 rounded-lg"
                  disabled={
                    !draft.trim() || sending || healthStatus === "unconfigured"
                  }
                  aria-label="发送消息"
                >
                  {sending ? (
                    <LoaderCircle className="size-4 animate-spin" />
                  ) : (
                    <ArrowUp className="size-4" />
                  )}
                </Button>
              </form>
              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 px-1 text-[9px] text-[var(--faint)]">
                <span className="flex items-center gap-1.5">
                  <ShieldCheck className="size-3" />
                  Enter 发送 · Shift + Enter 换行 · 本页面不会执行真实下单或支付
                </span>
                <span>{draft.length > 0 ? `${draft.length} / 4000` : " "}</span>
              </div>
            </div>
          </div>
        </section>

        <aside className="hidden min-h-0 w-[304px] shrink-0 overflow-y-auto border-l border-[var(--line)] bg-[#f4f2ec] p-4 xl:block">
          <div className="space-y-3">
            <PurchasePlanPanel
              plan={plan}
              spec={spec}
              extracting={sending && (replyPhase === "extracting_spec" || replyPhase === "planning")}
              onUpdate={updatePlanRequirements}
            />
            <ProcurementSpecPanel
              spec={spec}
              extracting={sending && replyPhase === "extracting_spec"}
            />

            <section className="panel p-3.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-[11px] font-semibold text-[var(--ink)]">
                  <Server className="size-3.5 text-[var(--violet)]" />
                  Agent 运行状态
                </div>
                <Badge
                  variant={
                    sidebarTone === "success"
                      ? "success"
                      : sidebarTone === "warning"
                        ? "warning"
                        : sidebarTone === "danger"
                          ? "danger"
                          : "default"
                  }
                >
                  <StatusDot
                    tone={sidebarTone}
                    pulse={healthStatus === "online"}
                  />
                  {sidebarLabel}
                </Badge>
              </div>

              <dl className="mt-3 space-y-0 text-[10.5px]">
                <div className="flex items-center justify-between gap-3 border-b border-[var(--line)] py-2">
                  <dt className="text-[var(--muted-foreground)]">模型</dt>
                  <dd className="truncate font-mono text-[10px] text-[var(--ink)]">
                    {health?.model ?? "—"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3 border-b border-[var(--line)] py-2">
                  <dt className="text-[var(--muted-foreground)]">Base URL</dt>
                  <dd
                    className="max-w-[175px] truncate font-mono text-[9.5px] text-[var(--ink)]"
                    title={health?.base_url}
                  >
                    {health?.base_url ?? "—"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3 border-b border-[var(--line)] py-2">
                  <dt className="text-[var(--muted-foreground)]">SDK</dt>
                  <dd className="font-mono text-[10px] text-[var(--ink)]">
                    {health?.sdk ?? "openai-agents"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3 border-b border-[var(--line)] py-2">
                  <dt className="text-[var(--muted-foreground)]">API 协议</dt>
                  <dd className="font-mono text-[10px] text-[var(--ink)]">
                    {health?.wire_api === "responses"
                      ? "responses"
                      : health?.wire_api === "chat_completions"
                        ? "chat_completions"
                        : "—"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3 py-2">
                  <dt className="text-[var(--muted-foreground)]">会话存储</dt>
                  <dd className="font-mono text-[10px] text-[var(--ink)]">
                    {health?.session_store ?? "sqlite"}
                  </dd>
                </div>
              </dl>

              <Button
                type="button"
                variant="outline"
                size="sm"
                className="mt-2 w-full"
                onClick={() => void refreshHealth()}
                disabled={healthStatus === "checking"}
              >
                <RefreshCw
                  className={cn(
                    "size-3.5",
                    healthStatus === "checking" && "animate-spin",
                  )}
                />
                重新检测
              </Button>
            </section>

            <section className="panel p-3.5">
              <div className="flex items-center gap-2 text-[11px] font-semibold text-[var(--ink)]">
                <Wrench className="size-3.5 text-[var(--blue)]" />
                可用业务工具
              </div>
              <div className="mt-2.5 space-y-2">
                {mockTools.map((tool) => (
                  <div
                    key={tool.name}
                    className="rounded-lg border border-[var(--line)] bg-[#faf9f5] p-2"
                  >
                    <code className="block font-mono text-[9.5px] font-medium text-[#4c4961]">
                      {tool.name}
                    </code>
                    <p className="mt-1 text-[9.5px] leading-4 text-[var(--muted-foreground)]">
                      {tool.detail}
                    </p>
                  </div>
                ))}
              </div>
              <p className="mt-3 flex items-start gap-1.5 text-[9.5px] leading-4 text-[var(--faint)]">
                <CheckCircle2 className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />
                工具通过 {health?.mall_transport === "mcp" ? "MCP" : "HTTP"} 调用 mall-service，返回教学 Mock 数据。
              </p>
            </section>

            <div className="flex items-center gap-2 rounded-xl border border-[var(--line)] bg-white/60 px-3 py-2.5 text-[9.5px] text-[var(--muted-foreground)]">
              <Bot className="size-3.5 shrink-0 text-[var(--violet)]" />
              <span>
                页面只负责对话展示；模型、base_url、轮次与存储路径都由
                <code className="mx-1 font-mono text-[9px]">config.yaml</code>
                提供。
              </span>
            </div>
          </div>
        </aside>
      </div>

      {historyOpen && (
        <div
          className="fixed inset-0 z-[70] lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="历史会话"
        >
          <button
            type="button"
            aria-label="关闭历史会话"
            onClick={() => setHistoryOpen(false)}
            className="absolute inset-0 bg-[rgba(24,24,35,0.34)] backdrop-blur-[2px]"
          />
          <aside className="absolute inset-y-0 left-0 w-[min(88vw,320px)] overflow-hidden border-r border-[var(--line)] bg-[#f7f5ef] shadow-[18px_0_50px_rgba(24,24,35,0.18)]">
            <ConversationHistoryPanel
              conversations={conversations}
              activeId={conversationId}
              loading={historyLoading}
              switchingId={switchingId}
              error={historyError}
              userId={userId}
              showClose
              onClose={() => setHistoryOpen(false)}
              onNew={newConversation}
              onRetry={() => {
                if (userId) void refreshConversations(userId);
              }}
              onDismissError={() => setHistoryError(null)}
              onSelect={selectConversation}
              onRename={renameConversation}
              onDelete={deleteConversation}
            />
          </aside>
        </div>
      )}
    </div>
  );
}
