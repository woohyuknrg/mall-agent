"use client";

import { useState } from "react";
import {
  Check,
  History,
  LoaderCircle,
  MessageSquareText,
  Pencil,
  Plus,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface ConversationSummary {
  conversation_id: string;
  title: string;
  preview: string;
  created_at: string;
  updated_at: string;
}

interface ConversationHistoryPanelProps {
  conversations: ConversationSummary[];
  activeId: string | null;
  loading: boolean;
  switchingId: string | null;
  error: string | null;
  userId: string | null;
  showClose?: boolean;
  onClose?: () => void;
  onNew: () => void;
  onRetry: () => void;
  onDismissError: () => void;
  onSelect: (conversation: ConversationSummary) => Promise<void>;
  onRename: (conversationId: string, title: string) => Promise<void>;
  onDelete: (conversationId: string) => Promise<void>;
}

function formatUpdatedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const sameDay =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate();
  if (sameDay) {
    return new Intl.DateTimeFormat("zh-CN", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(date);
  }
  if (date.getFullYear() === now.getFullYear()) {
    return `${date.getMonth() + 1}月${date.getDate()}日`;
  }
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`;
}

export function ConversationHistoryPanel({
  conversations,
  activeId,
  loading,
  switchingId,
  error,
  userId,
  showClose = false,
  onClose,
  onNew,
  onRetry,
  onDismissError,
  onSelect,
  onRename,
  onDelete,
}: ConversationHistoryPanelProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [titleDraft, setTitleDraft] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const startRename = (conversation: ConversationSummary) => {
    setConfirmDeleteId(null);
    setActionError(null);
    setEditingId(conversation.conversation_id);
    setTitleDraft(conversation.title);
  };

  const cancelRename = () => {
    setEditingId(null);
    setTitleDraft("");
  };

  const submitRename = async (conversationId: string) => {
    const title = titleDraft.trim();
    if (!title) {
      setActionError("会话标题不能为空");
      return;
    }
    if (title.length > 80) {
      setActionError("会话标题不能超过 80 个字符");
      return;
    }
    setBusyId(conversationId);
    setActionError(null);
    try {
      await onRename(conversationId, title);
      cancelRename();
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "重命名失败");
    } finally {
      setBusyId(null);
    }
  };

  const confirmDelete = async (conversationId: string) => {
    setBusyId(conversationId);
    setActionError(null);
    try {
      await onDelete(conversationId);
      setConfirmDeleteId(null);
      if (editingId === conversationId) cancelRename();
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "删除失败");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#f7f5ef]">
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-[var(--line)] px-3">
        <History className="size-3.5 text-[var(--violet)]" />
        <span className="text-[11px] font-semibold text-[var(--ink)]">历史会话</span>
        <span className="rounded-full bg-[#eae6dd] px-1.5 py-0.5 text-[9px] text-[var(--muted-foreground)] data-number">
          {conversations.length}
        </span>
        <div className="ml-auto flex items-center gap-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-[10px]"
            onClick={onNew}
          >
            <Plus className="size-3" />
            新对话
          </Button>
          {showClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭历史会话"
              className="flex size-7 items-center justify-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--surface-hover)] hover:text-[var(--ink)]"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
      </div>

      {(error || actionError) && (
        <div className="mx-2 mt-2 rounded-lg border border-[var(--danger-line)] bg-[var(--danger-bg)] px-2.5 py-2 text-[9.5px] leading-4 text-[var(--danger)]">
          <div className="flex items-start gap-1.5">
            <span className="flex-1">{actionError ?? error}</span>
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                onDismissError();
              }}
              aria-label="关闭错误提示"
            >
              <X className="size-3" />
            </button>
          </div>
          {error && !actionError && (
            <button
              type="button"
              onClick={onRetry}
              className="mt-1 font-medium underline underline-offset-2"
            >
              重新加载
            </button>
          )}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {loading && conversations.length === 0 ? (
          <div className="space-y-2 px-1 py-1" aria-label="正在加载历史会话">
            {[0, 1, 2].map((item) => (
              <div
                key={item}
                className="h-[68px] animate-pulse rounded-xl border border-[var(--line)] bg-white/60"
              />
            ))}
          </div>
        ) : conversations.length === 0 ? (
          <div className="mx-1 mt-3 rounded-xl border border-dashed border-[var(--line-strong)] bg-white/50 px-4 py-7 text-center">
            <MessageSquareText className="mx-auto size-5 text-[var(--faint)]" />
            <p className="mt-2 text-[11px] font-medium text-[var(--ink)]">还没有历史会话</p>
            <p className="mt-1 text-[9.5px] leading-4 text-[var(--muted-foreground)]">
              发送第一条导购消息后，会话会自动保存在这里。
            </p>
          </div>
        ) : (
          <ul className="space-y-1" aria-label="历史会话列表">
            {conversations.map((conversation) => {
              const active = conversation.conversation_id === activeId;
              const editing = editingId === conversation.conversation_id;
              const confirmingDelete =
                confirmDeleteId === conversation.conversation_id;
              const busy = busyId === conversation.conversation_id;
              const switching = switchingId === conversation.conversation_id;

              return (
                <li
                  key={conversation.conversation_id}
                  className={cn(
                    "group rounded-xl border transition-colors",
                    active
                      ? "border-[#cfc8ef] bg-white shadow-[0_4px_14px_rgba(72,56,162,0.07)]"
                      : "border-transparent hover:border-[var(--line)] hover:bg-white/70",
                  )}
                >
                  {editing ? (
                    <form
                      onSubmit={(event) => {
                        event.preventDefault();
                        void submitRename(conversation.conversation_id);
                      }}
                      className="p-2"
                    >
                      <input
                        autoFocus
                        value={titleDraft}
                        onChange={(event) => setTitleDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Escape") {
                            event.preventDefault();
                            cancelRename();
                          }
                        }}
                        maxLength={80}
                        aria-label="会话标题"
                        className="h-8 w-full rounded-lg border border-[#bdb5e8] bg-white px-2.5 text-[11px] text-[var(--ink)] outline-none ring-[var(--focus)] focus:ring-2"
                      />
                      <div className="mt-1.5 flex items-center justify-between gap-2">
                        <span className="text-[8.5px] text-[var(--faint)]">
                          {titleDraft.length}/80
                        </span>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={cancelRename}
                            disabled={busy}
                            className="flex h-7 items-center gap-1 rounded-md px-2 text-[9.5px] text-[var(--muted-foreground)] hover:bg-[var(--surface-hover)] disabled:opacity-50"
                          >
                            <X className="size-3" />
                            取消
                          </button>
                          <button
                            type="submit"
                            disabled={busy || !titleDraft.trim()}
                            className="flex h-7 items-center gap-1 rounded-md bg-[var(--violet)] px-2 text-[9.5px] font-medium text-white hover:bg-[var(--violet-strong)] disabled:opacity-50"
                          >
                            {busy ? (
                              <LoaderCircle className="size-3 animate-spin" />
                            ) : (
                              <Check className="size-3" />
                            )}
                            保存
                          </button>
                        </div>
                      </div>
                    </form>
                  ) : (
                    <>
                      <div className="relative">
                        <button
                          type="button"
                          onClick={() => void onSelect(conversation)}
                          disabled={busy || Boolean(switchingId)}
                          aria-current={active ? "true" : undefined}
                          className="block w-full rounded-xl px-3 py-2.5 pr-14 text-left disabled:cursor-wait"
                        >
                          <span className="flex items-center gap-1.5">
                            <span
                              className={cn(
                                "truncate text-[11px] font-medium",
                                active ? "text-[var(--violet-strong)]" : "text-[var(--ink)]",
                              )}
                            >
                              {conversation.title}
                            </span>
                            {switching && (
                              <LoaderCircle className="size-3 shrink-0 animate-spin text-[var(--violet)]" />
                            )}
                          </span>
                          <span className="mt-1 line-clamp-2 min-h-7 text-[9.5px] leading-3.5 text-[var(--muted-foreground)]">
                            {conversation.preview || "暂无回复摘要"}
                          </span>
                          <span className="mt-1.5 block text-[8.5px] text-[var(--faint)]">
                            {formatUpdatedAt(conversation.updated_at)}
                          </span>
                        </button>
                        <div className="absolute right-2 top-2 flex items-center gap-0.5">
                          <button
                            type="button"
                            onClick={() => startRename(conversation)}
                            disabled={busy || Boolean(switchingId)}
                            aria-label={`重命名 ${conversation.title}`}
                            title="重命名"
                            className="flex size-6 items-center justify-center rounded-md text-[var(--faint)] opacity-70 transition-colors hover:bg-[var(--violet-wash)] hover:text-[var(--violet-strong)] group-hover:opacity-100 disabled:opacity-30"
                          >
                            <Pencil className="size-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setEditingId(null);
                              setConfirmDeleteId(conversation.conversation_id);
                            }}
                            disabled={busy || Boolean(switchingId)}
                            aria-label={`删除 ${conversation.title}`}
                            title="删除"
                            className="flex size-6 items-center justify-center rounded-md text-[var(--faint)] opacity-70 transition-colors hover:bg-[var(--danger-bg)] hover:text-[var(--danger)] group-hover:opacity-100 disabled:opacity-30"
                          >
                            <Trash2 className="size-3" />
                          </button>
                        </div>
                      </div>
                      {confirmingDelete && (
                        <div className="mx-2 mb-2 rounded-lg border border-[var(--danger-line)] bg-[var(--danger-bg)] p-2 text-[9px] leading-4 text-[var(--danger)]">
                          <p>删除后消息与工具记录都无法恢复。</p>
                          <div className="mt-1.5 flex items-center justify-end gap-1">
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              disabled={busy}
                              className="h-6 rounded-md px-2 text-[9px] text-[var(--muted-foreground)] hover:bg-white/70"
                            >
                              取消
                            </button>
                            <button
                              type="button"
                              onClick={() => void confirmDelete(conversation.conversation_id)}
                              disabled={busy}
                              className="flex h-6 items-center gap-1 rounded-md bg-[var(--danger)] px-2 text-[9px] font-medium text-white disabled:opacity-50"
                            >
                              {busy && <LoaderCircle className="size-2.5 animate-spin" />}
                              确认删除
                            </button>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div
        data-user-id={userId ?? undefined}
        title={userId ?? undefined}
        className="flex shrink-0 items-start gap-2 border-t border-[var(--line)] px-3 py-2.5 text-[9px] leading-4 text-[var(--faint)]"
      >
        <ShieldCheck className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />
        <span>
          会话按本机匿名用户隔离
          {userId ? ` · ${userId.slice(0, 8)}…` : ""}
        </span>
      </div>
    </div>
  );
}
