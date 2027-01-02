"use client";

import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Circle,
  CircleAlert,
  ClipboardList,
  LoaderCircle,
  Pencil,
  Save,
  Search,
  Sparkles,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import type { PlanSpecChanges, PurchasePlan } from "@/lib/plan";
import type { ProcurementSpec } from "@/lib/procurement-spec";

const STEP_LABELS: Record<string, string> = {
  query_order_history: "查询历史订单",
  query_browsing_and_cart: "查询浏览与购物车",
  review_purchase_spec: "核对采购需求",
  clarify_requirements: "确认关键缺口",
  search_products: "搜索并筛选候选",
  recommend_products: "对比并生成推荐",
};

const STEP_STATUS: Record<string, { label: string; className: string }> = {
  pending: { label: "待执行", className: "text-[var(--faint)]" },
  running: { label: "进行中", className: "text-[var(--violet-strong)]" },
  completed: { label: "已完成", className: "text-[var(--success)]" },
  failed: { label: "失败", className: "text-[var(--danger)]" },
  skipped: { label: "已跳过", className: "text-[var(--faint)]" },
  waiting_user: { label: "等待你确认", className: "text-[var(--warning)]" },
  invalidated: { label: "已失效", className: "text-[var(--faint)]" },
};

const PLAN_STATUS: Record<string, { label: string; className: string }> = {
  running: { label: "进行中", className: "bg-[var(--violet-wash)] text-[var(--violet-strong)]" },
  waiting_user: { label: "等待你确认", className: "bg-[var(--warning-bg)] text-[var(--warning)]" },
  completed: { label: "已完成", className: "bg-[var(--success-bg)] text-[var(--success)]" },
  failed: { label: "需要重试", className: "bg-[var(--danger-bg)] text-[var(--danger)]" },
  cancelled: { label: "已取消", className: "bg-[#efede7] text-[var(--muted-foreground)]" },
};

const USE_CASE_OPTIONS = [
  ["development", "编程开发"],
  ["gaming", "游戏娱乐"],
  ["video_editing", "视频剪辑"],
  ["office", "日常办公"],
  ["commute", "通勤便携"],
] as const;

function money(value: number) {
  return `¥${value.toLocaleString("zh-CN")}`;
}

function budgetText(spec: ProcurementSpec) {
  const budget = spec.budget;
  if (budget.kind === "around" && budget.reference !== null) {
    return `约 ${money(budget.reference)}（${money(budget.min ?? 0)}～${money(budget.max ?? 0)}）`;
  }
  if (budget.kind === "range" && budget.min !== null && budget.max !== null) {
    return `${money(budget.min)}～${money(budget.max)}`;
  }
  if (budget.kind === "max" && budget.max !== null) return `${money(budget.max)} 以内`;
  if (budget.kind === "min" && budget.min !== null) return `不低于 ${money(budget.min)}`;
  return "待确认";
}

function StepIcon({ status }: { status: string }) {
  if (status === "running") return <LoaderCircle className="size-3 animate-spin" />;
  if (status === "completed") return <CheckCircle2 className="size-3" />;
  if (status === "failed") return <CircleAlert className="size-3" />;
  if (status === "waiting_user") return <CircleAlert className="size-3" />;
  return <Circle className="size-3" />;
}

export function PurchasePlanPanel({
  plan,
  spec,
  extracting,
  onUpdate,
}: {
  plan: PurchasePlan | null;
  spec: ProcurementSpec | null;
  extracting: boolean;
  onUpdate: (changes: PlanSpecChanges) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [budgetDraft, setBudgetDraft] = useState("");
  const [memoryDraft, setMemoryDraft] = useState("");
  const [useCasesDraft, setUseCasesDraft] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  useEffect(() => {
    if (!spec) return;
    setBudgetDraft(
      spec.budget.max !== null
        ? String(spec.budget.max)
        : spec.budget.reference !== null
          ? String(spec.budget.reference)
          : "",
    );
    const memory = spec.hard_constraints.find((item) => item.key === "memory_gb");
    setMemoryDraft(memory ? String(memory.value) : "");
    setUseCasesDraft(spec.use_cases.map((item) => item.name));
  }, [spec]);

  if (!plan) {
    return (
      <section className="panel p-3.5" aria-label="采购计划">
        <div className="flex items-center gap-2 text-[11px] font-semibold text-[var(--ink)]">
          <ClipboardList className="size-3.5 text-[var(--violet)]" />采购计划
        </div>
        <p className="mt-2.5 rounded-lg border border-dashed border-[var(--line-strong)] bg-[#faf9f5] px-3 py-3 text-[10px] leading-4 text-[var(--muted-foreground)]">
          {extracting
            ? "正在提取需求并创建采购 Plan…"
            : "发送购物需求后，这里会显示采购目标、六步计划、信息缺口和候选推荐。"}
        </p>
      </section>
    );
  }

  const status = PLAN_STATUS[plan.status] ?? PLAN_STATUS.running;
  const activeQuestions = plan.questions.length > 0 ? plan.questions : plan.gaps.filter((gap) => gap.blocking);
  const portabilityValue = spec && typeof spec.facts.portability?.value === "string"
    ? spec.facts.portability.value
    : null;
  const replacementReason = spec && typeof spec.facts.replacement_reason?.value === "string"
    ? spec.facts.replacement_reason.value
    : null;
  const memoryPriorityValue = spec && typeof spec.facts.memory_priority?.value === "string"
    ? spec.facts.memory_priority.value
    : null;

  const toggleUseCase = (name: string) => {
    setUseCasesDraft((current) =>
      current.includes(name) ? current.filter((item) => item !== name) : [...current, name],
    );
  };

  const submitEdit = async () => {
    setSaving(true);
    setEditError(null);
    try {
      const budget = Number(budgetDraft);
      const memory = Number(memoryDraft);
      await onUpdate({
        max_budget: budgetDraft.trim() && Number.isFinite(budget) ? budget : null,
        min_memory_gb: memoryDraft.trim() && Number.isFinite(memory) ? memory : null,
        use_cases: useCasesDraft,
      });
      setEditing(false);
    } catch (cause) {
      setEditError(cause instanceof Error ? cause.message : "更新采购需求失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="panel p-3.5" aria-label="采购计划">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-[11px] font-semibold text-[var(--ink)]">
          <ClipboardList className="size-3.5 text-[var(--violet)]" />采购计划
        </div>
        <span className={`rounded-md px-1.5 py-0.5 text-[9px] font-medium ${status.className}`}>
          {status.label}
        </span>
      </div>

      <p className="mt-2 text-[11px] font-medium leading-5 text-[var(--ink)]">{plan.goal}</p>
      <div className="mt-1 flex items-center gap-2 text-[8.5px] text-[var(--faint)]">
        <span>Plan v{plan.version}</span>
        <span>·</span>
        <span>SPEC v{plan.spec_version}</span>
        {extracting && <span className="text-[var(--violet-strong)]">正在更新…</span>}
      </div>

      {spec && (
        <div className="mt-3 space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[9.5px] font-medium text-[var(--muted-foreground)]">已确认需求</span>
            <button
              type="button"
              onClick={() => setEditing((value) => !value)}
              className="inline-flex items-center gap-1 text-[9px] font-medium text-[var(--violet-strong)]"
            >
              {editing ? <X className="size-2.5" /> : <Pencil className="size-2.5" />}
              {editing ? "取消" : "修改"}
            </button>
          </div>
          {!editing ? (
            <ul className="space-y-1 text-[10px] leading-4 text-[#4b4a55]">
              <li className="flex gap-1.5"><CheckCircle2 className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />预算：{budgetText(spec)}</li>
              <li className="flex gap-1.5"><CheckCircle2 className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />用途：{spec.use_cases.length ? spec.use_cases.map((item) => USE_CASE_OPTIONS.find(([key]) => key === item.name)?.[1] ?? item.name).join("、") : "待确认"}</li>
              {spec.hard_constraints.some((item) => item.key === "memory_gb") && (
                <li className="flex gap-1.5"><CheckCircle2 className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />内存：至少 {String(spec.hard_constraints.find((item) => item.key === "memory_gb")?.value)}GB</li>
              )}
              {portabilityValue && (
                <li className="flex gap-1.5"><CheckCircle2 className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />便携：{portabilityValue === "daily_commute" ? "每天通勤携带" : portabilityValue === "occasional" ? "偶尔携带" : portabilityValue === "not_needed" ? "不做轻便优先" : "固定位置使用"}</li>
              )}
              {memoryPriorityValue && memoryPriorityValue !== "not_needed" && (
                <li className="flex gap-1.5"><CheckCircle2 className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />内存偏好：{memoryPriorityValue === "high" ? "大内存优先" : "一般"}</li>
              )}
              {replacementReason && (
                <li className="flex gap-1.5"><CheckCircle2 className="mt-0.5 size-3 shrink-0 text-[var(--success)]" />换机原因：{replacementReason}</li>
              )}
            </ul>
          ) : (
            <div className="space-y-2 rounded-lg border border-[var(--line)] bg-[#faf9f5] p-2.5 text-[9.5px]">
              <label className="block">最高预算（元）
                <input type="number" min="0" value={budgetDraft} onChange={(event) => setBudgetDraft(event.target.value)} className="mt-1 w-full rounded border border-[var(--line-strong)] bg-white px-2 py-1 text-[10px] outline-none focus:border-[var(--violet)]" />
              </label>
              <label className="block">最低内存（GB）
                <input type="number" min="0" value={memoryDraft} onChange={(event) => setMemoryDraft(event.target.value)} className="mt-1 w-full rounded border border-[var(--line-strong)] bg-white px-2 py-1 text-[10px] outline-none focus:border-[var(--violet)]" />
              </label>
              <div>
                <span>主要用途</span>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {USE_CASE_OPTIONS.map(([key, label]) => (
                    <button type="button" key={key} onClick={() => toggleUseCase(key)} className={`rounded-md border px-2 py-1 text-[9px] ${useCasesDraft.includes(key) ? "border-[var(--violet)] bg-[var(--violet-wash)] text-[var(--violet-strong)]" : "border-[var(--line)] bg-white text-[var(--muted-foreground)]"}`}>
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              {editError && <p role="alert" className="text-[var(--danger)]">{editError}</p>}
              <Button type="button" size="sm" variant="accent" className="w-full" disabled={saving} onClick={() => void submitEdit()}>
                {saving ? <LoaderCircle className="size-3 animate-spin" /> : <Save className="size-3" />}
                保存需求并重新规划
              </Button>
            </div>
          )}
        </div>
      )}

      {activeQuestions.length > 0 && plan.status !== "completed" && (
        <div className="mt-3 rounded-lg border border-[#eadfc9] bg-[#fbf7ee] p-2.5">
          <div className="text-[9.5px] font-medium text-[#76551f]">需要确认 · {activeQuestions.length} 项</div>
          <ul className="mt-1.5 space-y-1.5 text-[9.5px] leading-4 text-[#6b5b3c]">
            {activeQuestions.slice(0, 3).map((gap) => (
              <li key={gap.field} className="flex gap-1.5">
                <span className="shrink-0 rounded bg-white/70 px-1 text-[8px] font-semibold">{gap.priority}</span>
                <span>{gap.question_hint}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {plan.status === "waiting_user" && activeQuestions.length === 0 && (
        <div className="mt-3 rounded-lg border border-[#dcd8f1] bg-[#f6f4fc] px-2.5 py-2 text-[9.5px] leading-4 text-[var(--violet-strong)]">
          采购需求已更新并重新筛选候选。发送“继续推荐”即可生成新的推荐说明。
        </div>
      )}

      <div className="mt-3">
        <div className="mb-1.5 flex items-center justify-between text-[9.5px] font-medium text-[var(--muted-foreground)]">
          <span>执行步骤</span>
          <span>{plan.steps.filter((step) => step.status === "completed").length}/{plan.steps.length}</span>
        </div>
        <ol className="space-y-1.5">
          {plan.steps.map((step) => {
            const statusCopy = STEP_STATUS[step.status] ?? STEP_STATUS.pending;
            return (
              <li key={step.id} className={`flex items-center gap-2 text-[9.5px] ${statusCopy.className}`} title={step.error ?? step.action}>
                <StepIcon status={step.status} />
                <span className="min-w-0 flex-1">{STEP_LABELS[step.action] ?? step.action}</span>
                <span className="text-[8px] text-[var(--faint)]">{statusCopy.label}</span>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="mt-3 grid grid-cols-3 gap-1.5 text-center">
        {([
          ["orders", "历史订单"],
          ["browsing_history", "浏览记录"],
          ["cart", "购物车"],
        ] as const).map(([key, label]) => {
          const ref = plan.context_refs[key];
          const text = ref?.status === "ready" ? `${String(ref.summary.count ?? 0)} 条` : ref?.status === "empty" ? "无匹配" : ref?.status === "failed" ? "查询失败" : "未查询";
          return (
            <div key={key} className="rounded-md border border-[var(--line)] bg-[#faf9f5] px-1.5 py-1.5">
              <div className="text-[8px] text-[var(--faint)]">{label}</div>
              <div className="mt-0.5 text-[9px] font-medium text-[var(--ink)]">{text}</div>
            </div>
          );
        })}
      </div>

      {plan.recommendation_trace && (
        <div className="mt-3 space-y-2.5">
          <div className="rounded-lg border border-[var(--line)] bg-[#faf9f5] p-2.5">
            <div className="flex items-center gap-1.5 text-[9.5px] font-medium text-[var(--ink)]">
              <Search className="size-3 text-[var(--violet)]" />搜索执行记录
            </div>
            <details className="mt-1.5" open>
              <summary className="cursor-pointer text-[8.5px] text-[var(--muted-foreground)]">
                模型生成的 Tool Arguments JSON
              </summary>
              <pre className="mt-1 max-h-32 overflow-auto rounded bg-[#24222c] p-2 font-mono text-[8px] leading-4 text-[#ebe8f5]">{JSON.stringify(plan.recommendation_trace.generated_arguments, null, 2)}</pre>
            </details>
            <details className="mt-1.5">
              <summary className="cursor-pointer text-[8.5px] text-[var(--muted-foreground)]">
                最终业务接口参数
              </summary>
              <pre className="mt-1 max-h-32 overflow-auto rounded bg-[#efede7] p-2 font-mono text-[8px] leading-4 text-[#4d4a58]">{JSON.stringify(plan.recommendation_trace.business_params, null, 2)}</pre>
            </details>
            {plan.recommendation_trace.validation_notes.length > 0 && (
              <ul className="mt-2 space-y-1 text-[8.5px] leading-4 text-[#8c641f]">
                {plan.recommendation_trace.validation_notes.slice(0, 4).map((note) => (
                  <li key={note}>• {note}</li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between text-[9.5px] font-medium text-[var(--muted-foreground)]">
              <span>业务接口原始候选</span>
              <span>{plan.recommendation_trace.raw_candidates.length} 款</span>
            </div>
            {plan.recommendation_trace.raw_candidates.length > 0 ? (
              <div className="max-h-60 space-y-1.5 overflow-y-auto pr-0.5">
                {plan.recommendation_trace.raw_candidates.map((item) => {
                  const eligible = plan.recommendation_trace?.eligible_candidates.some((candidate) => candidate.sku === item.sku);
                  return (
                    <div key={item.sku} className={`rounded-lg border px-2.5 py-2 ${eligible ? "border-[var(--line)] bg-white" : "border-[var(--danger-line)] bg-[#fdf6f4]"}`}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[9.5px] font-semibold text-[var(--ink)]">{item.name}</span>
                        <strong className="shrink-0 text-[9.5px] tabular-nums">{money(item.price)}</strong>
                      </div>
                      <div className="mt-1 text-[8px] text-[var(--muted-foreground)]">
                        {[item.sku, item.memory_gb ? `${item.memory_gb}GB` : "", item.weight_kg ? `${item.weight_kg}kg` : "", item.gpu].filter(Boolean).join(" · ")}
                      </div>
                      <div className={`mt-1 text-[8px] ${eligible ? "text-[var(--success)]" : "text-[var(--danger)]"}`}>
                        {eligible ? "通过硬约束，进入模型筛选" : "未通过硬约束，仅保留在原始记录"}
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="rounded-lg border border-dashed border-[var(--line-strong)] bg-[#faf9f5] px-2.5 py-2 text-[9.5px] text-[var(--muted-foreground)]">业务接口没有返回符合搜索参数的候选商品。</p>
            )}
          </div>

          {plan.recommendation_trace.final_recommendations.length > 0 && (
            <div>
              <div className="mb-1.5 flex items-center justify-between text-[9.5px] font-medium text-[var(--muted-foreground)]">
                <span className="inline-flex items-center gap-1"><Sparkles className="size-3 text-[var(--violet)]" />最终推荐结果</span>
                <span>{plan.recommendation_trace.final_recommendations.length} 款</span>
              </div>
              <div className="space-y-1.5">
                {plan.recommendation_trace.final_recommendations.map((item) => (
                  <div key={item.sku} className="rounded-lg border border-[#cfc8ef] bg-[#f7f5fd] px-2.5 py-2">
                    <div className="text-[9.5px] font-semibold text-[var(--ink)]">{item.rank}. {item.name}</div>
                    <div className="mt-1 font-mono text-[8px] text-[var(--faint)]">{item.sku}</div>
                    {item.reason && <p className="mt-1 text-[8.5px] leading-4 text-[#504779]">理由：{item.reason}</p>}
                    {item.tradeoffs && <p className="mt-0.5 text-[8.5px] leading-4 text-[#76551f]">取舍：{item.tradeoffs}</p>}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {plan.status === "failed" && (
        <div className="mt-3 rounded-lg border border-[var(--danger-line)] bg-[var(--danger-bg)] px-2.5 py-2 text-[9.5px] leading-4 text-[var(--danger)]">
          采购计划保留了已确认需求，发送“继续推荐”可重试当前步骤。
        </div>
      )}
    </section>
  );
}
