import { CalendarDays, ChevronDown, Footprints, LocateFixed, MapPin, TrainFront, Wallet } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { eligibilityLabels, type Budget, type Constraints, type Day, type Leg, type Plan, type SlotOption, type SwapRequest } from "@/lib/api";
import { formatDate, money, time } from "@/lib/format";
import { confirmedSavings, priceLabel } from "@/lib/pricing";
import { ActivityPricing, ParksCredit } from "./ActivityPricing";
import { Button } from "./ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./ui/tabs";
import { Window } from "./Window";

const budgetLabels: Record<Budget["status"], string> = {
  verified: "Verified",
  estimated: "Estimated",
  unverified: "Unconfirmed",
  over_limit: "Over limit",
  no_limit: "No limit",
};

function BudgetDetails({ budget, savings }: { budget: Budget; savings: number }) {
  const limit = budget.limit_cents;
  const remaining = budget.remaining_cents ?? (limit !== null ? limit - budget.total_cents : null);
  const remainingLabel = remaining === null ? null : remaining < 0 ? "Over budget"
    : budget.unknown_price_items > 0 ? "Left before unpublished prices" : "Remaining";
  const categories = [
    { id: "admissions", label: "Activities", cents: budget.admissions_cents },
    { id: "transit", label: "Transit", cents: budget.transport_cents },
    { id: "meals", label: "Meals", cents: budget.meals_cents },
    { id: "reserve", label: "Held back", cents: budget.reserve_cents },
  ].filter((category) => category.cents > 0 || category.id === "admissions" || category.id === "transit");
  const scale = Math.max(limit ?? 0, budget.total_cents, 1);
  return (
    <div className="budget-details">
      <div className="budget-heading">
        <div className="budget-total">
          <strong className="plan-value" key={budget.total_cents}>{money(budget.total_cents)}</strong>
          <span>{limit !== null ? ` of ${money(limit)} planned` : " planned"}</span>
        </div>
        {remaining !== null && (
          <div className={`budget-balance${remaining < 0 ? " budget-balance--over" : ""}`}>
            <strong className="plan-value" key={remaining}>{money(Math.abs(remaining))}</strong>
            <span>{remainingLabel}</span>
          </div>
        )}
      </div>
      {(limit !== null || budget.total_cents > 0) && (
        <div className="budget-meter" aria-hidden="true">
          {categories.filter((category) => category.cents > 0).map((category) => (
            <span key={category.id} className={`expense-color--${category.id}`}
              style={{ width: `${category.cents / scale * 100}%` }} />
          ))}
        </div>
      )}
      <dl className="budget-breakdown">
        {categories.map((category) => (
          <div key={category.id}>
            <dt><i className={`expense-color--${category.id}`} aria-hidden="true" />{category.label}</dt>
            <dd>{money(category.cents)}</dd>
          </div>
        ))}
      </dl>
      <div className="budget-coverage">
        <span className={`budget-status budget-status--${budget.status}`} title={budget.status_reason}>{budgetLabels[budget.status]}</span>
        {budget.terms?.excluded.length ? (
          <p className="panel-caption">Outside this budget: {budget.terms.excluded.join(", ")}.</p>
        ) : null}
      </div>
      {budget.unknown_price_items > 0 && (
        <p className="plan-note">{budget.unknown_price_items} {budget.unknown_price_items === 1 ? "stop has" : "stops have"} an unpublished price. The planned total excludes unpublished prices.</p>
      )}
      {savings > 0 && <p className="panel-caption">Confirmed admission savings: {money(savings)} already reflected in the total.</p>}
      {budget.potential_savings_cents > 0 && (
        <p className="panel-caption">Potential savings: {money(budget.potential_savings_cents)} outside the planned total.</p>
      )}
      {budget.terms && <p className="panel-caption">{budget.terms.text}</p>}
    </div>
  );
}

function WindowPlaceholder({ children }: { children: string }) {
  return <p className="panel-placeholder">{children}</p>;
}

export function BudgetWindow({ plan }: { plan: Plan }) {
  let savings = 0;
  for (const day of plan.days) {
    for (const slot of day.slots) {
      const selected = slot.options.find((option) => option.candidate_id === slot.selected);
      if (selected) savings += confirmedSavings(selected.price);
    }
  }
  return (
    <Window title="Budget" icon={Wallet} className="budget-window">
      <div className="panel-scroll planning-scroll">
        <BudgetDetails budget={plan.budget} savings={savings} />
      </div>
    </Window>
  );
}

function TripSummary({ constraints, preferences }: { constraints: Constraints | null; preferences: string[] }) {
  if (!constraints) return null;
  const { start, party_size, dates, windows, budget_no_limit, budget_cents, budget_period, budget_scope, eligibility } = constraints;
  const dateWindows = dates.flatMap((date) => {
    const window = windows[date];
    return window ? [{ date, text: `${time(window.start_min)}–${time(window.end_min)}` }] : [];
  });
  const sharedWindow = dateWindows[0] && dateWindows.every((entry) => entry.text === dateWindows[0]?.text)
    ? dateWindows[0].text : null;
  const budget = budget_no_limit ? "No spending limit" : budget_cents === null ? null : [
    money(budget_cents), budget_scope === "per_person" ? " per person" : budget_scope === "group" && party_size > 1 ? " shared" : "",
    budget_period === "per_day" ? " per day" : " for the trip",
  ].join("");
  const details = [
    start?.text,
    dates.length > 0 ? dates.map((date) => formatDate(date, { month: "short", day: "numeric" })).join(", ") : null,
    sharedWindow ?? (dateWindows.length ? dateWindows.map(({ date, text }) =>
      `${formatDate(date, { month: "short", day: "numeric" })} ${text}`).join(", ") : null),
    budget,
    dates.length > 0 || start || party_size > 1 ? `${party_size} ${party_size === 1 ? "person" : "people"}` : null,
    eligibility.length > 0 ? eligibility.map((flag) => eligibilityLabels[flag]).join(", ") : null,
  ].filter(Boolean);
  if (!details.length && !preferences.length) return null;

  return (
    <div className="trip-summary" aria-label="Trip context summary">
      <LocateFixed size={16} aria-hidden="true" />
      <div>
        {details.length > 0 && <p>{details.join(" · ")}</p>}
        {preferences.length > 0 && <p>{preferences.join(" · ")}</p>}
      </div>
    </div>
  );
}

function TravelLeg({ leg, final }: { leg: Leg; final?: boolean }) {
  const Icon = leg.mode === "walk" ? Footprints : TrainFront;
  return (
    <div className="travel-leg">
      <span className="travel-marker"><Icon size={13} aria-hidden="true" /></span>
      <span>{[final ? "Return" : null, leg.mode === "walk" ? "Walk" : "Transit", `${leg.minutes} min`,
        leg.fare_cents > 0 ? money(leg.fare_cents) : null, leg.estimated ? "estimate" : null].filter(Boolean).join(" · ")}
      </span>
    </div>
  );
}

const blockedLabels = {
  schedule: "Doesn’t fit the schedule",
  budget: "Over budget",
  duplicate: "Already in the itinerary",
};

function blockedReason(option: SlotOption) {
  if (option.blocked_by === "budget" && option.over_budget_cents !== null) {
    return `${money(option.over_budget_cents)} over budget`;
  }
  return option.blocked_by ? blockedLabels[option.blocked_by] : "Unavailable";
}

function signedMoney(cents: number) {
  return `${cents < 0 ? "−" : cents > 0 ? "+" : ""}${money(Math.abs(cents))}`;
}

function alternativeDelta({ price_cents: admission, fare_cents: fares, travel_min: travel }: NonNullable<SlotOption["delta"]>) {
  // The server's swap cost combines the admission and fare changes. A null admission
  // delta means there isn't enough price information to show a total cost change.
  const cost = admission === null ? "Itinerary cost change unknown" : `Itinerary total ${signedMoney(admission + fares)}`;
  const admissionChange = admission === null ? "Admission change unknown" : `Admission ${signedMoney(admission)}`;
  const travelChange = travel === 0 ? "Same travel time" : `${Math.abs(travel)} min ${travel > 0 ? "more" : "less"} travel`;
  return [admissionChange, `Fares ${signedMoney(fares)}`, cost, travelChange].join(" · ");
}

function Alternatives({ current, options, disabled, onSelect }: {
  current: SlotOption; options: SlotOption[]; disabled: boolean; onSelect: (candidate: string) => void;
}) {
  return (
    <ul className="stop-alternatives">
      {options.map((option) => {
        const timing = option.start_min !== null && option.end_min !== null
          ? `${time(option.start_min)}–${time(option.end_min)}` : null;
        return (
          <li key={option.candidate_id} className="alternative">
            <div className="alternative-copy">
              <strong>{option.title}</strong>
              <p>{[timing, priceLabel(option.price)].filter(Boolean).join(" · ")}<ParksCredit option={option} /></p>
              {option.delta && <p>{alternativeDelta(option.delta)}</p>}
            </div>
            {option.swap_safe ? (
              <Button variant="outline" size="sm" disabled={disabled}
                aria-label={`Swap ${current.title} for ${option.title}`}
                onClick={() => onSelect(option.candidate_id)}>Swap</Button>
            ) : <span className="alternative-unavailable">{blockedReason(option)}</span>}
          </li>
        );
      })}
    </ul>
  );
}

type ActivityPanel = "pricing" | "alternatives";

function ActivityDisclosures({ current, options, swapDisabled, onSelect }: {
  current: SlotOption; options: SlotOption[]; swapDisabled: boolean; onSelect: (candidate: string) => void;
}) {
  const panelId = useId();
  const alternativesButton = useRef<HTMLButtonElement>(null);
  const [expanded, setExpanded] = useState<{ candidate: string; panel: ActivityPanel } | null>(null);
  const active = expanded?.candidate === current.candidate_id && (expanded.panel === "pricing" || options.length > 0)
    ? expanded.panel : null;
  const alternativeLabel = `Alternatives (${options.length})`;

  function toggle(panel: ActivityPanel) {
    setExpanded(active === panel ? null : { candidate: current.candidate_id, panel });
  }

  return (
    <div className="stop-actions">
      <div className="stop-action-controls">
        <button type="button" id={`${panelId}-pricing`} aria-label={`Pricing for ${current.title}`}
          aria-controls={panelId} aria-expanded={active === "pricing"} onClick={() => toggle("pricing")}>
          Pricing <ChevronDown size={14} aria-hidden="true" />
        </button>
        {options.length > 0 && <button type="button" ref={alternativesButton} id={`${panelId}-alternatives`}
          aria-label={`${alternativeLabel} for ${current.title}`}
          aria-controls={panelId} aria-expanded={active === "alternatives"} onClick={() => toggle("alternatives")}>
          {alternativeLabel} <ChevronDown size={14} aria-hidden="true" />
        </button>}
      </div>
      <div id={panelId} hidden={!active} role="region" aria-labelledby={active ? `${panelId}-${active}` : undefined}>
        {active === "pricing" && <ActivityPricing option={current} />}
        {active === "alternatives" && <Alternatives current={current} options={options} disabled={swapDisabled}
          onSelect={(candidate) => {
            alternativesButton.current?.focus({ preventScroll: true });
            onSelect(candidate);
          }} />}
      </div>
    </div>
  );
}

function DayPlan({ day, showDate, swapDisabled, onSelect }: {
  day: Day; showDate?: boolean; swapDisabled: boolean;
  onSelect: (date: string, slot: string, candidate: string) => void;
}) {
  const returnLeg = day.slots.length ? day.legs[day.slots.length] : undefined;
  return (
    <>
      <div className="day-summary">
        <div>
          {showDate && <h3>{formatDate(day.date, { weekday: "long", month: "short", day: "numeric" })}</h3>}
          <span>{time(day.window.start_min)}–{time(day.window.end_min)}</span>
        </div>
        <span>{money(day.subtotal_cents)}{day.limit_cents !== null ? ` of ${money(day.limit_cents)}` : ""}</span>
      </div>
      {day.note && <p className="plan-note">{day.note}</p>}
      {day.slots.length === 0 && <WindowPlaceholder>No activities fit this day’s constraints.</WindowPlaceholder>}
      <ol className="day-timeline">
        {day.slots.map((slot, index) => {
          const selected = slot.options.find((option) => option.candidate_id === slot.selected);
          if (!selected) return null;
          const leg = day.legs[index];
          return (
            <li key={slot.slot_id}>
              {leg && <TravelLeg leg={leg} />}
              <article className="stop">
                <span className="stop-marker" aria-hidden="true" />
                <div className="stop-time">
                  {selected.start_min !== null && <span className="plan-value" key={`start-${selected.start_min}`}>{time(selected.start_min)}</span>}
                  {selected.end_min !== null && <small className="plan-value" key={`end-${selected.end_min}`}>to {time(selected.end_min)}</small>}
                </div>
                <div className="stop-content"><h4 className="plan-value" key={selected.candidate_id}>{selected.title}</h4>
                  <p>{selected.neighborhood}<ParksCredit option={selected} /></p>
                </div>
                <span className={`stop-price${selected.price.planning_cents === 0 && selected.price.status === "verified" ? " stop-price--free" : ""}`}>
                  {priceLabel(selected.price)}
                </span>
              </article>
              <ActivityDisclosures current={selected} options={slot.options.filter((option) => option.candidate_id !== slot.selected)}
                swapDisabled={swapDisabled} onSelect={(candidate) => onSelect(day.date, slot.slot_id, candidate)} />
            </li>
          );
        })}
        {returnLeg && <li><TravelLeg leg={returnLeg} final /></li>}
      </ol>
      {day.relax.length > 0 && <ul className="day-suggestions">{day.relax.map((item, index) => (
        <li key={`${item.constraint}-${index}`}>{item.detail}</li>
      ))}</ul>}
    </>
  );
}

export function ItineraryWindow({ plan, constraints, preferences, swapDisabled, swapHold, swapping, feedback, onSwap }: {
  plan: Plan; constraints: Constraints | null; preferences: string[]; swapDisabled: boolean;
  swapHold: string | null; swapping: boolean; feedback: { text: string; error: boolean } | null;
  onSwap: (swap: SwapRequest) => void;
}) {
  const [activeDate, setActiveDate] = useState("");
  const swapAlert = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (feedback?.error) swapAlert.current?.scrollIntoView({ block: "nearest" });
  }, [feedback]);

  const selected = plan.days.find((day) => day.date === activeDate)?.date ?? plan.days[0]?.date;
  const singleDay = plan.days.length === 1 ? plan.days[0] : undefined;
  const dayActions = {
    swapDisabled,
    onSelect: (date: string, slot_id: string, candidate_id: string) =>
      onSwap({ date, slot_id, candidate_id, plan_version: plan.version }),
  };
  return (
    <Window title="Itinerary" icon={MapPin} className="itinerary-window">
      <div role="status" className="swap-feedback">
        {swapHold && <strong className="previous-plan">Previous itinerary · awaiting revision</strong>}
        {swapping ? "Checking this swap…" : feedback?.error ? null : swapHold ?? feedback?.text}
      </div>
      {feedback?.error && <div ref={swapAlert} role="alert" className="swap-feedback error-message">{feedback.text}</div>}
      <div className="panel-scroll planning-scroll">
        <TripSummary constraints={constraints} preferences={preferences} />
        {plan.status === "partial" && <p className="plan-note">Partial plan</p>}
        {selected ? (
          <>
            {plan.warnings.map((warning, index) => <p className="plan-note" key={index}>{warning}</p>)}
            {singleDay ? <DayPlan day={singleDay} showDate {...dayActions} /> : <Tabs value={selected} onValueChange={setActiveDate}>
              <TabsList aria-label="Itinerary days">
                {plan.days.map((day) => (
                  <TabsTrigger value={day.date} key={day.date}>
                    <CalendarDays size={14} aria-hidden="true" /> {formatDate(day.date)}
                  </TabsTrigger>
                ))}
              </TabsList>
              {plan.days.map((day) => (
                <TabsContent value={day.date} key={day.date} forceMount hidden={day.date !== selected}>
                  <DayPlan day={day} {...dayActions} />
                </TabsContent>
              ))}
            </Tabs>}
          </>
        ) : <WindowPlaceholder>Your itinerary will appear as soon as the assistant has a plan.</WindowPlaceholder>}
      </div>
    </Window>
  );
}
