import { useLayoutEffect, useRef, type ReactNode } from "react";
import { eligibilityLabels, type Constraints } from "@/lib/api";
import { formatDate, money, time } from "@/lib/format";

const ageLabels = {
  under_18: "Under 18",
  "18_to_20": "18–20",
  "21_plus": "21 or older",
};

export function TripDetails({ id, open, constraints, preferences, request }: {
  id: string;
  open: boolean;
  constraints: Constraints | null;
  preferences: string[];
  request?: string;
}) {
  const panel = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (open && panel.current) panel.current.scrollTop = 0;
  }, [open]);

  const rows: { label: string; value: ReactNode }[] = [];
  if (constraints) {
    const add = (label: string, value: ReactNode) => {
      if (value) rows.push({ label, value });
    };
    const dates = constraints.dates.map((date) => {
      const window = constraints.windows[date];
      const hours = window ? ` · ${time(window.start_min)}–${time(window.end_min)}` : "";
      return <span key={date}>{formatDate(date)}{hours}</span>;
    });
    add("Dates and hours", dates.length > 0 && <span className="trip-dates">{dates}</span>);
    add("Starting point", constraints.start?.text);
    if (constraints.budget_no_limit) add("Budget", "No spending limit");
    else if (constraints.budget_cents !== null) {
      const scope = constraints.budget_scope === "per_person" ? " per person"
        : constraints.budget_scope === "group" ? " shared by the group" : "";
      const period = constraints.budget_period === "per_day" ? " per day" : " for the trip";
      const unresolved = !scope && constraints.party_size > 1 ? " · scope unspecified" : "";
      add("Budget", money(constraints.budget_cents) + scope + period + unresolved);
    }
    if (constraints.meal_allowance_cents !== null) {
      add("Meal allowance", `${money(constraints.meal_allowance_cents)} per person per day`);
    }
    add("Set aside", constraints.reserve_cents > 0 && money(constraints.reserve_cents));
    add("Party size", constraints.party_size === 1 ? "1 person" : `${constraints.party_size} people`);
    add("Discount eligibility", constraints.eligibility.map((flag) => eligibilityLabels[flag]).join(", "));
    add("Interests", constraints.interests.join(", "));
    add("Must include", constraints.must_do.join(", "));
    add("Activity preferences", preferences.length > 0 && <span className="trip-dates">
      {preferences.map((preference) => <span key={preference}>{preference}</span>)}
    </span>);
    add("Walking limit", `${constraints.max_walk_min} min per leg`);
    add("Pace", constraints.pace[0]?.toUpperCase() + constraints.pace.slice(1));
    add("Nightlife", constraints.include_nightlife && "Include nightlife");
    add("Age band", constraints.age_band !== "unknown" && ageLabels[constraints.age_band]);
  }

  return (
    <section ref={panel} id={id} hidden={!open} aria-label="Trip context" className="assistant-trip-details panel-scroll" tabIndex={0}>
      <h3>Trip context</h3>
      {rows.length ? <>
        <p className="trip-details-note">These are the planner’s current settings and may include defaults. To change them, message the assistant.</p>
        <dl>{rows.map(({ label, value }) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      </> : <p className="trip-details-note">The assistant hasn’t returned any trip context yet.</p>}
      {request && <details className="original-trip-request">
        <summary>Original trip request</summary>
        <p>{request}</p>
      </details>}
    </section>
  );
}
