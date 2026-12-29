"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  ArrowUpRight,
  BookOpen,
  Bot,
  Boxes,
  ChevronDown,
  CircleUserRound,
  MessageCircle,
  PanelLeft,
  Search,
  ShoppingBag,
  Sparkles,
  Waypoints,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { DemoProvider, useDemo } from "./demo-context";

const primaryNav = [
  { href: "/chat", label: "实时导购", icon: MessageCircle, exact: true },
  { href: "/demo", label: "演示总览", icon: Boxes, exact: true },
  { href: "/demo/stage-1", label: "购物助理", icon: ShoppingBag },
  { href: "/demo/stage-2", label: "长期任务", icon: Waypoints },
  { href: "/demo/stage-3", label: "评估中心", icon: Activity },
];

const sessions = [
  { id: "laptop" as const, label: "开发 + 游戏笔记本", meta: "刚刚" },
  { id: "aircon" as const, label: "给父母买空调", meta: "昨天" },
  { id: "logistics" as const, label: "订单物流咨询", meta: "11/22" },
];

function BrandMark() {
  return (
    <span className="relative flex size-8 items-center justify-center rounded-[11px] bg-[#ece9ff] text-[var(--violet-strong)] shadow-[inset_0_0_0_1px_rgba(91,77,204,0.12)]">
      <Sparkles className="size-[17px]" strokeWidth={2.2} />
      <span className="absolute -right-0.5 -top-0.5 size-2 rounded-full border-2 border-[var(--sidebar)] bg-[#f3b66c]" />
    </span>
  );
}

function SidebarLink({
  href,
  label,
  icon: Icon,
  active,
}: {
  href: string;
  label: string;
  icon: typeof ShoppingBag;
  active: boolean;
}) {
  return (
    <Link
      href={href}
      className={cn(
        "group flex h-10 items-center gap-3 rounded-lg px-3 text-[13px] transition-colors",
        active
          ? "bg-white/[0.105] font-medium text-white shadow-[inset_0_0_0_1px_rgba(255,255,255,0.055)]"
          : "text-[var(--sidebar-muted)] hover:bg-white/[0.055] hover:text-white",
      )}
    >
      <Icon
        className={cn(
          "size-[17px] stroke-[1.8]",
          active ? "text-[#c4bdfd]" : "text-[#7e8093]",
        )}
      />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {active && <span className="size-1.5 rounded-full bg-[#9c90ff]" />}
    </Link>
  );
}

function Sidebar() {
  const pathname = usePathname();
  const { activeSession, setActiveSession } = useDemo();
  const isStage1 = pathname === "/demo/stage-1";
  const isChat = pathname === "/chat";

  return (
    <aside className="relative z-20 hidden h-dvh w-[224px] shrink-0 flex-col overflow-hidden bg-[var(--sidebar)] text-white lg:flex">
      <div className="dot-grid pointer-events-none absolute inset-0 opacity-35" />
      <div className="relative flex h-[68px] items-center gap-3 px-5">
        <BrandMark />
        <div>
          <div className="flex items-center gap-1.5">
            <span className="text-[14px] font-semibold tracking-[-0.01em]">
              AgentOS
            </span>
            <span className="rounded bg-white/10 px-1.5 py-0.5 text-[8px] font-semibold uppercase tracking-[0.12em] text-[#b7b2df]">
              demo
            </span>
          </div>
          <p className="mt-0.5 text-[10px] text-[var(--sidebar-muted)]">
            电商智能助理
          </p>
        </div>
      </div>

      <div className="relative mx-4 mb-3 flex h-8 items-center gap-2 rounded-lg border border-white/10 bg-black/10 px-2.5 text-[11px] text-[#a5a7b6]">
        <Search className="size-3.5" />
        <span className="flex-1">搜索任务与对话</span>
        <kbd className="rounded border border-white/10 bg-white/5 px-1.5 py-0.5 font-sans text-[9px] text-[#8f91a3]">
          ⌘ K
        </kbd>
      </div>

      <nav className="relative px-3">
        <p className="px-3 pb-2 pt-2 text-[9px] font-semibold uppercase tracking-[0.16em] text-[#696b7d]">
          工作空间
        </p>
        <div className="space-y-1">
          {primaryNav.map((item) => (
            <SidebarLink
              key={item.href}
              href={item.href}
              label={item.label}
              icon={item.icon}
              active={
                item.exact ? pathname === item.href : pathname.startsWith(item.href)
              }
            />
          ))}
        </div>
      </nav>

      <div className="relative mx-3 my-3 h-px bg-white/[0.075]" />

      <div className="relative min-h-0 flex-1 px-3">
        {isChat ? (
          <div className="px-1 pt-1">
            <p className="px-2 pb-2 text-[9px] font-semibold uppercase tracking-[0.16em] text-[#696b7d]">
              实时会话
            </p>
            <div className="rounded-xl border border-[#5145a4]/50 bg-[#39356a]/35 p-3">
              <div className="flex items-center gap-2 text-[#c8c1ff]">
                <MessageCircle className="size-3.5" />
                <span className="text-[11px] font-medium">多轮上下文</span>
              </div>
              <p className="mt-2 text-[10px] leading-4 text-[#a5a4bd]">
                当前会话由 SQLiteSession 保存，预算与偏好会在后续轮次继续生效。
              </p>
            </div>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between px-3 pb-2">
              <p className="text-[9px] font-semibold uppercase tracking-[0.16em] text-[#696b7d]">
                最近会话
              </p>
              <span className="text-[10px] text-[#696b7d]">3</span>
            </div>
            <div className="space-y-0.5">
              {sessions.map((session) => (
                <button
                  key={session.id}
                  type="button"
                  onClick={() => setActiveSession(session.id)}
                  className={cn(
                    "flex w-full items-center gap-2.5 rounded-lg px-3 py-2.5 text-left transition-colors",
                    isStage1 && activeSession === session.id
                      ? "bg-white/[0.065] text-white"
                      : "text-[#9b9dab] hover:bg-white/[0.04] hover:text-white",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-6 shrink-0 items-center justify-center rounded-md",
                      isStage1 && activeSession === session.id
                        ? "bg-[#3e3b67] text-[#bbb4ff]"
                        : "bg-white/[0.045] text-[#7f8191]",
                    )}
                  >
                    <Bot className="size-3.5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[11.5px]">
                      {session.label}
                    </span>
                    <span className="mt-0.5 block text-[9.5px] text-[#686a7b]">
                      {session.meta}
                    </span>
                  </span>
                  {isStage1 && activeSession === session.id && (
                    <span className="size-1.5 rounded-full bg-[#9d92ff]" />
                  )}
                </button>
              ))}
            </div>
          </>
        )}
      </div>

      <div className="relative m-3 rounded-xl border border-white/[0.09] bg-white/[0.035] p-3">
        <div className="mb-2 flex items-center justify-between">
          <Badge
            variant="warning"
            className="border-[#6f5a36] bg-[#3d3324] text-[#f2c983]"
          >
            {isChat ? "商品数据 · Mock" : "演示数据 · Mock"}
          </Badge>
          <ArrowUpRight className="size-3.5 text-[#727485]" />
        </div>
        <p className="text-[10.5px] leading-4 text-[#9698a8]">
          {isChat
            ? "对话连接真实 Agent；商品价格与库存来自本地模拟商城。"
            : "所有商品、订单与评估结果均为固定教学样例。"}
        </p>
      </div>

      <div className="relative flex h-[58px] items-center gap-2 border-t border-white/[0.075] px-4">
        <span className="flex size-7 items-center justify-center rounded-full bg-[#e6d8c5] text-[10px] font-semibold text-[#574a3b]">
          L
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[11px] text-[#d0d1da]">课程演示账号</p>
          <p className="text-[9px] text-[#6f7182]">Agent 产品实验室</p>
        </div>
        <ChevronDown className="size-3.5 text-[#707283]" />
      </div>
    </aside>
  );
}

function MobileBar() {
  const pathname = usePathname();
  return (
    <header className="sticky top-0 z-50 flex h-14 items-center gap-3 border-b border-[var(--line)] bg-[var(--surface)] px-4 lg:hidden">
      <BrandMark />
      <span className="text-sm font-semibold">AgentOS</span>
      <div className="ml-auto flex items-center gap-0.5">
        {primaryNav.map((item) => {
          const Icon = item.icon;
          const active = item.exact
            ? pathname === item.href
            : pathname.startsWith(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-label={item.label}
              className={cn(
                "flex size-8 items-center justify-center rounded-lg sm:size-9",
                active
                  ? "bg-[var(--violet-wash)] text-[var(--violet-strong)]"
                  : "text-[var(--muted-foreground)]",
              )}
            >
              <Icon className="size-4" />
            </Link>
          );
        })}
      </div>
    </header>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <DemoProvider>
      <div className="flex min-h-dvh w-full bg-[var(--paper)]">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <MobileBar />
          <main className="min-w-0 flex-1">{children}</main>
        </div>
      </div>
    </DemoProvider>
  );
}
