import { NextResponse } from "next/server";
import { getRequestUserId } from "@/lib/agent-proxy";

export async function proxyOrders(request: Request, id?: string) {
  const userId = getRequestUserId(request);
  if (!userId) return NextResponse.json({ detail: "缺少有效的用户标识" }, { status: 400 });
  if (id !== undefined && !/^[a-f0-9]{32}$/.test(id)) {
    return NextResponse.json({ detail: "订单编号无效" }, { status: 400 });
  }
  const base = (process.env.MALL_SERVICE_URL ?? "http://127.0.0.1:8002").replace(/\/$/, "");
  try {
    const response = await fetch(base + "/api/v1/orders" + (id ? "/" + id + "/pay" : ""), {
      method: request.method,
      headers: { "x-user-id": userId, "content-type": "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(10000),
    });
    return NextResponse.json(await response.json(), { status: response.status });
  } catch {
    return NextResponse.json({ detail: "模拟商城暂时无法连接，请重试" }, { status: 502 });
  }
}
