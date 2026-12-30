import { proxyOrders } from "@/lib/mall-proxy";

export function GET(request: Request) {
  return proxyOrders(request);
}
