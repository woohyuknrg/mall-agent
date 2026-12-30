import { useCallback, useEffect, useState } from "react";

export const USER_STORAGE_KEY = "mall-agent.user-id.v1";

interface LineItem {
  name: string;
  sku: string;
  quantity: number;
  price: number;
}

export interface OrderPreview extends LineItem {
  draft_id: string;
  expires_at: number;
}

export interface Order extends LineItem {
  order_id: string;
  draft_id: string | null;
  total: number;
  status: "pending" | "paid";
}

export function money(value: number) {
  return "¥" + value.toLocaleString("zh-CN");
}

async function requestOrders<T>(userId: string, path = "/api/mall/orders", init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    cache: "no-store",
    headers: { "x-user-id": userId, "content-type": "application/json" },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "订单请求失败");
  return data;
}

export function useOrders(userId: string | null, conversationId?: string | null) {
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const refresh = useCallback(async () => {
    if (!userId) return;
    setLoading(true);
    setError("");
    try {
      setOrders(await requestOrders<Order[]>(userId));
    } catch {
      setError("加载订单失败，请检查模拟商城服务");
    } finally {
      setLoading(false);
    }
  }, [userId]);

  useEffect(() => { void refresh(); }, [refresh]);

  async function submit(item: OrderPreview | Order) {
    if (!userId || busy || loading) return;
    const payment = "order_id" in item;
    if (!payment && !conversationId) return;
    setBusy(payment ? item.order_id : item.draft_id);
    setError("");
    try {
      const order = await requestOrders<Order>(userId,
        payment ? "/api/mall/orders/" + item.order_id + "/pay" : "/api/agent/orders/confirm", {
          method: "POST",
          body: payment ? undefined : JSON.stringify({
            draft_id: item.draft_id, conversation_id: conversationId, confirmed: true,
          }),
        });
      setOrders((list) => !payment
        ? [order, ...list.filter((o) => o.order_id !== order.order_id)]
        : list.map((o) => o.order_id === order.order_id ? order : o));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "操作失败，请重试");
    } finally {
      setBusy(null);
    }
  }

  return { orders, loading, busy, error, refresh, submit };
}
