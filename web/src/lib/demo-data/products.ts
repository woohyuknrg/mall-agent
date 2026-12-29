export type ProductTone = "violet" | "blue" | "charcoal";

export interface Product {
  id: string;
  name: string;
  price: number;
  memory: string;
  gpu: string;
  weight: string;
  stock: number;
  tone: ProductTone;
  summary: string;
  reason: string;
  recommended: boolean;
}

export const products: Product[] = [
  {
    id: "NB-A17",
    name: "星河 Pro 14",
    price: 8299,
    memory: "32GB",
    gpu: "集成显卡",
    weight: "1.38 kg",
    stock: 12,
    tone: "violet",
    summary: "轻薄机身，适合移动开发与日常调试",
    reason: "更便携，适合通勤和长时间编码",
    recommended: false,
  },
  {
    id: "NB-B26",
    name: "极光 Studio 16",
    price: 9199,
    memory: "32GB",
    gpu: "RTX 5070",
    weight: "1.95 kg",
    stock: 8,
    tone: "blue",
    summary: "独显与大内存兼顾，开发、游戏更均衡",
    reason: "在预算内同时满足 32GB 与大型游戏需求",
    recommended: true,
  },
  {
    id: "NB-C08",
    name: "峰岚 Gaming 15",
    price: 9699,
    memory: "32GB",
    gpu: "RTX 5070 Ti",
    weight: "2.35 kg",
    stock: 5,
    tone: "charcoal",
    summary: "显卡规格更高，性能释放偏游戏向",
    reason: "游戏性能更强，但便携性一般",
    recommended: false,
  },
];

export const yuan = (value: number) =>
  `¥${value.toLocaleString("zh-CN", { maximumFractionDigits: 0 })}`;
