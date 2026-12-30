import type { OrderPreview } from "./orders";

export interface ToolStep {
  order_preview?: OrderPreview | null;
  id: number;
  tool: string;
  status: "running" | "completed" | "failed";
  text: string;
}

export function isToolStep(value: unknown): value is ToolStep {
  if (!value || typeof value !== "object") return false;
  const step = value as Partial<ToolStep>;
  return Number.isInteger(step.id) && typeof step.tool === "string" &&
    typeof step.text === "string" &&
    (step.status === "running" || step.status === "completed" || step.status === "failed");
}

interface ChatReply {
  conversation_id: string;
  title: string;
  output: string;
  tools_used: string[];
  steps: ToolStep[];
}

export async function readChatStream(
  response: Response,
  onUpdate: (text: string, steps: ToolStep[]) => void,
): Promise<ChatReply> {
  if (!response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw new Error("未收到导购回复流，请检查服务版本");
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let output = "";
  let steps: ToolStep[] = [];
  try {
    onUpdate(output, steps);
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw new Error("回复传输中断，请重新发送");

      // Network chunks can split a UTF-8 character or contain several SSE events.
      const frames = (buffer + value).split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/);
        const event = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
        const data = lines.filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5)).join("\n");
        if (!data) continue;
        const payload = JSON.parse(data);
        if (event === "error") {
          throw new Error(payload.detail || "生成回复失败，请重试");
        }
        if (event === "step" && isToolStep(payload)) {
          steps = steps.some((step) => step.id === payload.id)
            ? steps.map((step) => step.id === payload.id ? payload : step)
            : [...steps, payload];
          onUpdate(output, steps);
        }
        if (event === "delta" && typeof payload.text === "string") {
          output += payload.text;
          onUpdate(output, steps);
        }
        if (event === "done") {
          const finalOutput = payload.output ?? output;
          if (
            typeof payload.conversation_id !== "string" ||
            typeof payload.title !== "string" ||
            typeof finalOutput !== "string" ||
            !finalOutput.trim()
          ) {
            throw new Error("导购回复为空或格式不正确，请重试");
          }
          return {
            conversation_id: payload.conversation_id,
            title: payload.title,
            output: finalOutput,
            steps,
            tools_used: Array.isArray(payload.tools_used)
              ? payload.tools_used.filter((tool: unknown) => typeof tool === "string")
              : [],
          };
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
