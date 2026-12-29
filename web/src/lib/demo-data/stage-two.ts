export type SpecOrigin = "confirmed" | "inferred" | "missing";
export type SpecConstraint = "hard" | "soft" | "unknown";

export interface SpecField {
  key: string;
  label: string;
  value: string;
  origin: SpecOrigin;
  constraint: SpecConstraint;
  source: string;
}

export const specFields: SpecField[] = [
  {
    key: "budget",
    label: "预算上限",
    value: "¥10,000",
    origin: "confirmed",
    constraint: "hard",
    source: "用户原话 · 第 1 轮",
  },
  {
    key: "usage",
    label: "使用场景",
    value: "开发、视频剪辑、游戏",
    origin: "confirmed",
    constraint: "hard",
    source: "用户原话 · 第 1 轮",
  },
  {
    key: "memory",
    label: "内存",
    value: "32GB 优先",
    origin: "confirmed",
    constraint: "soft",
    source: "用户原话 · 第 1 轮",
  },
  {
    key: "performance",
    label: "性能取舍",
    value: "性能优先",
    origin: "confirmed",
    constraint: "soft",
    source: "用户原话 · 第 1 轮",
  },
  {
    key: "weight",
    label: "便携性",
    value: "尽量不过重",
    origin: "confirmed",
    constraint: "soft",
    source: "用户原话 · 第 1 轮",
  },
  {
    key: "discount",
    label: "期望优惠",
    value: "降价 ¥500 以上时提醒",
    origin: "inferred",
    constraint: "unknown",
    source: "Agent 建议 · 待用户确认",
  },
  {
    key: "delivery",
    label: "配送时效",
    value: "未说明",
    origin: "missing",
    constraint: "unknown",
    source: "当前对话未提供",
  },
];

export const snapshots = [
  {
    date: "11/24",
    weekday: "周一",
    state: "初始筛选",
    title: "建立候选清单",
    detail: "产品 API 返回 3 款符合预算的候选，极光 Studio 16 综合排序第 1。",
    event: "候选更新",
    price: "¥9,199",
    stock: "8 件",
    delta: "建立 3 项候选",
    tone: "blue",
  },
  {
    date: "11/27",
    weekday: "周四",
    state: "库存恢复",
    title: "更新候选排序",
    detail: "峰岚 Gaming 15 库存由 2 件恢复至 5 件，回到可推荐范围。",
    event: "库存变化",
    price: "¥9,699",
    stock: "5 件",
    delta: "库存 +3",
    tone: "green",
  },
  {
    date: "12/01",
    weekday: "周一",
    state: "待确认",
    title: "生成提醒建议",
    detail: "极光 Studio 16 模拟降价 ¥500，已达到当前策略建议阈值。",
    event: "价格变化",
    price: "¥8,699",
    stock: "6 件",
    delta: "降价 ¥500",
    tone: "amber",
  },
];

export const planSteps = [
  {
    title: "提取与补全 SPEC",
    state: "完成",
    detail: "确认 5 项核心需求，保留 2 项待确认信息。",
    time: "11/24 10:14",
  },
  {
    title: "查询商品候选",
    state: "完成",
    detail: "通过商品 API 查询价格、型号与库存。",
    time: "11/24 10:15",
  },
  {
    title: "核对说明与优惠条款",
    state: "完成",
    detail: "完成 3 份文档检索，保留 6 条引用证据。",
    time: "11/24 10:18",
  },
  {
    title: "周期检查价格和库存",
    state: "进行中",
    detail: "当前页面展示的是预置执行快照，不是实时轮询。",
    time: "快照 12/01",
  },
  {
    title: "满足条件时提醒用户",
    state: "待执行",
    detail: "模拟建议已生成，等待用户确认后才可进入通知流程。",
    time: "等待确认",
  },
];

export const evidenceDocs = [
  {
    title: "《极光 Studio 16 产品说明书》",
    type: "产品说明书",
    meta: "第 12–13 页 · 2 个命中段落",
    score: "0.94",
    snippet:
      "双内存插槽，出厂配置 32GB DDR5；提供 2×USB-C、HDMI 2.1 与 RJ45 接口，适合多任务开发和外接显示。",
  },
  {
    title: "《笔记本售后保修规则》",
    type: "售后规则",
    meta: "第 3 节 · 1 个命中段落",
    score: "0.87",
    snippet:
      "整机保修 24 个月。意外损坏、非授权拆机及超出环境要求的损坏不在标准保修范围内。",
  },
  {
    title: "《冬季优惠活动说明》",
    type: "优惠规则",
    meta: "活动条款 · 1 个命中段落",
    score: "0.82",
    snippet:
      "活动仅适用于指定库存商品，优惠不可与教育折扣叠加，最终价格以结算前商品页展示为准。",
  },
];

export const querySpec = {
  category: "laptop",
  price_max: 10000,
  use_cases: ["development", "video_editing", "gaming"],
  memory_preference_gb: 32,
  performance_priority: "high",
};
