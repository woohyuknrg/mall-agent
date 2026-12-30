import { NextResponse } from "next/server";
import { getRequestUserId, proxyToAgent } from "@/lib/agent-proxy";

export async function POST(request: Request) {
  const userId = getRequestUserId(request);
  if (!userId) return NextResponse.json({ detail: "缺少有效的用户标识" }, { status: 400 });
  return proxyToAgent("/api/v1/orders/confirm", {
    method: "POST",
    headers: { "x-user-id": userId, "content-type": "application/json" },
    body: await request.text(),
  });
}
