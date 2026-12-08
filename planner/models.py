import datetime
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Category = Literal[
    "museum",
    "art",
    "music",
    "theater",
    "comedy",
    "film",
    "outdoors",
    "tour_talk",
    "market_food",
    "family",
    "fitness",
    "sports",
    "festival",
    "nightlife",
    "other",
]
CATEGORIES = get_args(Category)

AgeBand = Literal["unknown", "under_18", "18_to_20", "21_plus"]
EligibilityFlag = Literal["student", "idnyc", "library_card", "nyc_resident", "senior"]

MINUTES_IN_TWO_DAYS = 2880
NAMED_STOP_MAX_LENGTH = 100

Interest = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
NamedStop = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NAMED_STOP_MAX_LENGTH)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TimeWindow(Contract):
    start_min: int = Field(ge=0, le=MINUTES_IN_TWO_DAYS)
    end_min: int = Field(ge=0, le=MINUTES_IN_TWO_DAYS)

    @model_validator(mode="after")
    def end_after_start(self):
        if self.end_min <= self.start_min:
            raise ValueError("end_min must be after start_min")
        return self


class SearchEventsRequest(Contract):
    date: datetime.date
    window: TimeWindow
    start_neighborhood_id: str
    max_price_cents: int | None = Field(default=None, ge=0)
    interests: list[Interest] = Field(default_factory=list, max_length=10)
    age_band: AgeBand = "unknown"
    include_nightlife: bool = False
    exclude_ids: list[str] = Field(default_factory=list)
    exclude_categories: list[Category] = Field(default_factory=list)
    named_titles: list[str] = Field(default_factory=list, max_length=50)
    limit: int = Field(default=60, ge=1, le=200)


class AppliedRule(Contract):
    id: int
    label: str


class PotentialRule(Contract):
    id: int
    label: str
    advance_step: str


PriceStatus = Literal["verified", "estimated", "range", "unknown"]


class Price(Contract):
    """Amounts are integer cents. `final_cents` is one ticket for the user; `total_cents` covers the whole party."""

    list_cents: int | None
    applied_discount_cents: int | None
    applied_rule: AppliedRule | None
    final_cents: int | None
    potential_discount_cents: int | None
    potential_final_cents: int | None
    potential_rule: PotentialRule | None
    is_from_price: bool
    note: str | None
    source_url: str | None
    as_of: datetime.date | None
    # verified: an applicable sourced price confirmed recently. estimated: sourced but stale or not found on the latest check.
    # range: only a low and high price, no applicable ticket. unknown: no usable amount, never counted as free.
    status: PriceStatus = "unknown"
    quantity: int = Field(default=1, ge=1)
    fees_cents: int = Field(default=0, ge=0)
    max_cents: int | None = None
    total_cents: int | None = None
    planning_cents: int | None = None
    basis: str | None = None
    ticket_type: str | None = None
    verified_at: str | None = None
    found_at: str | None = None
    counted_notes: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)


class TimedPrice(Contract):
    start_min: int = Field(ge=0, le=MINUTES_IN_TWO_DAYS)
    end_min: int = Field(ge=0, le=MINUTES_IN_TWO_DAYS)
    price: Price


class Candidate(Contract):
    candidate_id: str
    kind: Literal["fixed", "open"]
    title: str
    category: Category
    neighborhood_id: str
    neighborhood: str
    address: str | None = None
    available: TimeWindow
    duration_min: int = Field(gt=0)
    min_age: int | None
    score: float
    closest_interest: str | None
    price: Price | None = None
    prices_by_start: list[TimedPrice] = Field(default_factory=list)
    image_url: str | None = None
    source: str
    source_url: str
    as_of: datetime.date


class SearchEventsResult(Contract):
    candidates: list[Candidate]
    ranking: Literal["embedding", "keyword", "category_round_robin", "none"]
    filter_counts: dict[str, int]
    store_as_of: datetime.date | None


Pace = Literal["relaxed", "normal", "packed"]
Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DayStatus = Literal["valid", "partial", "empty"]
Outcome = Literal["valid_plan", "partial_plan", "clarify", "answer", "refusal", "emergency", "crisis", "error"]


class StartPlace(Contract):
    text: str
    neighborhood_id: str


BudgetScope = Literal["group", "per_person"]
BudgetPeriod = Literal["trip", "per_day"]


class Constraints(Contract):
    dates: list[datetime.date] = Field(default_factory=list, max_length=3)
    windows: dict[datetime.date, TimeWindow] = Field(default_factory=dict)
    start: StartPlace | None = None
    # The amount the user stated, in cents, read with the scope and period below.
    budget_cents: int | None = Field(default=None, ge=0)
    budget_no_limit: bool = False
    strict_budget: bool = False
    currency: Literal["USD"] = "USD"
    party_size: int = Field(default=1, ge=1, le=10)
    # None until the user says whether the amount is shared, which matters only for a party of two or more.
    budget_scope: BudgetScope | None = None
    budget_period: BudgetPeriod = "trip"
    # Optional food money per person per date, counted inside the limit only when the user asks for it.
    meal_allowance_cents: int | None = Field(default=None, ge=0)
    reserve_cents: int = Field(default=0, ge=0)
    max_walk_min: int = Field(default=20, ge=5, le=60)
    must_do: list[NamedStop] = Field(default_factory=list, max_length=5)
    eligibility: list[EligibilityFlag] = Field(default_factory=list)
    age_band: AgeBand = "unknown"
    interests: list[Interest] = Field(default_factory=list, max_length=10)
    include_nightlife: bool = False
    pace: Pace = "normal"
    avoid_categories: list[Category] = Field(default_factory=list)
    prefer_categories: list[Category] = Field(default_factory=list)
    # The free hours the user last stated, kept even when no date is known yet, so a later date picks them up.
    stated_window: TimeWindow | None = None
    accessibility_needs: bool = False


class GuardResult(Contract):
    reason: str
    safety: Literal["ok", "emergency", "self_harm", "injection", "unsafe"]
    route: Literal["plan", "question", "greeting", "booking", "other_place", "out_of_scope"]


class DateMention(Contract):
    iso: str
    weekday: Weekday | None
    phrase: str


class ClockWindow(Contract):
    start: str = Field(description="24-hour clock time HH:MM")
    end: str = Field(description="24-hour clock time HH:MM")


class PlanChange(Contract):
    dates: list[str] = Field(description="ISO dates the change applies to, empty for every planned date")
    instruction: str
    places: list[str] = Field(default_factory=list, description="Specific places the user asks to add or swap in, in their words")


class PlanRefresh(Contract):
    dates: list[str] = Field(description="ISO dates the user wants refreshed, empty for every planned date")


class EligibilityClaim(Contract):
    flag: EligibilityFlag
    quote: str = Field(description="The user's exact words that say they are or hold it, such as \"I'm a student\"")


class ConstraintsPatch(Contract):
    dates: list[DateMention] | None
    window: ClockWindow | None
    start_location: str | None
    budget_usd: float | None
    budget_no_limit: bool | None
    eligibility: list[EligibilityClaim] | None
    age_band: AgeBand | None
    interests: list[str] | None
    include_nightlife: bool | None
    pace: Pace | None
    change: PlanChange | None
    party_size: int | None = Field(default=None, description="How many people the plan is for, when the user says")
    budget_per_person: bool | None = Field(default=None, description="True when the budget is per person, false when it is shared by the group, null when not said")
    budget_per_day: bool | None = Field(default=None, description="True when the budget is per day, false when it is for all dates together, null when not said")
    budget_currency: str | None = Field(default=None, description="ISO currency code when the user names a currency other than US dollars")
    strict_budget: bool | None = Field(default=None, description="True for a hard spending cap or a request for confirmed prices only, false if the user explicitly allows unknown prices")
    meal_allowance_usd: float | None = Field(default=None, description="Food money per person per day the user wants kept inside the budget")
    reserve_usd: float | None = Field(default=None, description="Money the user wants held back unspent")
    max_walk_min: int | None = Field(default=None, description="The longest walk in minutes the user is willing to make between stops")
    must_do: list[str] | None = Field(default=None, description="Specific activities or places the user insists on including, in their words")
    refresh: PlanRefresh | None = Field(default=None, description="Only when the user asks to refresh or check for the latest listings or prices")
    avoid_categories: list[Category] | None = Field(default=None, description="Kinds of activity the user says they do not want, such as museum for \"no museums\"")
    prefer_categories: list[Category] | None = Field(default=None, description="Kinds of activity the user asks for more of")
    allow_categories: list[Category] | None = Field(default=None, description="Kinds of activity the user says are fine again after avoiding them")
    accessibility_needs: bool | None = Field(default=None, description="True when the user needs step-free places or routes, such as a wheelchair user")


class SlotSelection(Contract):
    pick: str
    alternatives: list[str]


class SelectionResult(Contract):
    reason: str
    slots: list[SlotSelection]


class ReplyText(Contract):
    reply: str


class RewrittenRequest(Contract):
    request: str


class Leg(Contract):
    from_id: str
    to_id: str
    mode: Literal["walk", "transit"]
    depart_min: int
    minutes: int
    fare_cents: int
    period: Literal["day", "late"]
    estimated: bool


class OptionDelta(Contract):
    price_cents: int | None
    fare_cents: int
    travel_min: int


class SlotOption(Contract):
    candidate_id: str
    title: str
    kind: Literal["fixed", "open"]
    category: Category
    neighborhood: str
    address: str | None = None
    start_min: int | None
    end_min: int | None
    price: Price
    swap_safe: bool
    blocked_by: Literal["schedule", "budget", "duplicate"] | None
    over_budget_cents: int | None = None
    delta: OptionDelta | None
    image_url: str | None = None
    source_url: str


class Slot(Contract):
    slot_id: str
    box: TimeWindow
    selected: str
    options: list[SlotOption]


class Relaxation(Contract):
    constraint: str
    detail: str


class Day(Contract):
    date: datetime.date
    status: DayStatus
    window: TimeWindow
    subtotal_cents: int
    limit_cents: int | None = None
    relax: list[Relaxation] = Field(default_factory=list)
    note: str | None = None
    slots: list[Slot]
    legs: list[Leg]


BudgetStatus = Literal["verified", "estimated", "unverified", "over_limit", "no_limit"]


class BudgetTerms(Contract):
    amount_cents: int | None
    currency: Literal["USD"] = "USD"
    scope: BudgetScope = "group"
    period: BudgetPeriod = "trip"
    party_size: int = 1
    dates: int = 1
    limit_cents: int | None
    day_limit_cents: int | None = None
    meal_allowance_cents: int | None = None
    reserve_cents: int = 0
    included: list[str] = Field(default_factory=list)
    excluded: list[str] = Field(default_factory=list)
    text: str


class Budget(Contract):
    limit_cents: int | None
    admissions_cents: int
    transport_cents: int
    total_cents: int
    remaining_cents: int | None
    potential_savings_cents: int
    unknown_price_items: int
    terms: BudgetTerms | None = None
    meals_cents: int = 0
    reserve_cents: int = 0
    known_cents: int = 0
    estimated_cents: int = 0
    # The budget's confidence, kept apart from whether the schedule works.
    status: BudgetStatus = "verified"
    status_reason: str = ""
    verified_as_of: str | None = None


class Plan(Contract):
    plan_id: str
    version: int
    # Whether every day's schedule is complete. Budget confidence is `budget.status`.
    status: Literal["valid", "partial"]
    budget: Budget
    warnings: list[str] = Field(default_factory=list)
    days: list[Day]


class StepEvent(Contract):
    seq: int
    turn_id: str
    ts: str
    node: str
    kind: Literal["guardrail", "model", "tool", "code", "memory"]
    tool: str | None = None
    status: Literal["ok", "retry", "fallback", "failed", "skipped"]
    label: str
    detail: dict = Field(default_factory=dict)
    duration_ms: int | None = None
