import { CalendarDays, Footprints, LocateFixed, MapPin, TrainFront, Wallet } from "lucide-react";
import { useState } from "react";
import { eligibilityLabels, type Budget, type Constraints, type Day, type Leg, type Plan, type Price } from "@/lib/api";
import { formatDate, money, time } from "@/lib/format";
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

function BudgetDetails({ budget }: { budget: Budget }) {
  const limit = budget.limit_cents;
  const remaining = budget.remaining_cents ?? (limit !== null ? limit - budget.total_cents : null);
  const remainingLabel = remaining === null ? null : remaining < 0 ? "Over budget"
    : budget.unknown_price_items > 0 ? "Left before unpublished prices" : "Remaining";
  const categories = [
    { id: "admissions", label: "Admissions", cents: budget.admissions_cents },
    { id: "transit", label: "Transit", cents: budget.transport_cents },
    { id: "meals", label: "Meals", cents: budget.meals_cents },
    { id: "reserve", label: "Held back", cents: budget.reserve_cents },
  ].filter((category) => category.cents > 0 || category.id === "admissions" || category.id === "transit");
  const scale = Math.max(limit ?? 0, budget.total_cents, 1);
  return (
    <div className="budget-details">
      <div className="budget-heading">
        <div className="budget-total">
          <strong>{money(budget.total_cents)}</strong>
          <span>{limit !== null ? ` of ${money(limit)} planned` : " planned"}</span>
        </div>
        {remaining !== null && (
          <div className={`budget-balance${remaining < 0 ? " budget-balance--over" : ""}`}>
            <strong>{money(Math.abs(remaining))}</strong>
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

export function BudgetWindow({ budget }: { budget: Budget | undefined }) {
  return (
    <Window title="Budget" icon={Wallet} className="budget-window">
      <div className="panel-scroll planning-scroll">
        {budget ? <BudgetDetails budget={budget} /> : <WindowPlaceholder>Your plan’s admissions and transit costs will appear here.</WindowPlaceholder>}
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
    <div className="trip-summary" aria-label="Current trip details">
      <LocateFixed size={16} aria-hidden="true" />
      <div>
        {details.length > 0 && <p>{details.join(" · ")}</p>}
        {preferences.length > 0 && <p>{preferences.join(" · ")}</p>}
      </div>
    </div>
  );
}

function priceLabel(price: Price) {
  if (price.planning_cents === null || price.status === "unknown") return "Price unpublished";
  if (price.planning_cents === 0) return "Free";
  const amount = money(price.planning_cents);
  const party = price.quantity > 1 ? ` for ${price.quantity}` : "";
  return price.status === "estimated" || price.status === "range" ? `${amount}${party} est.` : `${amount}${party}`;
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

function DayPlan({ day, showDate }: { day: Day; showDate?: boolean }) {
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
                  {selected.start_min !== null && <span>{time(selected.start_min)}</span>}
                  {selected.end_min !== null && <small>to {time(selected.end_min)}</small>}
                </div>
                <div className="stop-content"><h4>{selected.title}</h4><p>{selected.neighborhood}</p></div>
                <span className={`stop-price${selected.price.planning_cents === 0 && selected.price.status !== "unknown" ? " stop-price--free" : ""}`}>
                  {priceLabel(selected.price)}
                </span>
              </article>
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

export function ItineraryWindow({ plan, constraints, preferences }: {
  plan: Plan | null; constraints: Constraints | null; preferences: string[];
}) {
  const [activeDate, setActiveDate] = useState("");
  const selected = plan?.days.find((day) => day.date === activeDate)?.date ?? plan?.days[0]?.date;
  const singleDay = plan?.days.length === 1 ? plan.days[0] : undefined;
  const hasAlternatives = plan?.days.some((day) => day.slots.some((slot) => slot.options.length > 1));
  return (
    <Window title="Itinerary" icon={MapPin} className="itinerary-window"
      action={hasAlternatives && (
        <Button asChild variant="outline" size="sm"><a href="/legacy/">Swap activities</a></Button>
      )}>
      <div className="panel-scroll planning-scroll">
        <TripSummary constraints={constraints} preferences={preferences} />
        {plan?.status === "partial" && <p className="plan-note">Partial plan</p>}
        {plan && selected ? (
          <>
            {plan.warnings.map((warning, index) => <p className="plan-note" key={index}>{warning}</p>)}
            {singleDay ? <DayPlan day={singleDay} showDate /> : <Tabs value={selected} onValueChange={setActiveDate}>
              <TabsList aria-label="Itinerary days">
                {plan.days.map((day) => (
                  <TabsTrigger value={day.date} key={day.date}>
                    <CalendarDays size={14} aria-hidden="true" /> {formatDate(day.date)}
                  </TabsTrigger>
                ))}
              </TabsList>
              {plan.days.map((day) => (
                <TabsContent value={day.date} key={day.date}><DayPlan day={day} /></TabsContent>
              ))}
            </Tabs>}
          </>
        ) : <WindowPlaceholder>Your itinerary will appear as soon as the assistant has a plan.</WindowPlaceholder>}
      </div>
    </Window>
  );
}
