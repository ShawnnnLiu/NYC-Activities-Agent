export const eligibilityLabels = {
  student: "Student",
  nyc_resident: "NYC resident",
  idnyc: "IDNYC",
  library_card: "Library card",
  senior: "Senior",
} as const;

export type Eligibility = keyof typeof eligibilityLabels;
export const ageBandLabels = {
  unknown: "Not specified",
  under_18: "Under 18",
  "18_to_20": "18–20",
  "21_plus": "21 or older",
} as const;
export type AgeBand = keyof typeof ageBandLabels;
export type BudgetScope = "group" | "per_person";
export type BudgetPeriod = "trip" | "per_day";

type TimeWindow = { start_min: number; end_min: number };
type Category =
  | "museum" | "art" | "music" | "theater" | "comedy" | "film" | "outdoors"
  | "tour_talk" | "market_food" | "family" | "fitness" | "sports" | "festival"
  | "nightlife" | "other";

export interface Constraints {
  dates: string[];
  windows: Record<string, TimeWindow>;
  start: { text: string; neighborhood_id: string } | null;
  budget_cents: number | null;
  budget_no_limit: boolean;
  currency: "USD";
  party_size: number;
  budget_scope: BudgetScope | null;
  budget_period: BudgetPeriod;
  meal_allowance_cents: number | null;
  reserve_cents: number;
  max_walk_min: number;
  must_do: string[];
  eligibility: Eligibility[];
  age_band: AgeBand;
  interests: string[];
  include_nightlife: boolean;
  pace: "normal" | "relaxed" | "packed";
  avoid_categories: Category[];
  prefer_categories: Category[];
}

// These interfaces describe the response fields read by the workspace.
export interface Price {
  planning_cents: number | null;
  list_cents: number | null;
  max_cents: number | null;
  final_cents: number | null;
  total_cents: number | null;
  fees_cents: number;
  applied_discount_cents: number | null;
  applied_rule: { id: number; label: string } | null;
  potential_final_cents: number | null;
  potential_rule: { id: number; label: string; advance_step: string } | null;
  counted_notes: string[];
  conditions: string[];
  source_url: string | null;
  verified_at: string | null;
  found_at: string | null;
  as_of: string | null;
  basis: string | null;
  note: string | null;
  ticket_type?: string | null;
  status: "verified" | "estimated" | "range" | "unknown";
  quantity: number;
}

export interface SlotOption {
  candidate_id: string;
  title: string;
  category: Category;
  neighborhood: string;
  address?: string | null;
  start_min: number | null;
  end_min: number | null;
  price: Price;
  source_url: string;
  swap_safe: boolean;
  blocked_by: "schedule" | "budget" | "duplicate" | null;
  over_budget_cents: number | null;
  delta: { price_cents: number | null; fare_cents: number; travel_min: number } | null;
}

export interface SwapRequest {
  date: string;
  slot_id: string;
  candidate_id: string;
  plan_version: number;
}

export interface Leg {
  from_id: string;
  to_id: string;
  mode: "walk" | "transit";
  depart_min: number;
  minutes: number;
  fare_cents: number;
  period: "day" | "late";
  estimated: boolean;
}

export interface Day {
  date: string;
  status: "valid" | "partial" | "empty";
  window: TimeWindow;
  subtotal_cents: number;
  limit_cents: number | null;
  slots: { slot_id: string; selected: string; options: SlotOption[] }[];
  legs: Leg[];
  note: string | null;
  relax: { constraint: string; detail: string }[];
}

export interface Budget {
  limit_cents: number | null;
  admissions_cents: number;
  transport_cents: number;
  total_cents: number;
  remaining_cents: number | null;
  potential_savings_cents: number;
  unknown_price_items: number;
  meals_cents: number;
  reserve_cents: number;
  status: "verified" | "estimated" | "unverified" | "over_limit" | "no_limit";
  status_reason: string;
  terms: {
    text: string;
    excluded: string[];
    amount_cents: number | null;
    scope: BudgetScope;
    period: BudgetPeriod;
    party_size: number;
    meal_allowance_cents: number | null;
    reserve_cents: number;
  } | null;
}

export interface Plan {
  plan_id: string;
  version: number;
  status: "valid" | "partial";
  budget: Budget;
  warnings: string[];
  days: Day[];
}

export type Outcome = "valid_plan" | "partial_plan" | "clarify" | "answer" | "refusal" | "emergency" | "crisis" | "error";

export interface StepEvent {
  seq: number;
  kind: string;
  tool?: string | null;
  label: string;
  status: string;
  detail?: Record<string, unknown> | null;
  duration_ms?: number | null;
}

export interface Turn {
  id: string;
  role: "user" | "agent";
  text: string;
  outcome: Outcome | null;
  events: StepEvent[];
}

export interface SessionState {
  constraints: Constraints;
  preferences: string[];
  plan: Plan | null;
}

export interface Session extends SessionState {
  session_id: string;
  profile_id: string | null;
  turns: Turn[];
}

export interface MessageResponse extends SessionState {
  turn_id: string;
  text: string;
  outcome: Outcome;
  events: StepEvent[];
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly detail?: unknown) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const body: { detail?: unknown } = await response.json().catch(() => ({}));
    const detail = typeof body.detail === "string" ? body.detail : null;
    throw new ApiError(detail ?? `The request failed (HTTP ${response.status}).`, response.status, body.detail);
  }
  return response.json() as Promise<T>;
}

const sessionPath = (id: string) => `/api/sessions/${encodeURIComponent(id)}`;

export interface ProfileSummary {
  id: string;
  display_name: string;
  updated_at: string;
}

export interface Profile extends ProfileSummary {
  flags: Eligibility[];
  age_band: AgeBand;
  home_text: string | null;
  home_neighborhood_id: string | null;
  interests: string[];
  visited: string[];
  disliked: string[];
}

export type ProfileUpdates = Partial<Pick<Profile, "flags" | "age_band" | "home_text" | "home_neighborhood_id" | "interests">> & {
  add_flags?: Eligibility[];
  remove_flags?: Eligibility[];
  add_interests?: string[];
  remove_interests?: string[];
};

const profilePath = (id: string) => `/api/profiles/${encodeURIComponent(id)}`;
export const listProfiles = (signal?: AbortSignal) =>
  request<{ profiles: ProfileSummary[] }>("/api/profiles", { signal });
export const getProfile = (id: string, signal?: AbortSignal) =>
  request<Profile>(profilePath(id), { signal });
export const putProfile = (id: string, body: { display_name?: string; updates?: ProfileUpdates }) =>
  request<Profile>(profilePath(id), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
export const deleteProfile = (id: string) =>
  request<{ deleted: string }>(profilePath(id), { method: "DELETE" });

export const createSession = (profileId: string | null = null) =>
  request<Pick<Session, "session_id" | "profile_id">>("/api/sessions", profileId ? {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ profile_id: profileId }),
  } : { method: "POST" });
export const getSession = (id: string, signal?: AbortSignal) =>
  request<Session>(sessionPath(id), { signal });
export const postMessage = (id: string, text: string) =>
  request<MessageResponse>(`${sessionPath(id)}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });

export const postSwap = (id: string, swap: SwapRequest) =>
  request<{ plan: Plan; warnings: string[] }>(`${sessionPath(id)}/swap`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(swap),
  });
