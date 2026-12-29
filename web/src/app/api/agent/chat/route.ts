import { NextResponse } from "next/server";

import { getRequestUserId, proxyToAgent } from "@/lib/agent-proxy";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const userId = getRequestUserId(request);
  if (!userId) {
    return NextResponse.json({ detail: "缺少有效的用户标识" }, { status: 400 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "请求体必须是 JSON" }, { status: 400 });
  }

  if (!body || typeof body !== "object") {
    return NextResponse.json({ detail: "请求体格式不正确" }, { status: 400 });
  }

  const payload = body as Record<string, unknown>;
  if (typeof payload.message !== "string" || !payload.message.trim()) {
    return NextResponse.json({ detail: "消息不能为空" }, { status: 400 });
  }
  if (
    payload.conversation_id !== undefined &&
    payload.conversation_id !== null &&
    typeof payload.conversation_id !== "string"
  ) {
    return NextResponse.json({ detail: "conversation_id 格式不正确" }, { status: 400 });
  }

  return proxyToAgent(
    "/api/v1/chat",
    {
      method: "POST",
      signal: request.signal,
      headers: {
        accept: request.headers.get("accept") ?? "application/json",
        "content-type": "application/json",
        "x-user-id": userId,
      },
      body: JSON.stringify({
        message: payload.message,
        ...(typeof payload.conversation_id === "string"
          ? { conversation_id: payload.conversation_id }
          : {}),
      }),
    },
    65_000,
  );
}
