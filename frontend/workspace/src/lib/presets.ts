import type { BudgetPeriod, BudgetScope, Eligibility } from "./api";
import { formatDate, money, time } from "./format";

export const MAX_MESSAGE_LENGTH = 2000;

export interface Presets {
  dates: string[];
  startTime: string;
  endTime: string;
  start: string;
  budget: string;
  noLimit: boolean;
  scope: BudgetScope | "";
  period: BudgetPeriod | "";
  partySize: string;
  eligibility: Eligibility[];
}

export const initialPresets: Presets = {
  dates: [""], startTime: "", endTime: "", start: "", budget: "",
  noLimit: false, scope: "", period: "", partySize: "", eligibility: [],
};

const eligibilityStatements: Record<Eligibility, string> = {
  student: "I’m a student",
  nyc_resident: "I’m a New York City resident",
  idnyc: "I have an IDNYC card",
  library_card: "I have a library card",
  senior: "I qualify for a senior discount",
};

const list = new Intl.ListFormat("en-US", { style: "long", type: "conjunction" });

function toMinutes(clock: string) {
  const [hours = 0, minutes = 0] = clock.split(":").map(Number);
  return hours * 60 + minutes;
}

export function validatePresets(presets: Presets) {
  const dates = presets.dates.filter(Boolean);
  if (new Set(dates).size !== dates.length) return "Choose a different date for each day.";
  if (!presets.noLimit && presets.budget && !Number.isFinite(Number(presets.budget) * 100)) {
    return "Enter a valid dollar amount.";
  }
  if (presets.startTime && presets.endTime) {
    const start = toMinutes(presets.startTime);
    const end = toMinutes(presets.endTime);
    const duration = end > start ? end - start : end + 1440 - start;
    if (duration < 60) return "Choose an availability window of at least one hour.";
  }
  return null;
}

export function composeInitialMessage(presets: Presets, description: string) {
  const dates = presets.dates.filter(Boolean).sort().map((date) => formatDate(date, {
    weekday: "long", month: "long", day: "numeric", year: "numeric",
  }));
  const party = presets.partySize === "1" ? " for one person" : presets.partySize ? ` for ${presets.partySize} people` : "";
  const when = dates.length ? ` on ${list.format(dates)}` : "";
  const sentences = [`Help me plan an NYC itinerary${party}${when}.`];
  if (presets.startTime && presets.endTime) {
    const overnight = presets.endTime <= presets.startTime ? " the next day" : "";
    const everyDay = dates.length > 1 ? " each day" : "";
    sentences.push(`I’m free from ${time(toMinutes(presets.startTime))} to ${time(toMinutes(presets.endTime))}${overnight}${everyDay}.`);
  } else if (presets.startTime) {
    sentences.push(`I can start at ${time(toMinutes(presets.startTime))}.`);
  } else if (presets.endTime) {
    sentences.push(`I need to finish by ${time(toMinutes(presets.endTime))}.`);
  }
  if (presets.start.trim()) sentences.push(`My starting point is ${presets.start.trim()}.`);
  if (presets.noLimit) {
    sentences.push("I don’t have a spending limit.");
  } else if (presets.budget !== "") {
    const scope = presets.scope === "per_person" ? " per person" : presets.scope === "group" ? " shared by the group" : "";
    const period = presets.period === "per_day" ? " per day" : presets.period === "trip" ? " for the whole trip" : "";
    const amount = money(Math.round(Number(presets.budget) * 100));
    sentences.push(`The budget is ${amount}${scope}${period}.`);
  }
  if (presets.eligibility.length) {
    sentences.push(`${list.format(presets.eligibility.map((flag) => eligibilityStatements[flag]))}.`);
  }
  return [sentences.join(" "), description.trim()].filter(Boolean).join("\n\n");
}
