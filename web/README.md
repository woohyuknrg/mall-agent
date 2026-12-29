# AgentOS · 电商智能助理 Demo

三阶段高保真电商 Agent 教学演示与实时多轮导购页面。`/demo` 下的演示数据保持确定性本地 Mock；`/chat` 通过 Next.js 代理连接真实的 `agent-service`，模型回复来自 OpenAI Agents SDK，商品和库存来自 `mall-service` 的 Mock API。

## 启动

```bash
cd web
npm install
npm run dev
```

如果默认端口被占用，可指定端口：

```bash
npm run dev -- --port 3003
```

类型检查与生产构建：

```bash
npm run typecheck
npm run build
```

## 页面地址

- 启动状态：`http://localhost:3000/status`
- 实时多轮导购：`http://localhost:3000/chat`
- 总览：`http://localhost:3000/demo`
- 第 1 周 · 购物助理：`http://localhost:3000/demo/stage-1`
- 第 2 周 · 长期任务：`http://localhost:3000/demo/stage-2`
- 第 3–4 周 · 评估中心：`http://localhost:3000/demo/stage-3`

实际端口以终端输出的 `Local` 地址为准。

## 可演示交互

- 实时导购页支持多轮上下文、历史会话列表、点击切换、内联重命名、二次确认删除、移动端历史抽屉、按浏览器匿名用户隔离、快捷问题、工具调用标记、加载/错误/未配置 Key 状态和“新对话”重置。
- 实时导购页不直接访问商城文件或持有模型密钥；浏览器只调用 `/api/agent/*`，由 Next.js Route Handler 转发到 `agent-service`。
- 总览页可进入三个独立阶段页面。
- 购物助理支持最近会话切换、商品选中、读/写 Tool 输入输出展开、本地预置对话反馈和演示重置。
- 长期任务支持 SPEC 来源筛选、变更说明、结构化查询参数展开、Plan 步骤详情、三个执行快照切换、检索文档展开、Context 原文展开和演示重置。
- 评估中心支持 Bad Case 搜索与状态筛选、Case 切换、Trace 节点检查、TRACE 输入输出展开、旧版/候选版回归对照、候选变更、模拟人工审核、安全证据展开和演示重置。
- 桌面侧栏可切换三个阶段；小屏使用顶部紧凑导航，页面自然滚动。
- 独立启动状态页会检查前端、Agent 服务和商城服务，并在全部可用时显示“启动成功”。

## 建议截图

- 主截图：`1440 × 900`
- 宽屏截图：`1920 × 1080`
- 视觉验收还检查了 `390px` 移动端宽度。

## 模拟数据说明

- 商品统一使用虚构型号：星河 Pro 14、极光 Studio 16、峰岚 Gaming 15。
- 默认模拟订单为 `MOCK-20261124-0086`，金额 `¥9,199`。
- 长期任务截止日为 `2026-12-08`，执行快照固定为 `11/24`、`11/27`、`12/01`。
- “监测中”、周期检查、提醒建议、回归提升、审核通过和全部安全测试都只代表本地界面状态，不触发真实后台任务、通知、发布或支付。
- “人工审核”按钮仅记录当前页面的切换状态，不会写入生产系统。

## 目录

- `src/app/demo/`：四个路由页面与统一 App Router 布局
- `src/app/chat/`：实时多轮导购页面
- `src/app/api/agent/`：Agent 健康检查、对话与会话历史代理路由
- `src/components/demo/`：统一壳层、共享展示组件、商品缩略图
- `src/components/ui/`：shadcn/ui 风格基础组件
- `src/lib/demo-data/`：三页独立确定性 Mock 数据
