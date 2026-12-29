import { proxyToAgent } from "@/lib/agent-proxy";

export const dynamic = "force-dynamic";

export function GET() {
  return proxyToAgent("/api/v1/health", {}, 8_000);
}
