import { NextResponse } from "next/server";

import { getRequestUserId, proxyToAgent } from "@/lib/agent-proxy";

export const dynamic = "force-dynamic";

export function GET(request: Request) {
  const userId = getRequestUserId(request);
  if (!userId) {
    return NextResponse.json({ detail: "缺少有效的用户标识" }, { status: 400 });
  }

  return proxyToAgent(
    "/api/v1/conversations",
    { headers: { "x-user-id": userId } },
    10_000,
  );
}
