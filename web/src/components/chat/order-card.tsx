import { useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, ShoppingBag } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import { money, type OrderPreview, type useOrders } from "@/lib/orders";

export function OrderCard({ preview, store, active }: {
  preview: OrderPreview;
  store: ReturnType<typeof useOrders>;
  active: boolean;
}) {
  const order = store.orders.find((item) => item.draft_id && item.draft_id === preview.draft_id);
  const expires = preview.expires_at * 1000;
  const [now, setNow] = useState(Date.now);
  const expired = !preview.draft_id || !expires || now >= expires;
  useEffect(() => {
    if (order || expired || !active) return;
    const timer = window.setTimeout(() => setNow(Date.now()), expires - Date.now());
    return () => window.clearTimeout(timer);
  }, [order, expired, expires, active]);
  if (!order && !active) return null;
  const item = order ?? preview;
  const paid = order?.status === "paid";

  return (
    <section className="mt-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-3 text-xs">
      <h3 role="status" className="flex items-center gap-2 font-semibold">
        {order ? <CheckCircle2 className="size-4 text-[var(--success)]" /> :
          <ShoppingBag className="size-4 text-[var(--violet)]" />}
        {paid ? "模拟支付成功" : order ? "订单创建成功，请前往订单页支付" : expired ? "确认卡已过期" : "请核对订单信息"}
      </h3>
      <div className="my-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-medium">{item.name}</p>
          <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">
            {item.sku} · {money(item.price)} × {item.quantity}
          </p>
        </div>
        <strong className="text-base tabular-nums">{money(item.price * item.quantity)}</strong>
      </div>
      <p className="mb-2 text-[11px] text-[var(--muted-foreground)]">
        模拟商城 · 不会实际扣款或发货
      </p>
      {order ? (
        <Link href={"/orders#" + order.order_id} className={buttonVariants({ variant: "accent", size: "sm" })}>
          {paid ? "查看订单" : "去订单页支付"}
        </Link>
      ) : expired ? (
        <p className="text-[var(--danger)]">请在对话中重新准备订单。</p>
      ) : (
        <>
          <p className="mb-2 text-[var(--muted-foreground)]">
            有效期至 {new Date(expires).toLocaleString("zh-CN", { hour12: false })}
          </p>
          {store.error && <p role="alert" className="mb-2 text-[var(--danger)]">{store.error}</p>}
          <Button size="sm" variant="accent" disabled={store.loading || !!store.busy}
            onClick={() => void store.submit(preview)}>
            {store.loading ? "核对中…" : store.busy ? "创建中…" : "确认下单"}
          </Button>
        </>
      )}
    </section>
  );
}
