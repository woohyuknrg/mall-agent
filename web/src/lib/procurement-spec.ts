export type SpecOrigin = "confirmed" | "inferred" | "missing";
export type SpecConstraint = "hard" | "soft" | "unknown";

export interface BudgetSpec {
  kind: "around" | "range" | "max" | "min" | "unspecified";
  currency: string;
  reference: number | null;
  min: number | null;
  max: number | null;
  constraint: SpecConstraint;
  origin: SpecOrigin;
  source_turn: number | null;
  source_text: string;
}

export interface UseCaseRequirement {
  name: string;
  priority: "primary" | "secondary";
  constraint: "hard" | "soft";
  origin: "confirmed" | "inferred";
  source_turn: number | null;
  source_text: string;
}

export interface BrandPreference {
  include: string[];
  exclude: string[];
  mode: "strict" | "preferred" | "excluded" | "any";
  origin: SpecOrigin;
  source_turn: number | null;
  source_text: string;
}

export interface AttributeConstraint {
  key: "memory_gb" | "gpu" | "screen_inches" | "weight_kg" | "battery_hours";
  operator: ">=" | "<=" | "==" | "contains";
  value: number | string;
  priority: "high" | "medium" | "low";
  constraint: "hard" | "soft";
  origin: "confirmed" | "inferred";
  source_turn: number | null;
  source_text: string;
}

export interface SpecAttribute {
  key: string;
  label: string;
  value_type: "enum" | "number" | "text";
  options: string[];
  required: boolean;
  unit: string | null;
  value: string | number | null;
  constraint: SpecConstraint;
  origin: SpecOrigin;
  source_turn: number | null;
  source_text: string;
}

export interface SpecFact {
  value: unknown;
  status: "confirmed" | "pending_confirmation" | "unknown" | "conflict";
  source: string;
  evidence: string;
  updated_at: string;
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

export interface ProcurementSpec {
  spec_id: string;
  conversation_id: string;
  version: number;
  turn: number;
  category: string | null;
  quantity: number | null;
  budget: BudgetSpec;
  use_cases: UseCaseRequirement[];
  brand_preferences: BrandPreference;
  attributes: SpecAttribute[];
  facts: Record<string, SpecFact>;
  gaps: SpecGap[];
  conflicts: Array<Record<string, unknown>>;
  hard_constraints: AttributeConstraint[];
  soft_preferences: AttributeConstraint[];
  missing: string[];
  updated_at: string;
}

export function isProcurementSpec(value: unknown): value is ProcurementSpec {
  if (!value || typeof value !== "object") return false;
  const spec = value as Partial<ProcurementSpec>;
  return (
    typeof spec.spec_id === "string" &&
    typeof spec.conversation_id === "string" &&
    Number.isInteger(spec.version) &&
    Number.isInteger(spec.turn) &&
    !!spec.budget &&
    typeof spec.budget === "object" &&
    Array.isArray(spec.use_cases) &&
    !!spec.brand_preferences &&
    typeof spec.brand_preferences === "object" &&
    Array.isArray(spec.attributes) &&
    !!spec.facts &&
    typeof spec.facts === "object" &&
    Array.isArray(spec.gaps) &&
    Array.isArray(spec.conflicts) &&
    Array.isArray(spec.hard_constraints) &&
    Array.isArray(spec.soft_preferences) &&
    Array.isArray(spec.missing)
  );
}
