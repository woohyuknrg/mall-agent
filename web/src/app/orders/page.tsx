"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeft, CheckCircle2, CreditCard, ShoppingBag } from "lucide-react";
import { AppShell } from "@/components/demo/app-shell";
import { MockBadge, PageHeader } from "@/components/demo/shared";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { money, USER_STORAGE_KEY, useOrders } from "@/lib/orders";

export default function OrdersPage() {
  const [userId, setUserId] = useState<string | null>(null);
  const { orders, busy, loading, error, refresh, submit } = useOrders(userId);

  useEffect(() => {
    setUserId(localStorage.getItem(USER_STORAGE_KEY) ?? "");
  }, []);

  useEffect(() => {
    if (!loading) document.getElementById(location.hash.slice(1))?.scrollIntoView({ block: "center" });
  }, [loading]);

  return (
    <AppShell>
      <PageHeader section="模拟商城" title="我的订单" status={<MockBadge compact />}
        description="仅用于教学演示，模拟支付不会实际扣款或发货。"
        actions={<Link href="/chat" className={buttonVariants({ variant: "outline", size: "sm" })}>
          <ArrowLeft />返回导购
        </Link>} />
      <div className="mx-auto max-w-3xl space-y-4 px-4 py-6 sm:p-8">
        {error && <div role="alert" className="flex items-center justify-between text-sm text-[var(--danger)]">
          {error}<Button variant="outline" size="sm" onClick={() => void refresh()}>刷新订单</Button>
        </div>}
        {loading && userId !== "" ? <p role="status">正在读取订单…</p> :
          !error && !orders.length && <div className="panel space-y-4 p-12 text-center">
            <ShoppingBag className="mx-auto size-7 text-[var(--violet)]" />
            <p>还没有模拟订单</p>
            <Link href="/chat" className={buttonVariants({ variant: "accent" })}>去选购商品</Link>
          </div>}
        {orders.map((order) => (
          <article key={order.order_id} id={order.order_id}
            className="panel p-4 target:ring-2 target:ring-[var(--violet)] sm:p-6">
            <div className="flex items-center justify-between gap-2 border-b border-[var(--line)] pb-3">
              <span className="break-all font-mono text-xs text-[var(--muted-foreground)]">订单号 {order.order_id}</span>
              {order.status === "paid" ? <Badge variant="success">已支付</Badge> : <Badge variant="warning">待支付</Badge>}
            </div>
            <div className="flex items-center gap-3 py-5">
              <ShoppingBag className="size-11 shrink-0 rounded-xl bg-[var(--violet-wash)] p-3 text-[var(--violet)]" />
              <div>
                <h2 className="font-semibold">{order.name}</h2>
                <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                  {order.sku} · {money(order.price)} × {order.quantity}
                </p>
              </div>
              <strong className="ml-auto text-lg">{money(order.total)}</strong>
            </div>
            <div className="flex justify-end">
              {order.status === "paid" ?
                <p role="status" className="flex items-center gap-1 text-sm text-[var(--success)]">
                  <CheckCircle2 className="size-4" />模拟支付成功
                </p> :
                <Button variant="accent" disabled={!!busy || loading} onClick={() => void submit(order)}>
                  <CreditCard />{busy === order.order_id ? "支付中…" : "模拟支付 " + money(order.total)}
                </Button>}
            </div>
          </article>
        ))}
      </div>
    </AppShell>
  );
}
