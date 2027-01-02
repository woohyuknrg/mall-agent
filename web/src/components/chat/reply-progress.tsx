import { useEffect, useState } from "react";
import { CheckCircle2, ChevronRight, CircleAlert, LoaderCircle } from "lucide-react";

import type { ReplyPhase, ToolStep } from "@/lib/chat-stream";

function StepList({ steps }: { steps: ToolStep[] }) {
  return (
    <ol className="space-y-1.5 text-[11.5px] leading-5 text-[var(--muted-foreground)]">
      {steps.map((step) => (
        <li key={step.id} className="flex items-start gap-2" title={step.tool}>
          {step.status === "running" ? (
            <LoaderCircle className="mt-[3px] size-3.5 shrink-0 animate-spin text-[var(--violet)]" />
          ) : step.status === "failed" ? (
            <CircleAlert className="mt-[3px] size-3.5 shrink-0 text-[var(--danger)]" />
          ) : (
            <CheckCircle2 className="mt-[3px] size-3.5 shrink-0 text-[var(--success)]" />
          )}
          <span className="break-words">{step.text}</span>
        </li>
      ))}
    </ol>
  );
}

export function ReplyProgress({
  steps,
  streaming,
  hasText,
  phase,
}: {
  steps?: ToolStep[];
  streaming: boolean;
  hasText: boolean;
  phase?: ReplyPhase | null;
}) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!streaming) return;
    const start = Date.now();
    const timer = window.setInterval(() => {
      setSeconds(Math.floor((Date.now() - start) / 1000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [streaming]);

  if (!streaming) {
    if (!steps?.length) return null;
    const failed = steps.filter((step) => step.status === "failed").length;
    return (
      <details className="group mb-2 border-b border-[var(--line)] pb-2">
        <summary className="flex cursor-pointer list-none items-center gap-1.5 text-[11px] text-[var(--muted-foreground)] hover:text-[var(--violet)]">
          <ChevronRight className="size-3.5 group-open:rotate-90" />
          导购步骤 · {steps.length}
          {failed > 0 && <span className="text-[var(--danger)]">{failed} 项失败</span>}
        </summary>
        <div className="pt-1.5"><StepList steps={steps} /></div>
      </details>
    );
  }

  const running = steps?.some((step) => step.status === "running");
  const label = phase === "extracting_spec"
    ? "正在提取并保存采购 SPEC"
    : phase === "planning"
      ? "正在核对采购计划与信息缺口"
      : running
        ? "正在查询模拟商城"
        : hasText
          ? "正在生成回复"
          : phase === "generating" && !steps?.length
            ? "正在根据 SPEC 与候选组织建议"
            : steps?.length
              ? "正在整理查询结果"
              : "正在发送消息";
  return (
    <div className={hasText ? "mb-2 space-y-1.5 border-b border-[var(--line)] pb-2" : "space-y-1.5"}>
      {steps && steps.length > 0 && <StepList steps={steps} />}
      <div className="flex items-center gap-2 text-[11.5px] leading-5 text-[var(--muted-foreground)]">
        {!running && <LoaderCircle className="size-3.5 animate-spin text-[var(--violet)]" />}
        {label}
        <span aria-hidden="true" className="text-[10px] tabular-nums text-[var(--faint)]">
          {seconds} 秒
        </span>
      </div>
    </div>
  );
}
