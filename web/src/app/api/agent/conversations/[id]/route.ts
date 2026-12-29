import { NextResponse } from "next/server";

import { getRequestUserId, proxyToAgent } from "@/lib/agent-proxy";

export const dynamic = "force-dynamic";

function isConversationId(value: string): boolean {
  return /^[A-Za-z0-9_-]{8,64}$/.test(value);
}

async function resolveContext(
  request: Request,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  const userId = getRequestUserId(request);
  if (!isConversationId(id)) {
    return { error: NextResponse.json({ detail: "conversation_id 格式不正确" }, { status: 400 }) };
  }
  if (!userId) {
    return { error: NextResponse.json({ detail: "缺少有效的用户标识" }, { status: 400 }) };
  }
  return { id, userId };
}

export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> },
) {
  const resolved = await resolveContext(request, context);
  if ("error" in resolved) return resolved.error;

  return proxyToAgent(
    `/api/v1/conversations/${encodeURIComponent(resolved.id)}`,
    { headers: { "x-user-id": resolved.userId } },
    10_000,
  );
}

export async function PATCH(
  request: Request,
  context: { params: Promise<{ id: string }> },
) {
  const resolved = await resolveContext(request, context);
  if ("error" in resolved) return resolved.error;

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "请求体必须是 JSON" }, { status: 400 });
  }
  const title = body && typeof body === "object" ? (body as { title?: unknown }).title : null;
  if (typeof title !== "string" || !title.trim()) {
    return NextResponse.json({ detail: "标题不能为空" }, { status: 400 });
  }

  return proxyToAgent(
    `/api/v1/conversations/${encodeURIComponent(resolved.id)}`,
    {
      method: "PATCH",
      headers: {
        "content-type": "application/json",
        "x-user-id": resolved.userId,
      },
      body: JSON.stringify({ title }),
    },
    10_000,
  );
}

export async function DELETE(
  request: Request,
  context: { params: Promise<{ id: string }> },
) {
  const resolved = await resolveContext(request, context);
  if ("error" in resolved) return resolved.error;

  return proxyToAgent(
    `/api/v1/conversations/${encodeURIComponent(resolved.id)}`,
    {
      method: "DELETE",
      headers: { "x-user-id": resolved.userId },
    },
    10_000,
  );
}
