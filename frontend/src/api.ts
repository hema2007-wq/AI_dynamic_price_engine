// Typed client for the FastAPI backend (backend/app/api.py). Every type
// here mirrors a Pydantic model in backend/app/schemas.py -- no dashboard
// value is hardcoded, per FR-14's consequence: it all comes from a real
// endpoint call.

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

const TOKEN_STORAGE_KEY = "cdc_operator_token";

export function getOperatorToken(): string {
  return localStorage.getItem(TOKEN_STORAGE_KEY) ?? "";
}

export function setOperatorToken(token: string): void {
  localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export interface PriceGridItem {
  sku_id: number;
  sku_code: string;
  location_id: number;
  category: string;
  base_price: number;
  current_price: number;
  is_control_group: boolean;
  last_price_change_date: string | null;
}

export interface Proposal {
  id: number;
  sku_id: number;
  sku_code: string;
  cycle_date: string;
  current_price: number;
  candidate_price: number;
  final_price: number;
  elasticity_point: number;
  elasticity_ci_low: number;
  elasticity_ci_high: number;
  forecast_p50: number;
  guardrail_breach_reasons: string;
  suppressed_min_interval: boolean;
  context_degraded: boolean;
  route: string;
  routing_reason: string;
  rationale_text: string;
  rationale_source: string;
  status: string;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
}

export interface ForecastOut {
  sku_id: number;
  location_id: number;
  horizon_days: number;
  as_of_date: string;
  forecast_date: string;
  p10: number;
  p50: number;
  p90: number;
  wape: number | null;
  pinball_loss: number | null;
  n_train_obs: number;
  n_holdout_obs: number;
}

export interface ElasticityOut {
  sku_id: number;
  point_estimate: number;
  ci_low: number;
  ci_high: number;
  n_obs: number;
  is_fallback: boolean;
  fallback_level: string | null;
  fallback_note: string | null;
}

export interface DemandCurvePoint {
  price: number;
  predicted_quantity: number;
}

export interface DemandCurveOut {
  sku_id: number;
  current_price: number;
  points: DemandCurvePoint[];
}

export interface GuardrailConfig {
  floor_pct: number;
  ceiling_pct: number;
  max_change_pct: number;
  min_interval_days: number;
  rounding_endings: string;
  auto_apply_max_impact_pct: number;
  auto_apply_max_confidence_width: number;
}

export interface AuditLogEntryOut {
  id: number;
  sku_id: number | null;
  proposal_id: number | null;
  cycle_date: string | null;
  event_type: string;
  detail: string;
  created_at: string;
}

export interface OutcomeMetrics {
  revenue_lift: {
    treatment_realized_revenue: number;
    treatment_counterfactual_revenue: number;
    lift_pct: number | null;
    control_realized_revenue: number;
    n_treatment_skus: number;
    n_control_skus: number;
    sampled: boolean;
  };
  forecast_accuracy: {
    mean_wape: number | null;
    mean_pinball_loss: number | null;
    n_skus: number;
    sampled: boolean;
  };
  elasticity_stability: {
    mean_std: number | null;
    max_abs_delta: number | null;
    n_skus_tracked: number;
  };
  routing: {
    auto_apply_rate: number | null;
    override_rate: number | null;
    n_proposals: number;
  };
  decision_latency: {
    p50_seconds: number | null;
    p90_seconds: number | null;
    n_decided: number;
  };
  computed_at: string;
}

export interface ReplayStatus {
  is_running: boolean;
  is_finished: boolean;
  current_index: number;
  total_ticks: number;
  speed: number;
}

class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, options: RequestInit = {}, auth = false): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((options.headers as Record<string, string>) ?? {}),
  };
  if (auth) {
    headers["Authorization"] = `Bearer ${getOperatorToken()}`;
  }
  const resp = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = body.detail ?? detail;
    } catch {
      // ignore
    }
    throw new ApiError(resp.status, detail);
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

export const api = {
  health: () => request<{ status: string }>("/health"),
  listPrices: () => request<PriceGridItem[]>("/prices"),
  listProposals: (status?: string) =>
    request<Proposal[]>(`/proposals${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  getForecast: (skuId: number) => request<ForecastOut>(`/skus/${skuId}/forecast`),
  getElasticity: (skuId: number) => request<ElasticityOut>(`/skus/${skuId}/elasticity`),
  getDemandCurve: (skuId: number, nPoints = 9) =>
    request<DemandCurveOut>(`/skus/${skuId}/demand-curve?n_points=${nPoints}`),
  getGuardrailConfig: () => request<GuardrailConfig>("/guardrail-config"),
  updateGuardrailConfig: (patch: Partial<GuardrailConfig>) =>
    request<GuardrailConfig>("/guardrail-config", { method: "PUT", body: JSON.stringify(patch) }, true),
  approveProposal: (id: number) => request<Proposal>(`/proposals/${id}/approve`, { method: "POST" }, true),
  rejectProposal: (id: number) => request<Proposal>(`/proposals/${id}/reject`, { method: "POST" }, true),
  overrideProposal: (id: number, overridePrice: number) =>
    request<Proposal>(
      `/proposals/${id}/override`,
      { method: "POST", body: JSON.stringify({ override_price: overridePrice }) },
      true,
    ),
  bulkAction: (proposalIds: number[], action: "approve" | "reject") =>
    request<{ results: Record<string, string> }>(
      "/proposals/bulk-action",
      { method: "POST", body: JSON.stringify({ proposal_ids: proposalIds, action }) },
      true,
    ),
  listAuditLog: (skuId?: number, limit = 100) =>
    request<AuditLogEntryOut[]>(
      `/audit-log?limit=${limit}${skuId !== undefined ? `&sku_id=${skuId}` : ""}`,
    ),
  getOutcomeMetrics: () => request<OutcomeMetrics>("/metrics/outcome"),
  getReplayStatus: () => request<ReplayStatus>("/replay/status"),
  replayStart: () => request<ReplayStatus>("/replay/start", { method: "POST" }, true),
  replayPause: () => request<ReplayStatus>("/replay/pause", { method: "POST" }, true),
  replayResume: () => request<ReplayStatus>("/replay/resume", { method: "POST" }, true),
  replayReset: () => request<ReplayStatus>("/replay/reset", { method: "POST" }, true),
  assignControlGroup: () =>
    request<{ control_group_sku_ids: number[]; count: number }>(
      "/admin/assign-control-group",
      { method: "POST" },
      true,
    ),
};

export function wsUrl(): string {
  const url = new URL(API_BASE);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.pathname = "/ws/events";
  return url.toString();
}

export { ApiError };
