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
    source: str
    source_url: str
    as_of: datetime.date


class SearchEventsResult(Contract):
    candidates: list[Candidate]
    ranking: Literal["embedding", "keyword", "category_round_robin", "none"]
    filter_counts: dict[str, int]
    store_as_of: datetime.date | None
