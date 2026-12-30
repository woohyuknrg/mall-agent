import type { Metadata } from "next";

import styles from "./page.module.css";

export const metadata: Metadata = {
  title: "启动状态 · Mall Agent",
  description: "检查 Mall Agent 各服务是否已经启动",
};

export const dynamic = "force-dynamic";

type ServiceState = {
  name: string;
  detail: string;
  endpoint: string;
  ready: boolean;
  configured?: boolean;
};

type ServiceProbe = {
  ready: boolean;
  payload: Record<string, unknown> | null;
};

async function probeService(url: string): Promise<ServiceProbe> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 2000);

  try {
    const response = await fetch(url, {
      cache: "no-store",
      signal: controller.signal,
    });

    if (!response.ok) {
      return { ready: false, payload: null };
    }

    const payload: unknown = await response.json();
    if (typeof payload !== "object" || payload === null) {
      return { ready: false, payload: null };
    }

    const data = payload as Record<string, unknown>;
    return {
      ready: data.status === "ok",
      payload: data,
    };
  } catch {
    return { ready: false, payload: null };
  } finally {
    clearTimeout(timeout);
  }
}

function endpointLabel(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

export default async function StatusPage() {
  const agentServiceUrl =
    process.env.AGENT_SERVICE_URL ?? "http://127.0.0.1:8001";
  const mallServiceUrl =
    process.env.MALL_SERVICE_URL ?? "http://127.0.0.1:8002";

  const mcpServerUrl = process.env.MCP_SERVER_URL ?? "http://127.0.0.1:8003";
  const [mcp, agent, mall] = await Promise.all([
    probeService(`${mcpServerUrl}/health`),
    probeService(`${agentServiceUrl}/api/v1/health`),
    probeService(`${mallServiceUrl}/api/v1/health`),
  ]);

  const agentModel =
    typeof agent.payload?.model === "string" ? agent.payload.model : null;
  const agentConfigured = agent.payload?.configured === true;
  const productCount =
    typeof mall.payload?.product_count === "number"
      ? mall.payload.product_count
      : null;

  const services: ServiceState[] = [
    {
      name: "Web 应用",
      detail: "Next.js 页面已正常响应",
      endpoint: "页面请求",
      ready: true,
      configured: true,
    },
    {
      name: "Agent Service",
      detail: agent.ready
        ? agentConfigured
          ? `OpenAI Agents · ${agentModel ?? "模型已配置"}`
          : `服务在线 · ${agentModel ?? "模型"} 缺少 API Key`
        : "无法连接健康检查接口",
      endpoint: endpointLabel(agentServiceUrl),
      ready: agent.ready,
      configured: agentConfigured,
    },
    {
      name: "Mall Service",
      detail: mall.ready
        ? `商品 API 在线 · ${productCount ?? 0} 个模拟 SKU`
        : "无法连接健康检查接口",
      endpoint: endpointLabel(mallServiceUrl),
      ready: mall.ready,
      configured: true,
    },
  ];

  if (agent.payload?.mall_transport === "mcp" || mcp.ready) {
    services.push({
      name: "MCP Server",
      detail: mcp.ready ? "商城工具转发服务在线" : "无法连接 MCP 服务",
      endpoint: endpointLabel(mcpServerUrl),
      ready: mcp.ready,
      configured: true,
    });
  }

  const allReady = services.every((service) => service.ready);
  const modelNeedsSetup = agent.ready && !agentConfigured;
  const checkedAt = new Intl.DateTimeFormat("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(new Date());

  return (
    <main className={styles.page}>
      <section
        className={`${styles.panel} ${allReady ? styles.ready : styles.pending}`}
        aria-labelledby="startup-title"
      >
        <header className={styles.header}>
          <span className={styles.brand}>Mall Agent</span>
          <span className={styles.context}>本地启动检查</span>
        </header>

        <div className={styles.summary}>
          <div className={styles.stateLine} aria-hidden="true">
            <span className={styles.stateDot} />
            <span className={styles.stateRule} />
          </div>
          <h1 id="startup-title" className={styles.title}>
            {allReady ? "启动成功" : "仍有服务未启动"}
          </h1>
          <p className={styles.lead}>
            {allReady
              ? modelNeedsSetup
                ? "各服务均已就绪。配置 OPENAI_API_KEY 后即可调用真实 Agent 对话。"
                : "各服务均已就绪，可以打开业务页面或调用 Agent 接口。"
              : "请查看下方未通过的服务，并确认对应端口已经启动。"}
          </p>
        </div>

        <ul className={styles.serviceList} aria-label="服务状态">
          {services.map((service) => (
            <li key={service.name} className={styles.service}>
              <span
                className={`${styles.serviceDot} ${
                  service.ready ? styles.online : styles.offline
                }`}
                aria-hidden="true"
              />
              <span className={styles.serviceName}>{service.name}</span>
              <span
                className={`${styles.serviceState} ${
                  !service.ready
                    ? styles.offlineText
                    : service.configured === false
                      ? styles.warningText
                      : styles.onlineText
                }`}
              >
                {!service.ready
                  ? "未连接"
                  : service.configured === false
                    ? "待配置"
                    : "运行中"}
              </span>
              <span className={styles.serviceDetail}>{service.detail}</span>
              <code className={styles.endpoint}>{service.endpoint}</code>
            </li>
          ))}
        </ul>

        <footer className={styles.footer}>
          <a className={styles.refresh} href="/status">
            重新检查
          </a>
          {allReady ? (
            <a className={styles.forward} href="/chat">
              开始实时导购
            </a>
          ) : (
            <span className={styles.hint}>
              同时检查 <code>/api/v1/health</code> 并重新加载页面
            </span>
          )}
          <span className={styles.timestamp}>检查于 {checkedAt}</span>
        </footer>
      </section>
    </main>
  );
}
