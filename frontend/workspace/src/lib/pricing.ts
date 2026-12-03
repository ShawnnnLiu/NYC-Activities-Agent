import type { Price } from "./api";
import { money } from "./format";

export function priceLabel(price: Price) {
  if (price.status === "range" && price.planning_cents === null && price.list_cents !== null) {
    return `From ${money(price.list_cents)}`;
  }
  if (price.planning_cents === null || price.status === "unknown") return "Price unpublished";
  if (price.planning_cents === 0) return price.status === "verified" ? "Free" : "Free (est.)";
  const amount = money(price.planning_cents);
  const party = price.quantity > 1 ? ` for ${price.quantity}` : "";
  return price.status === "estimated" || price.status === "range" ? `${amount}${party} est.` : `${amount}${party}`;
}

export function confirmedSavings(price: Price) {
  if (price.status !== "verified" || !price.applied_rule || price.list_cents === null || price.total_cents === null) return 0;
  // Compare the same party at the regular, fee-inclusive price with the backend's actual total.
  // The total already reflects which tickets received the discount.
  return Math.max(0, (price.list_cents + price.fees_cents) * price.quantity - price.total_cents);
}

export function sourceUrl(value: string | null) {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url : null;
  } catch {
    return null;
  }
}
