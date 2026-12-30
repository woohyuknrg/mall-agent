import { proxyOrders } from "@/lib/mall-proxy";

export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  return proxyOrders(request, (await context.params).id);
}
