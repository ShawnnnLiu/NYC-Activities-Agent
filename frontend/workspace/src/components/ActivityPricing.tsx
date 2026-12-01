import { ChevronDown } from "lucide-react";
import type { Price, SlotOption } from "@/lib/api";
import { formatDate, money } from "@/lib/format";
import { confirmedSavings, sourceUrl } from "@/lib/pricing";

const priceStatuses: Record<Price["status"], string> = {
  verified: "Verified price",
  estimated: "Estimated price",
  range: "Published price range",
  unknown: "Price unpublished",
};

function SourceLink({ url, label, title }: { url: URL; label: string; title: string }) {
  return (
    <a className="activity-source" href={url.href} target="_blank" rel="noopener noreferrer"
      aria-label={`${label} for ${title} (opens in a new tab)`}>
      {label}
    </a>
  );
}

function parksSource(option: SlotOption) {
  const url = sourceUrl(option.source_url);
  // SlotOption exposes the listing URL, while the internal Candidate also has a source identifier.
  return url && ["www.nycgovparks.org", "nycgovparks.org"].includes(url.hostname) ? url : null;
}

export function ParksCredit({ option }: { option: SlotOption }) {
  const url = parksSource(option);
  return url && <> · <SourceLink url={url} label="NYC Parks" title={option.title} /></>;
}

function PriceFreshness({ price }: { price: Price }) {
  const checked = price.verified_at?.slice(0, 10);
  const listing = (price.found_at ?? price.as_of)?.slice(0, 10);
  return (
    <>
      {checked && <span>Last verified <time dateTime={checked}>{formatDate(checked, { dateStyle: "medium" })}</time></span>}
      {listing && listing !== checked &&
        <span>Source dated <time dateTime={listing}>{formatDate(listing, { dateStyle: "medium" })}</time></span>}
    </>
  );
}

export function ActivityPricing({ option }: { option: SlotOption }) {
  const { price, title } = option;
  const activityUrl = sourceUrl(option.source_url);
  const priceUrl = sourceUrl(price.source_url);
  const sameSource = Boolean(activityUrl && priceUrl && activityUrl.href === priceUrl.href);
  const isParks = Boolean(parksSource(option));
  const savings = confirmedSavings(price);
  const ticketDiscount = price.applied_discount_cents;
  const isRange = price.status === "range";
  const fees = price.fees_cents > 0;
  const range = price.list_cents === null ? null : price.max_cents === null
    ? `From ${money(price.list_cents)} per ticket`
    : `${money(price.list_cents)}–${money(price.max_cents)} per ticket`;

  return (
    <details className="activity-pricing">
      <summary aria-label={`Pricing for ${title}`}>Pricing <ChevronDown size={14} aria-hidden="true" /></summary>
      <div className="pricing-body">
        <div className="pricing-meta">
          <strong>{priceStatuses[price.status]}</strong>
          <PriceFreshness price={price} />
        </div>
        <dl className="pricing-amounts">
          {price.list_cents !== null && !isRange &&
            <div><dt>Standard admission per ticket</dt><dd>{money(price.list_cents)}</dd></div>}
          {isRange && range && <div><dt>Listed admission</dt><dd>{range}</dd></div>}
          {price.applied_rule && <div><dt>Applied discount</dt><dd>{price.applied_rule.label}</dd></div>}
          {price.final_cents !== null &&
            <div><dt>{price.applied_rule ? "Your discounted ticket" : "Per person"}{fees ? " with fee" : ""}</dt>
              <dd>{money(price.final_cents)}</dd></div>}
          {fees && <div><dt>Required fee per ticket</dt><dd>{money(price.fees_cents)}</dd></div>}
          {price.quantity > 1 && price.total_cents !== null &&
            <div><dt>Total for {price.quantity} people</dt><dd>{money(price.total_cents)}</dd></div>}
          {isRange && price.planning_cents !== null &&
            <div><dt>Budgeted for {price.quantity === 1 ? "one ticket" : `${price.quantity} people`}</dt>
              <dd>{money(price.planning_cents)}</dd></div>}
          {savings > 0 && <div><dt>Confirmed savings{price.quantity > 1 ? " for the party" : ""}</dt><dd>{money(savings)}</dd></div>}
          {price.status === "estimated" && price.applied_rule && ticketDiscount !== null && ticketDiscount > 0 &&
            <div><dt>Estimated discount per eligible ticket</dt><dd>{money(ticketDiscount)}</dd></div>}
        </dl>
        {price.counted_notes.length > 0 && <ul className="pricing-notes">
          {price.counted_notes.map((note, index) => <li key={index}>{note}</li>)}
        </ul>}
        {(price.potential_rule || price.conditions.length > 0) && (
          <div className="pricing-conditions">
            <strong>Other offers and conditions · not counted</strong>
            {price.potential_rule && <p>
              {price.potential_rule.label}
              {price.potential_final_cents !== null ? ` · ${money(price.potential_final_cents)} admission` : ""}
              {price.potential_rule.advance_step ? ` · ${price.potential_rule.advance_step}` : ""}
            </p>}
            {price.conditions.length > 0 && <ul className="pricing-notes">
              {price.conditions.map((condition, index) => <li key={index}>{condition}</li>)}
            </ul>}
          </div>
        )}
        {price.basis && <p>{price.basis}</p>}
        {price.note && <p>{price.note}</p>}
        <div className="pricing-sources">
          {activityUrl && !isParks &&
            <SourceLink url={activityUrl} label={sameSource ? "Activity and pricing source" : "Activity source"} title={title} />}
          {priceUrl && !sameSource && <SourceLink url={priceUrl} label="Pricing source" title={title} />}
        </div>
      </div>
    </details>
  );
}
