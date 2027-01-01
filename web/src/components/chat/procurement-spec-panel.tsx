import type { ReactNode } from "react";

import {
  CheckCircle2,
  CircleHelp,
  ClipboardList,
  Gamepad2,
  LoaderCircle,
  Palette,
  ShieldCheck,
  Sparkles,
  Tag,
  Wallet,
} from "lucide-react";

import type {
  AttributeConstraint,
  ProcurementSpec,
  SpecOrigin,
} from "@/lib/procurement-spec";

const USE_CASE_LABELS: Record<string, string> = {
  development: "开发编程",
  video_editing: "视频剪辑",
  gaming: "游戏娱乐",
  office: "日常办公",
  commute: "通勤便携",
  study: "学习使用",
  rendering: "渲染",
  photography: "拍照摄影",
};

const MISSING_LABELS: Record<string, string> = {
  category: "商品品类",
  budget: "价格预算",
  use_cases: "使用场景",
  brand_preferences: "品牌偏好",
};

function numberText(value: number) {
  return Number.isInteger(value)
    ? value.toLocaleString("zh-CN")
    : value.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

function money(value: number) {
  return `¥${numberText(value)}`;
}

function budgetCopy(spec: ProcurementSpec) {
  const budget = spec.budget;
  if (budget.kind === "around" && budget.min !== null && budget.max !== null) {
    return {
      value: `${money(budget.min)} – ${money(budget.max)}`,
      detail: `目标价 ${money(budget.reference ?? budget.min)} 左右 · 默认按目标价的 80%～105% 计算`,
    };
  }
  if (budget.kind === "range" && budget.min !== null && budget.max !== null) {
    return { value: `${money(budget.min)} – ${money(budget.max)}`, detail: "用户指定的明确价格区间" };
  }
  if (budget.kind === "max" && budget.max !== null) {
    return { value: `不超过 ${money(budget.max)}`, detail: "预算上限" };
  }
  if (budget.kind === "min" && budget.min !== null) {
    return { value: `不低于 ${money(budget.min)}`, detail: "预算下限" };
  }
  return { value: "待补充", detail: "告诉我想花多少钱，例如“预算 100 左右”" };
}

function brandCopy(spec: ProcurementSpec) {
  const brand = spec.brand_preferences;
  if (brand.mode === "strict") return `仅限 ${brand.include.join("、")}`;
  if (brand.mode === "preferred") {
    const excluded = brand.exclude.length ? `；排除 ${brand.exclude.join("、")}` : "";
    return `优先 ${brand.include.join("、")}${excluded}`;
  }
  if (brand.mode === "excluded") return `排除 ${brand.exclude.join("、")}`;
  return brand.origin === "confirmed" ? "不限品牌" : "待补充";
}

function operatorText(operator: AttributeConstraint["operator"]) {
  if (operator === ">=") return "至少";
  if (operator === "<=") return "不超过";
  if (operator === "==") return "为";
  return "包含";
}

function constraintCopy(constraint: AttributeConstraint) {
  const value = typeof constraint.value === "number"
    ? numberText(constraint.value)
    : constraint.value;
  if (constraint.key === "memory_gb") {
    return `内存${operatorText(constraint.operator)} ${value}GB`;
  }
  if (constraint.key === "gpu") {
    return constraint.operator === "contains" ? `显卡包含 ${value}` : `显卡为 ${value}`;
  }
  if (constraint.key === "screen_inches") {
    return `屏幕${operatorText(constraint.operator)} ${value} 英寸`;
  }
  if (constraint.key === "weight_kg") {
    return `重量${operatorText(constraint.operator)} ${value}kg`;
  }
  return `续航${operatorText(constraint.operator)} ${value} 小时`;
}

function specAttributeValue(attribute: ProcurementSpec["attributes"][number]) {
  if (attribute.value === null) return attribute.required ? "待选择" : "未说明";
  if (typeof attribute.value === "number") {
    return `${numberText(attribute.value)}${attribute.unit ? ` ${attribute.unit}` : ""}`;
  }
  return attribute.unit ? `${attribute.value} ${attribute.unit}` : attribute.value;
}

function OriginTag({ origin }: { origin: SpecOrigin }) {
  if (origin === "confirmed") {
    return (
      <span className="inline-flex items-center gap-1 text-[9px] font-medium text-[var(--success)]">
        <CheckCircle2 className="size-2.5" />已确认
      </span>
    );
  }
  if (origin === "inferred") {
    return (
      <span className="inline-flex items-center gap-1 text-[9px] font-medium text-[var(--warning)]">
        <Sparkles className="size-2.5" />模型推断
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-[9px] text-[var(--faint)]">
      <CircleHelp className="size-2.5" />待补充
    </span>
  );
}

function ConstraintChip({ constraint, tone }: { constraint: AttributeConstraint; tone: "hard" | "soft" }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-1 text-[10px] leading-4 ${
        tone === "hard"
          ? "border-[#e7d9bf] bg-[#fbf5e9] text-[#76551c]"
          : "border-[#dcd8f1] bg-[#f4f2fb] text-[#504779]"
      }`}
    >
      {constraintCopy(constraint)}
    </span>
  );
}

function RowTitle({ children }: { children: ReactNode }) {
  return (
    <div className="mb-1.5 flex items-center justify-between gap-2 text-[9.5px] font-medium text-[var(--muted-foreground)]">
      {children}
    </div>
  );
}

export function ProcurementSpecPanel({
  spec,
  extracting,
}: {
  spec: ProcurementSpec | null;
  extracting: boolean;
}) {
  const budget = spec ? budgetCopy(spec) : null;
  const missing = spec?.missing.filter((key) => key in MISSING_LABELS) ?? [];
  const useCaseOrigin: SpecOrigin = !spec?.use_cases.length
    ? "missing"
    : spec.use_cases.some((item) => item.origin === "inferred")
      ? "inferred"
      : "confirmed";

  return (
    <section className="panel p-3.5" aria-label="采购 SPEC">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-[11px] font-semibold text-[var(--ink)]">
          <ClipboardList className="size-3.5 text-[var(--violet)]" />
          采购 SPEC
        </div>
        {spec && (
          <span className="rounded-md bg-[var(--violet-wash)] px-1.5 py-0.5 font-mono text-[9px] font-semibold text-[var(--violet-strong)]">
            v{spec.version}
          </span>
        )}
      </div>

      {extracting && (
        <div className="mt-2.5 flex items-center gap-2 rounded-lg border border-[#dcd8f1] bg-[#f6f4fc] px-2.5 py-2 text-[10px] text-[var(--violet-strong)]">
          <LoaderCircle className="size-3 animate-spin" />
          正在提取并保存本轮 SPEC…
        </div>
      )}

      {!spec && !extracting && (
        <div className="mt-2.5 rounded-lg border border-dashed border-[var(--line-strong)] bg-[#faf9f5] px-3 py-3 text-[10px] leading-4 text-[var(--muted-foreground)]">
          发送需求后，这里会把预算、使用场景和品牌偏好整理成你能读懂的采购清单。
        </div>
      )}

      {spec && budget && (
        <div className="mt-3 space-y-3">
          {(spec.category || spec.quantity) && (
            <div className="flex flex-wrap items-center gap-1.5 text-[9.5px] text-[var(--muted-foreground)]">
              {spec.category && (
                <span className="rounded-md bg-[#efede7] px-2 py-1 text-[var(--ink)]">
                  品类：{spec.category === "laptop" ? "笔记本电脑" : spec.category}
                </span>
              )}
              {spec.quantity && (
                <span className="rounded-md bg-[#efede7] px-2 py-1 text-[var(--ink)]">
                  数量：{spec.quantity} 件
                </span>
              )}
            </div>
          )}

          <div>
            <RowTitle>
              <span className="inline-flex items-center gap-1.5">
                <Wallet className="size-3" />价格预算
              </span>
              <OriginTag origin={spec.budget.origin} />
            </RowTitle>
            <div className="rounded-lg border border-[var(--line)] bg-[#faf9f5] px-2.5 py-2">
              <div className="flex items-center justify-between gap-2">
                <strong className="text-[13px] font-semibold text-[var(--ink)]">{budget.value}</strong>
                {spec.budget.constraint === "hard" && (
                  <span className="rounded bg-[#f6eee2] px-1.5 py-0.5 text-[8.5px] font-medium text-[#8c641f]">
                    硬约束
                  </span>
                )}
              </div>
              <p className="mt-1 text-[9.5px] leading-4 text-[var(--muted-foreground)]">{budget.detail}</p>
            </div>
          </div>

          <div>
            <RowTitle>
              <span className="inline-flex items-center gap-1.5">
                <Gamepad2 className="size-3" />使用场景
              </span>
              <OriginTag origin={useCaseOrigin} />
            </RowTitle>
            {spec.use_cases.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {spec.use_cases.map((item) => (
                  <span
                    key={item.name}
                    className="inline-flex items-center gap-1 rounded-md border border-[var(--line)] bg-white px-2 py-1 text-[10px] text-[var(--ink)]"
                  >
                    {USE_CASE_LABELS[item.name] ?? item.name}
                    <span className="text-[8.5px] text-[var(--faint)]">
                      {item.priority === "primary" ? "主要" : "次要"}
                      {item.constraint === "hard" ? " · 必须" : ""}
                    </span>
                  </span>
                ))}
              </div>
            ) : (
              <p className="rounded-lg border border-dashed border-[var(--line-strong)] bg-[#faf9f5] px-2.5 py-2 text-[10px] text-[var(--muted-foreground)]">
                待补充主要用途，例如开发、游戏或通勤
              </p>
            )}
          </div>

          {spec.attributes.length > 0 && (
            <div>
              <RowTitle>
                <span className="inline-flex items-center gap-1.5">
                  <Palette className="size-3" />类目属性
                </span>
                <span className="text-[8.5px] text-[var(--faint)]">
                  来自 {spec.category === "phone" ? "手机" : spec.category === "laptop" ? "电脑" : spec.category} 类目
                </span>
              </RowTitle>
              <div className="space-y-1.5">
                {spec.attributes.map((attribute) => (
                  <div
                    key={attribute.key}
                    className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 ${
                      attribute.value !== null
                        ? "border-[var(--line)] bg-white"
                        : "border-dashed border-[var(--line-strong)] bg-[#faf9f5]"
                    }`}
                  >
                    <span className="min-w-0">
                      <span className="block text-[10px] font-medium text-[var(--ink)]">
                        {attribute.label}
                      </span>
                      <span className="text-[8.5px] text-[var(--faint)]">{attribute.key}</span>
                    </span>
                    <span className="text-right">
                      <span
                        className={`block text-[10px] ${
                          attribute.value !== null
                            ? "font-semibold text-[var(--ink)]"
                            : "text-[var(--faint)]"
                        }`}
                      >
                        {specAttributeValue(attribute)}
                      </span>
                      {attribute.value !== null && (
                        <span className="mt-0.5 block text-[8.5px] text-[var(--muted-foreground)]">
                          {attribute.origin === "confirmed" ? "已确认" : "模型推断"}
                          {attribute.constraint === "hard" ? " · 硬约束" : " · 软偏好"}
                        </span>
                      )}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div>
            <RowTitle>
              <span className="inline-flex items-center gap-1.5">
                <Tag className="size-3" />品牌偏好
              </span>
              <OriginTag origin={spec.brand_preferences.origin} />
            </RowTitle>
            <p className="rounded-lg border border-[var(--line)] bg-[#faf9f5] px-2.5 py-2 text-[10.5px] font-medium text-[var(--ink)]">
              {brandCopy(spec)}
              {spec.brand_preferences.origin === "confirmed" && spec.brand_preferences.mode === "preferred" && (
                <span className="ml-1.5 text-[8.5px] font-normal text-[var(--muted-foreground)]">软偏好</span>
              )}
              {spec.brand_preferences.origin === "confirmed" &&
                (spec.brand_preferences.mode === "strict" ||
                  spec.brand_preferences.mode === "excluded") && (
                  <span className="ml-1.5 text-[8.5px] font-normal text-[#8c641f]">硬约束</span>
                )}
            </p>
          </div>

          <div>
            <RowTitle>
              <span className="inline-flex items-center gap-1.5">
                <ShieldCheck className="size-3" />必须满足
              </span>
              <span className="text-[8.5px] text-[var(--faint)]">不满足会淘汰</span>
            </RowTitle>
            {spec.hard_constraints.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {spec.hard_constraints.map((item, index) => (
                  <ConstraintChip key={`${item.key}-${index}`} constraint={item} tone="hard" />
                ))}
              </div>
            ) : (
              <p className="text-[9.5px] text-[var(--faint)]">暂无额外硬性要求</p>
            )}
          </div>

          {spec.soft_preferences.length > 0 && (
            <div>
              <RowTitle>
                <span className="inline-flex items-center gap-1.5">
                  <Sparkles className="size-3" />优先考虑
                </span>
                <span className="text-[8.5px] text-[var(--faint)]">影响推荐排序</span>
              </RowTitle>
              <div className="flex flex-wrap gap-1.5">
                {spec.soft_preferences.map((item, index) => (
                  <ConstraintChip key={`${item.key}-${index}`} constraint={item} tone="soft" />
                ))}
              </div>
            </div>
          )}

          {missing.length > 0 && (
            <div className="rounded-lg border border-[#eadfc9] bg-[#fbf7ee] px-2.5 py-2 text-[9.5px] leading-4 text-[#765f35]">
              还可以告诉我：{missing.map((key) => MISSING_LABELS[key]).join("、")}
            </div>
          )}

          <div className="flex items-center justify-between gap-2 border-t border-[var(--line)] pt-2 text-[8.5px] text-[var(--faint)]">
            <span>第 {spec.turn} 轮生成</span>
            <span className="inline-flex items-center gap-1 text-[var(--success)]">
              <CheckCircle2 className="size-2.5" />快照已保存
            </span>
          </div>
        </div>
      )}
    </section>
  );
}
