const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export function money(cents: number) {
  return dollars.format(cents / 100).replace(/\.00$/, "");
}

export function formatDate(iso: string, options: Intl.DateTimeFormatOptions = {
  weekday: "short", month: "short", day: "numeric",
}) {
  return new Intl.DateTimeFormat("en-US", { ...options, timeZone: "UTC" })
    .format(new Date(`${iso}T12:00:00Z`));
}

export function time(minutes: number) {
  const hour = Math.floor(minutes / 60) % 24;
  const minute = String(minutes % 60).padStart(2, "0");
  return `${hour % 12 || 12}:${minute} ${hour < 12 ? "AM" : "PM"}${minutes >= 1440 ? " (next day)" : ""}`;
}
