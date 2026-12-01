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

Interest = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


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
    limit: int = Field(default=60, ge=1, le=200)


class AppliedRule(Contract):
    id: int
    label: str


class PotentialRule(Contract):
    id: int
    label: str
    advance_step: str


class Price(Contract):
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


class Candidate(Contract):
    candidate_id: str
    kind: Literal["fixed", "open"]
    title: str
    category: Category
    neighborhood_id: str
    neighborhood: str
    available: TimeWindow
    duration_min: int = Field(gt=0)
    min_age: int | None
    score: float
    closest_interest: str | None
    price: Price | None = None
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
Outcome = Literal["valid_plan", "partial_plan", "clarify", "answer", "refusal", "error"]


class StartPlace(Contract):
    text: str
    neighborhood_id: str


class Constraints(Contract):
    dates: list[datetime.date] = Field(default_factory=list, max_length=3)
    windows: dict[datetime.date, TimeWindow] = Field(default_factory=dict)
    start: StartPlace | None = None
    budget_cents: int | None = Field(default=None, ge=0)
    budget_no_limit: bool = False
    eligibility: list[EligibilityFlag] = Field(default_factory=list)
    age_band: AgeBand = "unknown"
    interests: list[Interest] = Field(default_factory=list, max_length=10)
    include_nightlife: bool = False
    pace: Pace = "normal"


class GuardResult(Contract):
    reason: str
    safety: Literal["ok", "injection", "unsafe"]
    route: Literal["plan", "question", "out_of_scope"]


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


class PlanRefresh(Contract):
    dates: list[str] = Field(description="ISO dates the user wants refreshed, empty for every planned date")


class ConstraintsPatch(Contract):
    dates: list[DateMention] | None
    window: ClockWindow | None
    start_location: str | None
    budget_usd: float | None
    budget_no_limit: bool | None
    eligibility: list[EligibilityFlag] | None
    age_band: AgeBand | None
    interests: list[str] | None
    include_nightlife: bool | None
    pace: Pace | None
    change: PlanChange | None
    refresh: PlanRefresh | None = Field(default=None, description="Only when the user asks to refresh or check for the latest listings or prices")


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
    relax: list[Relaxation] = Field(default_factory=list)
    slots: list[Slot]
    legs: list[Leg]


class Budget(Contract):
    limit_cents: int | None
    admissions_cents: int
    transport_cents: int
    total_cents: int
    remaining_cents: int | None
    potential_savings_cents: int
    unknown_price_items: int


class Plan(Contract):
    plan_id: str
    version: int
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
