import { Activity, Code, Cpu, Database, ShieldCheck, Wrench } from "lucide-react";
import type { StepEvent } from "@/lib/api";
import { money } from "@/lib/format";

function eventKind(kind: string) {
  switch (kind) {
    case "model": return { Icon: Cpu, label: "Model" };
    case "tool": return { Icon: Wrench, label: "Tool" };
    case "code": return { Icon: Code, label: "Code" };
    case "guardrail": return { Icon: ShieldCheck, label: "Guardrail" };
    case "memory": return { Icon: Database, label: "Memory" };
    default: return { Icon: Activity, label: "Step" };
  }
}

function eventStatus({ status, label }: StepEvent) {
  const retry = /\bretry(?:ing)?\b/i.test(label);
  switch (status) {
    case "ok": return retry ? "Successful retry" : "Successful";
    case "failed": return retry ? "Retry failed" : "Failed";
    case "skipped": return retry ? "Retry skipped" : "Skipped";
    case "retry": return "Retry";
    case "fallback": return "Fallback";
    default: return "Status unavailable";
  }
}

const missingFields: Record<string, string> = {
  dates: "dates",
  window: "available hours",
  start: "starting point",
  budget: "budget",
  budget_scope: "budget scope",
  budget_room: "room in the budget",
};

const modelErrors: Record<string, string> = {
  invalid_output: "The model response didn’t match the expected format",
  model_timeout: "The model timed out",
  model_overloaded: "The model was overloaded",
  model_unavailable: "The model was unavailable",
  network: "Couldn’t reach the model",
  service_error: "The model service returned an error",
  quota: "The model quota was reached",
};

function visibleDetails(event: StepEvent) {
  const detail = event.detail;
  if (!detail) return [];
  const notes: string[] = [];
  const count = (key: string, singular: string, plural = singular + "s") => {
    const value = detail[key];
    if (typeof value === "number" && Number.isFinite(value)) notes.push(`${value} ${value === 1 ? singular : plural}`);
  };

  if (event.tool === "search_events") {
    count("returned", "candidate found", "candidates found");
  } else if (event.tool === "price_items") {
    count("verified", "verified", "verified");
    count("estimated", "estimated", "estimated");
    count("range", "price range");
    count("unknown", "unpublished", "unpublished");
  } else if (event.tool === "live_search") {
    count("records", "listing stored", "listings stored");
  }
  if (event.kind === "model" && typeof detail.code === "string" && Object.hasOwn(modelErrors, detail.code)) {
    const reason = modelErrors[detail.code];
    if (reason) notes.push(reason);
  }
  if (event.kind === "guardrail") {
    if (detail.safety === "injection") notes.push("Instruction override detected");
    else if (detail.safety === "unsafe") notes.push("Safety check blocked the request");
    else if (detail.route === "out_of_scope") notes.push("Request was outside the planner’s scope");
  }

  if (event.kind === "code") {
    count("feasible_plans", "feasible plan");
    if (typeof detail.cheapest_cents === "number") notes.push(`Lowest cost ${money(detail.cheapest_cents)}`);
    count("no_fit", "pick did not fit", "picks did not fit");
    count("dropped", "pick dropped", "picks dropped");
    if (detail.status === "valid") notes.push("Schedule fits");
    if (detail.status === "partial") notes.push("Partial schedule");
    if (detail.status === "empty") notes.push("No stops scheduled");
    if (Array.isArray(detail.missing)) {
      const fields = detail.missing.flatMap((key: unknown) =>
        typeof key === "string" && Object.hasOwn(missingFields, key) ? [missingFields[key]] : [],
      );
      if (fields.length) notes.push(`Still needed · ${fields.join(", ")}`);
    }
  }
  return notes;
}

export function ExecutionDetails({ events }: { events: StepEvent[] }) {
  return (
    <details className="turn-steps">
      <summary><Activity size={14} aria-hidden="true" /> {events.length} execution {events.length === 1 ? "step" : "steps"}</summary>
      <ol>
        {events.map((event) => {
          const { Icon, label } = eventKind(event.kind);
          const details = visibleDetails(event);
          const problems = event.kind === "guardrail" && Array.isArray(event.detail?.problems)
            ? event.detail.problems.filter((item): item is string => typeof item === "string" && Boolean(item.trim()))
            : [];
          const duration = event.duration_ms;
          return (
            <li key={event.seq}>
              <div className="execution-meta">
                <span className="execution-kind"><Icon size={13} aria-hidden="true" />{label}</span>
                {event.tool && <code>{event.tool}</code>}
                <span className="execution-status" data-status={event.status}>{eventStatus(event)}</span>
                {typeof duration === "number" && Number.isFinite(duration) && duration >= 0 && <span>{duration} ms</span>}
              </div>
              <p className="execution-label">{event.label}</p>
              {details.length > 0 && <p>{details.join(" · ")}</p>}
              {problems.length > 0 && <p className="execution-problems">
                {problems.map((problem) => problem.startsWith("it repeats this sentence")
                  ? "Repeated a sentence from the previous reply."
                  : problem.startsWith('"') ? "An activity title did not exactly match the itinerary." : problem).join(" · ")}
              </p>}
            </li>
          );
        })}
      </ol>
    </details>
  );
}
