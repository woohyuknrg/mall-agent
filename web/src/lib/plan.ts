import type { ProcurementSpec } from "./procurement-spec";

export type PlanStatus = "running" | "waiting_user" | "completed" | "failed" | "cancelled";
export type PlanStepStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "skipped"
  | "waiting_user"
  | "invalidated";

export interface PlanSuccessCriterion {
  id: string;
  text: string;
  passed: boolean;
}

export interface PlanContextRef {
  status: "pending" | "ready" | "empty" | "failed" | "stale";
  cache_key: string | null;
  fetched_at: string | null;
  expires_at: string | null;
  summary: Record<string, unknown>;
  error: string | null;
}

export interface PlanStep {
  id: string;
  action: string;
  depends_on: string[];
  status: PlanStepStatus;
  input_fingerprint: string | null;
  output_ref: string | null;
  attempts: number;
  error: string | null;
  updated_at: string | null;
}

export interface PlanCheckpoint {
  id: string;
  text: string;
  status: "passed" | "failed" | "unknown";
  blocking: boolean;
  evidence: string;
}

export interface PlanCorrection {
  code: string;
  trigger: string;
  action: string;
  resolved: boolean;
  created_at: string;
}

export interface PlanChoice {
  selected_action: string;
  allowed_actions: string[];
  reason: string;
}

export interface SpecGap {
  field: string;
  label: string;
  priority: "P0" | "P1" | "P2";
  blocking: boolean;
  resolution: string;
  reason: string;
  question_hint: string;
}

export interface PlanCandidate {
  sku: string;
  name: string;
  brand: string;
  category: string;
  price: number;
  stock: number;
  color: string;
  memory_size: string;
  screen_size: string;
  network: string;
  memory_gb: number;
  gpu: string;
  cpu: string;
  storage: string;
  screen_inches: number;
  weight_kg: number;
  battery_hours: number;
  use_cases: string[];
  highlights: string[];
  tags: string[];
  sources: string[];
}

export interface PlanRecommendation {
  primary_sku: string;
  alternative_skus: string[];
  rationale: string;
}

export interface RecommendationItem {
  rank: number;
  sku: string;
  name: string;
  reason: string;
  tradeoffs: string;
}

export interface RecommendationTrace {
  run_id: string;
  plan_id: string;
  conversation_id: string;
  user_id: string;
  spec_version: number;
  status: "searching" | "candidates_ready" | "completed" | "failed";
  generated_arguments: Record<string, unknown>;
  validated_arguments: Record<string, unknown>;
  business_params: Record<string, unknown>;
  validation_notes: string[];
  raw_candidates: PlanCandidate[];
  eligible_candidates: PlanCandidate[];
  final_recommendations: RecommendationItem[];
  recommendation_text: string;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface PurchasePlan {
  plan_id: string;
  conversation_id: string;
  user_id: string;
  status: PlanStatus;
  version: number;
  goal: string;
  category: string | null;
  success_criteria: PlanSuccessCriterion[];
  spec_version: number;
  context_refs: Record<string, PlanContextRef>;
  choice: PlanChoice;
  steps: PlanStep[];
  checkpoints: PlanCheckpoint[];
  corrections: PlanCorrection[];
  gaps: SpecGap[];
  questions: SpecGap[];
  candidates: PlanCandidate[];
  recommendation: PlanRecommendation | null;
  recommendation_trace?: RecommendationTrace | null;
  current_step: string;
  created_at: string;
  updated_at: string;
}

export interface PlanStateResponse {
  plan: PurchasePlan;
  spec: ProcurementSpec;
}

export interface PlanSpecChanges {
  max_budget?: number | null;
  min_memory_gb?: number | null;
  use_cases?: string[] | null;
}

export function isPurchasePlan(value: unknown): value is PurchasePlan {
  if (!value || typeof value !== "object") return false;
  const plan = value as Partial<PurchasePlan>;
  return (
    typeof plan.plan_id === "string" &&
    typeof plan.conversation_id === "string" &&
    typeof plan.goal === "string" &&
    typeof plan.version === "number" &&
    Array.isArray(plan.steps) &&
    Array.isArray(plan.checkpoints) &&
    Array.isArray(plan.candidates)
  );
}
