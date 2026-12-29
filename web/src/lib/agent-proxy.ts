import { NextResponse } from "next/server";

const DEFAULT_AGENT_SERVICE_URL = "http://127.0.0.1:8001";
const USER_ID_PATTERN = /^[A-Za-z0-9_-]{8,64}$/;

export function getRequestUserId(request: Request): string | null {
  const value = request.headers.get("x-user-id")?.trim();
  return value && USER_ID_PATTERN.test(value) ? value : null;
}

export async function proxyToAgent(
  path: string,
  init: RequestInit = {},
  timeoutMs = 60_000,
): Promise<NextResponse> {
  const baseUrl = (
    process.env.AGENT_SERVICE_URL ?? DEFAULT_AGENT_SERVICE_URL
  ).replace(/\/$/, "");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const upstream = await fetch(`${baseUrl}${path}`, {
      ...init,
      cache: "no-store",
      signal: init.signal
        ? AbortSignal.any([init.signal, controller.signal])
        : controller.signal,
    });
    if (upstream.status === 204 || upstream.status === 205 || upstream.status === 304) {
      return new NextResponse(null, { status: upstream.status });
    }
    const contentType = upstream.headers.get("content-type") ?? "application/json; charset=utf-8";
    if (contentType.startsWith("text/event-stream")) {
      return new NextResponse(upstream.body, {
        status: upstream.status,
        headers: {
          "content-type": contentType,
          "cache-control": "no-cache, no-transform",
          "x-accel-buffering": "no",
        },
      });
    }
    const body = await upstream.arrayBuffer();
    return new NextResponse(body, {
      status: upstream.status,
      headers: { "content-type": contentType },
    });
  } catch {
    return NextResponse.json(
      { detail: "无法连接 agent-service，请确认服务已在 8001 端口启动" },
      { status: 502 },
    );
  } finally {
    clearTimeout(timer);
  }
}
