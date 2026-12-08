const SESSION_KEY = "planner.session_id";
const PROFILE_KEY = "planner.profile_id";
const NEW_PROFILE = "__new";
const FLAG_LABELS = {
  student: "Student",
  idnyc: "IDNYC",
  library_card: "Library card",
  nyc_resident: "NYC resident",
  senior: "Senior",
};
const EXAMPLES = [
  "This Saturday 10am to 8pm, starting near Times Square, $60 budget. I like markets and history.",
  "Sunday afternoon 1pm to 9pm from Williamsburg, $40, something outdoors then a show.",
];

const CATEGORY_LABELS = {
  museum: "Museum",
  art: "Art",
  music: "Music",
  theater: "Theater",
  comedy: "Comedy",
  film: "Film",
  outdoors: "Outdoors",
  tour_talk: "Tour or talk",
  market_food: "Market and food",
  family: "Family",
  fitness: "Fitness",
  sports: "Sports",
  festival: "Festival",
  nightlife: "Nightlife",
  other: "Activity",
};

const view = {
  sessionId: null,
  profileId: null,
  profile: null,
  profileError: null,
  plan: null,
  preferences: [],
  activeDate: null,
  busy: false,
  planError: null,
};

const messagesElement = document.getElementById("messages");
const composer = document.getElementById("composer");
const input = document.getElementById("message-input");
const sendButton = document.getElementById("send");
const budgetElement = document.getElementById("budget");
const preferencesElement = document.getElementById("preferences");
const tabsElement = document.getElementById("day-tabs");
const dayElement = document.getElementById("day-view");
const profileSelect = document.getElementById("profile-select");
const profileForm = document.getElementById("profile-form");
const profileName = document.getElementById("profile-name");
const forgetButton = document.getElementById("forget-profile");
const profileSummary = document.getElementById("profile-summary");

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) {
    node.className = className;
  }
  if (text !== undefined) {
    node.textContent = text;
  }
  return node;
}

function clockLabel(minutes) {
  const clockMinutes = minutes % 1440;
  const hour = Math.floor(clockMinutes / 60);
  const minute = String(clockMinutes % 60).padStart(2, "0");
  const suffix = hour >= 12 ? "PM" : "AM";
  let hour12 = hour % 12;
  if (hour12 === 0) {
    hour12 = 12;
  }
  return hour12 + ":" + minute + " " + suffix;
}

function money(cents) {
  if (cents < 0) {
    return "-" + money(-cents);
  }
  if (cents % 100 === 0) {
    return "$" + cents / 100;
  }
  return "$" + (cents / 100).toFixed(2);
}

function signedMoney(cents) {
  if (cents > 0) {
    return "+" + money(cents);
  }
  return "-" + money(-cents);
}

function dateLabel(isoDate) {
  const parts = isoDate.split("-");
  const date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  return date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

function hostName(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch (error) {
    return url;
  }
}

const BUDGET_STATUS_LABELS = {
  verified: "Verified",
  estimated: "Estimated",
  unverified: "Not confirmed",
  over_limit: "Over limit",
  no_limit: "No limit",
};

function priceText(price) {
  if (price.status === "unknown" || price.planning_cents === null && price.status !== "range") {
    return "Price not published";
  }
  if (price.status === "range") {
    if (price.max_cents === null) {
      return "From " + money(price.list_cents) + ", top price not published";
    }
    return money(price.list_cents) + " to " + money(price.max_cents) + " a ticket, counted at " + money(price.planning_cents);
  }
  if (price.planning_cents === 0) {
    return "Free";
  }
  let text = money(price.planning_cents);
  if (price.quantity > 1) {
    text = text + " for " + price.quantity + " (" + money(price.final_cents) + " for you)";
  }
  if (price.applied_rule) {
    text = text + " · " + price.applied_rule.label;
  }
  if (price.status === "estimated") {
    text = text + " · estimate";
  }
  return text;
}

function priceDetails(price) {
  const parts = [];
  if (price.basis) {
    parts.push(price.basis);
  }
  if (price.fees_cents > 0) {
    parts.push("includes " + money(price.fees_cents) + " fee per ticket");
  }
  if (price.note) {
    parts.push(price.note);
  }
  return parts.join(" · ");
}

function deltaText(option) {
  if (option.blocked_by === "schedule") {
    return "Doesn't fit the schedule now";
  }
  if (option.blocked_by === "duplicate") {
    return "Already in your plan";
  }
  if (option.blocked_by === "budget") {
    return "Would go " + money(option.over_budget_cents) + " over your limit";
  }
  const parts = [];
  const delta = option.delta;
  if (delta.travel_min > 0) {
    parts.push(delta.travel_min + " min more travel");
  }
  if (delta.travel_min < 0) {
    parts.push(-delta.travel_min + " min less travel");
  }
  const tripChange = (delta.price_cents || 0) + delta.fare_cents;
  if (delta.price_cents === null) {
    parts.push("cost change unknown");
  } else if (tripChange !== 0) {
    parts.push("trip total " + signedMoney(tripChange));
  }
  if (delta.fare_cents !== 0) {
    parts.push("of which fares " + signedMoney(delta.fare_cents));
  }
  if (parts.length === 0) {
    return "Same travel and cost";
  }
  return parts.join(" · ");
}

async function api(method, path, body) {
  const options = { method: method, headers: {} };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(function () {
    return {};
  });
  if (!response.ok) {
    const error = new Error(data.detail || "Request failed");
    error.status = response.status;
    throw error;
  }
  return data;
}

function scrollChatToEnd() {
  messagesElement.scrollTop = messagesElement.scrollHeight;
}

function stepsElement(events) {
  const details = element("details", "steps");
  details.appendChild(element("summary", null, events.length + (events.length === 1 ? " step" : " steps")));
  const list = element("ol");
  for (const event of events) {
    const item = element("li", "status-" + event.status, event.label);
    if (event.status !== "ok") {
      item.textContent = event.label + " (" + event.status + ")";
    }
    list.appendChild(item);
  }
  details.appendChild(list);
  return details;
}

function addMessage(role, text, events) {
  const bubble = element("div", "message " + role, text);
  if (events && events.length) {
    bubble.appendChild(stepsElement(events));
  }
  messagesElement.appendChild(bubble);
  scrollChatToEnd();
  return bubble;
}

function renderIntro() {
  const intro = element("div", "intro");
  intro.appendChild(element("div", null, "Tell me the date, the hours you're free, where you'll start, and your budget. Discount cards like a student ID help too."));
  for (const example of EXAMPLES) {
    const button = element("button", "example", example);
    button.type = "button";
    button.addEventListener("click", function () {
      input.value = example;
      input.focus();
    });
    intro.appendChild(button);
  }
  messagesElement.appendChild(intro);
}

function budgetRow(list, label, value, className) {
  const row = element("div", className ? "budget-row " + className : "budget-row");
  row.appendChild(element("span", null, label));
  row.appendChild(element("span", "budget-amount", value));
  list.appendChild(row);
}

function overLimitCents(budget) {
  if (budget.limit_cents === null) {
    return 0;
  }
  return Math.max(0, budget.total_cents - budget.limit_cents);
}

function unpublishedWarning(budget) {
  const count = budget.unknown_price_items;
  const subject = count === 1 ? "1 stop has" : count + " stops have";
  if (budget.limit_cents === null) {
    return subject + " no published price, so the total counts only what is published.";
  }
  const overCents = overLimitCents(budget);
  if (overCents > 0) {
    return subject + " no published price, so the plan may be more than " + money(overCents) + " over your " + money(budget.limit_cents) + " limit.";
  }
  return subject + " no published price, so I can't confirm the plan fits your " + money(budget.limit_cents) + " limit.";
}

function budgetBar(budget) {
  const bar = element("div", "budget-bar");
  if (overLimitCents(budget) > 0) {
    bar.classList.add("over");
  }
  const fill = element("span");
  const share = Math.min(1, budget.total_cents / budget.limit_cents);
  fill.style.width = (share * 100).toFixed(1) + "%";
  bar.appendChild(fill);
  return bar;
}

function renderBudget(plan) {
  budgetElement.replaceChildren();
  if (!plan) {
    return;
  }
  const budget = plan.budget;
  const header = element("div", "budget-header");
  let total = "Planned " + money(budget.total_cents);
  if (budget.limit_cents !== null) {
    total = total + " of " + money(budget.limit_cents);
  }
  header.appendChild(element("span", "budget-total", total));
  const badge = element("span", "budget-status status-" + budget.status, BUDGET_STATUS_LABELS[budget.status] || budget.status);
  badge.title = budget.status_reason;
  header.appendChild(badge);
  budgetElement.appendChild(header);
  if (budget.limit_cents !== null && budget.limit_cents > 0) {
    budgetElement.appendChild(budgetBar(budget));
  }
  if (budget.terms) {
    budgetElement.appendChild(element("div", "budget-terms", "Read as " + budget.terms.text + "."));
  }
  const rows = element("div", "budget-rows");
  budgetRow(rows, "Activities", money(budget.admissions_cents));
  budgetRow(rows, "Transit fares", money(budget.transport_cents));
  if (budget.meals_cents > 0) {
    budgetRow(rows, "Meal allowance", money(budget.meals_cents));
  }
  if (budget.reserve_cents > 0) {
    budgetRow(rows, "Held back", money(budget.reserve_cents));
  }
  if (budget.estimated_cents > 0) {
    budgetRow(rows, "of which estimated", money(budget.estimated_cents));
  }
  const overCents = overLimitCents(budget);
  if (overCents > 0) {
    budgetRow(rows, "Over by", money(overCents));
  } else if (budget.remaining_cents !== null) {
    budgetRow(rows, "Unallocated", money(budget.remaining_cents));
  } else if (budget.limit_cents !== null) {
    budgetRow(rows, "Left for unpublished prices", money(budget.limit_cents - budget.total_cents), "wide");
  }
  budgetElement.appendChild(rows);
  const warnings = [];
  if (budget.unknown_price_items > 0) {
    warnings.push(unpublishedWarning(budget));
  }
  if (budget.status_reason && budget.status === "estimated") {
    warnings.push(budget.status_reason);
  }
  for (const text of warnings) {
    budgetElement.appendChild(element("div", "budget-warning", text));
  }
  const notes = [];
  if (budget.terms && budget.terms.excluded.length) {
    notes.push("Not included: " + budget.terms.excluded.join(", "));
  }
  if (budget.potential_savings_cents > 0) {
    notes.push("could save " + money(budget.potential_savings_cents) + " more with a reservation, not counted");
  }
  if (budget.verified_as_of) {
    notes.push("prices checked as of " + dateLabel(budget.verified_as_of.slice(0, 10)));
  }
  if (notes.length) {
    budgetElement.appendChild(element("div", "budget-note", notes.join(" · ")));
  }
}

function renderTabs(plan) {
  tabsElement.replaceChildren();
  if (!plan || plan.days.length < 2) {
    return;
  }
  for (const day of plan.days) {
    const tab = element("button", "day-tab", dateLabel(day.date));
    tab.type = "button";
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-selected", String(day.date === view.activeDate));
    tab.addEventListener("click", function () {
      view.activeDate = day.date;
      renderPlan();
    });
    tabsElement.appendChild(tab);
  }
}

function legText(leg, isFirst, isLast) {
  let place = "";
  if (isFirst) {
    place = "Leave at " + clockLabel(leg.depart_min) + " · ";
  } else if (isLast) {
    place = "Trip back at " + clockLabel(leg.depart_min) + " · ";
  }
  let text = place + leg.mode + " " + leg.minutes + " min";
  if (leg.fare_cents > 0) {
    text = text + " · " + money(leg.fare_cents);
  }
  if (leg.estimated) {
    text = text + " · estimated";
  }
  return text;
}

function imagePlaceholder(option) {
  return element("span", "option-image placeholder", CATEGORY_LABELS[option.category] || "Activity");
}

function imageElement(option, othersHaveImages) {
  if (!option.image_url) {
    if (othersHaveImages) {
      return imagePlaceholder(option);
    }
    return null;
  }
  const image = element("img", "option-image");
  image.src = option.image_url;
  image.alt = "";
  image.loading = "lazy";
  image.decoding = "async";
  image.referrerPolicy = "no-referrer";
  image.addEventListener("error", function () {
    if (othersHaveImages) {
      image.replaceWith(imagePlaceholder(option));
    } else {
      image.remove();
    }
  });
  return image;
}

function othersHaveImages(slot, option) {
  for (const other of slot.options) {
    if (other.candidate_id !== option.candidate_id && other.image_url) {
      return true;
    }
  }
  return false;
}

function optionElement(day, slot, option) {
  const selected = option.candidate_id === slot.selected;
  const button = element("button", "option");
  button.type = "button";
  if (selected) {
    button.classList.add("selected");
    button.setAttribute("aria-pressed", "true");
  }
  button.disabled = selected || !option.swap_safe || view.busy;
  const image = imageElement(option, othersHaveImages(slot, option));
  if (image) {
    button.appendChild(image);
  }
  button.appendChild(element("span", "option-title", option.title));
  let meta = option.neighborhood;
  if (option.start_min !== null) {
    meta = meta + " · " + clockLabel(option.start_min) + " to " + clockLabel(option.end_min);
  }
  button.appendChild(element("span", "option-meta", meta));
  button.appendChild(element("span", "option-price", priceText(option.price)));
  if (option.price.potential_rule) {
    const potential = "Could be " + money(option.price.potential_final_cents) + " with " + option.price.potential_rule.label + ": " + option.price.potential_rule.advance_step + " (not counted)";
    button.appendChild(element("span", "option-potential", potential));
  }
  if (!selected) {
    button.appendChild(element("span", "option-delta", deltaText(option)));
  }
  button.addEventListener("click", function () {
    chooseOption(day.date, slot.slot_id, option.candidate_id);
  });
  return button;
}

function sourceLink(url) {
  const link = element("a", null, hostName(url));
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function priceNotesElement(price) {
  const countedNotes = price.counted_notes || [];
  const uncountedConditions = price.conditions || [];
  if (!countedNotes.length && !uncountedConditions.length) {
    return null;
  }
  const list = element("ul", "slot-conditions");
  for (const note of countedNotes) {
    list.appendChild(element("li", null, note));
  }
  for (const condition of uncountedConditions) {
    list.appendChild(element("li", null, condition + " (not counted)"));
  }
  return list;
}

function slotElement(day, slot) {
  const card = element("div", "slot");
  let chosen = null;
  for (const option of slot.options) {
    if (option.candidate_id === slot.selected) {
      chosen = option;
    }
  }
  card.appendChild(element("div", "slot-time", clockLabel(chosen.start_min) + " to " + clockLabel(chosen.end_min)));
  const options = element("div", "options");
  for (const option of slot.options) {
    options.appendChild(optionElement(day, slot, option));
  }
  if (slot.options.length === 1) {
    options.appendChild(element("div", "no-alternatives", "Nothing else fits this time slot."));
  }
  card.appendChild(options);
  const details = priceDetails(chosen.price);
  if (details) {
    card.appendChild(element("div", "slot-basis", details));
  }
  const priceNotes = priceNotesElement(chosen.price);
  if (priceNotes) {
    card.appendChild(priceNotes);
  }
  const source = element("div", "slot-source", "Source: ");
  source.appendChild(sourceLink(chosen.source_url));
  if (chosen.address) {
    source.appendChild(document.createTextNode(" · " + chosen.address + " · "));
    const map = new URL("https://www.google.com/maps/search/");
    map.searchParams.set("api", "1");
    const location = chosen.candidate_id.startsWith("evt:") ? chosen.address : chosen.title + ", " + chosen.address;
    map.searchParams.set("query", location + ", New York City");
    const mapLink = sourceLink(map.href);
    mapLink.textContent = "Open map";
    source.appendChild(mapLink);
  }
  if (chosen.price.verified_at) {
    source.appendChild(document.createTextNode(" · price checked " + dateLabel(chosen.price.verified_at.slice(0, 10))));
  } else if (chosen.price.as_of) {
    source.appendChild(document.createTextNode(" · listing from " + dateLabel(chosen.price.as_of)));
  }
  card.appendChild(source);
  return card;
}

function renderDay(day) {
  dayElement.replaceChildren();
  if (view.planError) {
    dayElement.appendChild(element("div", "plan-error", view.planError));
  }
  const heading = element("div", "day-heading");
  heading.appendChild(element("h2", null, dateLabel(day.date)));
  if (day.slots.length) {
    let dayTotal = "Day total " + money(day.subtotal_cents);
    if (day.limit_cents !== null && day.limit_cents !== undefined) {
      dayTotal = dayTotal + " of " + money(day.limit_cents);
    }
    heading.appendChild(element("span", "day-total", dayTotal));
  }
  dayElement.appendChild(heading);
  if (day.slots.length && (day.note || day.relax.length)) {
    dayElement.appendChild(element("div", "day-note", dayNoteText(day)));
  }
  if (!day.slots.length) {
    const empty = element("div", "empty-state", "Nothing fit on this day within your hours and budget.");
    if (day.relax.length) {
      const list = element("ul", "relax");
      for (const suggestion of day.relax) {
        list.appendChild(element("li", null, suggestion.detail));
      }
      empty.appendChild(list);
    }
    dayElement.appendChild(empty);
    return;
  }
  for (let index = 0; index < day.slots.length; index++) {
    dayElement.appendChild(element("div", "leg", legText(day.legs[index], index === 0, false)));
    dayElement.appendChild(slotElement(day, day.slots[index]));
  }
  const lastLeg = day.legs[day.legs.length - 1];
  dayElement.appendChild(element("div", "leg", legText(lastLeg, false, true)));
}

function renderPreferences() {
  preferencesElement.replaceChildren();
  preferencesElement.hidden = !view.preferences.length;
  if (view.preferences.length) {
    preferencesElement.appendChild(element("span", "preferences-label", "Remembered:"));
    preferencesElement.appendChild(element("span", null, view.preferences.join(" · ")));
  }
}

function dayNoteText(day) {
  const parts = [];
  if (day.note) {
    parts.push(day.note);
  }
  if (day.relax.length) {
    const details = [];
    for (const suggestion of day.relax) {
      details.push(suggestion.detail);
    }
    parts.push("To get more options: " + details.join("; ") + ".");
  }
  return parts.join(" ");
}

function renderPlan() {
  const plan = view.plan;
  renderPreferences();
  renderBudget(plan);
  if (!plan || !plan.days.length) {
    tabsElement.replaceChildren();
    dayElement.replaceChildren(element("div", "empty-state", "Your plan will appear here, one time slot at a time, with three choices per slot."));
    return;
  }
  let active = null;
  for (const day of plan.days) {
    if (day.date === view.activeDate) {
      active = day;
    }
  }
  if (!active) {
    active = plan.days[0];
    view.activeDate = active.date;
  }
  renderTabs(plan);
  renderDay(active);
}

function setBusy(busy) {
  view.busy = busy;
  sendButton.disabled = busy;
  renderPlan();
}

async function chooseOption(date, slotId, candidateId) {
  if (view.busy) {
    return;
  }
  view.planError = null;
  setBusy(true);
  try {
    const result = await api("POST", "/api/sessions/" + view.sessionId + "/swap", {
      date: date,
      slot_id: slotId,
      candidate_id: candidateId,
      plan_version: view.plan.version,
    });
    view.plan = result.plan;
  } catch (error) {
    view.planError = error.message;
    if (error.status === 409) {
      await loadSession(view.sessionId);
    }
  }
  setBusy(false);
}

function removeIntro() {
  const intro = messagesElement.querySelector(".intro");
  if (intro) {
    intro.remove();
  }
}

function storeValue(key, value) {
  try {
    if (value) {
      localStorage.setItem(key, value);
    } else {
      localStorage.removeItem(key);
    }
  } catch (error) {
    console.warn("Could not remember " + key, error);
  }
}

function storedValue(key) {
  try {
    return localStorage.getItem(key);
  } catch (error) {
    return null;
  }
}

function profileSlug(name) {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
}

async function loadProfiles() {
  let profiles = [];
  try {
    profiles = (await api("GET", "/api/profiles")).profiles;
  } catch (error) {
    console.warn("Could not list profiles", error);
  }
  profileSelect.replaceChildren();
  profileSelect.appendChild(new Option("Guest (nothing saved)", ""));
  for (const profile of profiles) {
    profileSelect.appendChild(new Option(profile.display_name, profile.id));
  }
  profileSelect.appendChild(new Option("+ New profile", NEW_PROFILE));
  profileSelect.value = view.profileId || "";
}

async function refreshProfile() {
  view.profile = null;
  if (view.profileId) {
    try {
      view.profile = await api("GET", "/api/profiles/" + encodeURIComponent(view.profileId));
    } catch (error) {
      view.profileError = "Could not read your profile (" + error.message + ").";
    }
  }
  renderProfile();
}

function renderProfile() {
  profileSummary.replaceChildren();
  forgetButton.hidden = !view.profileId;
  const profile = view.profile;
  if (view.profileError) {
    profileSummary.appendChild(element("span", "profile-error", view.profileError));
  } else if (profile) {
    const parts = [];
    if (profile.flags.length) {
      parts.push(profile.flags.map(function (flag) { return FLAG_LABELS[flag] || flag; }).join(", "));
    }
    if (profile.interests.length) {
      parts.push("likes " + profile.interests.join(", "));
    }
    if (profile.home_text) {
      parts.push("starts from " + profile.home_text);
    }
    profileSummary.appendChild(element("span", "preferences-label", "Saved for " + profile.display_name + ":"));
    profileSummary.appendChild(element("span", null, parts.length ? parts.join(" · ") : "nothing yet. Tell me about discounts you hold or what you like."));
  }
  profileSummary.hidden = !profileSummary.childNodes.length;
}

async function useProfile(profileId) {
  view.profileId = profileId || null;
  view.profileError = null;
  storeValue(PROFILE_KEY, view.profileId);
  profileSelect.value = view.profileId || "";
  await newSession();
}

async function createProfile(name) {
  const profileId = profileSlug(name);
  if (!profileId) {
    view.profileError = "Use letters or numbers for the profile name.";
    renderProfile();
    return;
  }
  try {
    await api("PUT", "/api/profiles/" + encodeURIComponent(profileId), { display_name: name, updates: {} });
  } catch (error) {
    view.profileError = "Could not save the profile (" + error.message + ").";
    renderProfile();
    return;
  }
  profileForm.hidden = true;
  profileSelect.hidden = false;
  view.profileId = profileId;
  await loadProfiles();
  await useProfile(profileId);
}

async function forgetProfile() {
  if (forgetButton.dataset.armed !== "1") {
    // A second click within a few seconds confirms, so a stray click never deletes anything.
    forgetButton.dataset.armed = "1";
    forgetButton.textContent = "Click again to delete";
    setTimeout(function () {
      forgetButton.dataset.armed = "";
      forgetButton.textContent = "Forget me";
    }, 4000);
    return;
  }
  forgetButton.dataset.armed = "";
  forgetButton.textContent = "Forget me";
  try {
    await api("DELETE", "/api/profiles/" + encodeURIComponent(view.profileId));
  } catch (error) {
    view.profileError = "Could not delete the profile (" + error.message + ").";
    renderProfile();
    return;
  }
  view.profileId = null;
  await loadProfiles();
  await useProfile(null);
}

async function sendMessage(text) {
  removeIntro();
  addMessage("user", text);
  const pending = addMessage("agent pending", "Planning…");
  setBusy(true);
  try {
    const result = await api("POST", "/api/sessions/" + view.sessionId + "/messages", { text: text });
    pending.remove();
    addMessage("agent", result.text, result.events);
    view.plan = result.plan;
    view.preferences = result.preferences || [];
    view.planError = null;
  } catch (error) {
    pending.remove();
    addMessage("agent", "That didn't go through (" + error.message + "). Please try again.");
  }
  setBusy(false);
  // The turn may have saved new facts to the profile.
  refreshProfile();
  input.focus();
}

async function newSession() {
  let result;
  try {
    result = await api("POST", "/api/sessions", { profile_id: view.profileId });
  } catch (error) {
    if (error.status !== 404 || !view.profileId) {
      throw error;
    }
    // The stored profile was deleted elsewhere: continue as a guest.
    view.profileId = null;
    storeValue(PROFILE_KEY, null);
    await loadProfiles();
    result = await api("POST", "/api/sessions", { profile_id: null });
  }
  view.sessionId = result.session_id;
  view.plan = null;
  view.preferences = [];
  view.activeDate = null;
  view.planError = null;
  try {
    localStorage.setItem(SESSION_KEY, view.sessionId);
  } catch (error) {
    console.warn("Could not remember the session", error);
  }
  messagesElement.replaceChildren();
  renderIntro();
  renderPlan();
  refreshProfile();
}

async function loadSession(sessionId) {
  const session = await api("GET", "/api/sessions/" + sessionId);
  view.sessionId = sessionId;
  view.profileId = session.profile_id || null;
  storeValue(PROFILE_KEY, view.profileId);
  profileSelect.value = view.profileId || "";
  view.plan = session.plan;
  view.preferences = session.preferences || [];
  messagesElement.replaceChildren();
  if (!session.turns.length) {
    renderIntro();
  }
  for (const turn of session.turns) {
    addMessage(turn.role, turn.text, turn.events);
  }
  renderPlan();
  refreshProfile();
}

function rememberedSession() {
  try {
    return localStorage.getItem(SESSION_KEY);
  } catch (error) {
    return null;
  }
}

async function showSetupProblems() {
  const banner = document.getElementById("setup-banner");
  try {
    const health = await api("GET", "/api/health");
    const problems = [];
    if (health.gemini && health.gemini.problem) {
      problems.push(health.gemini.problem);
    }
    if (health.database && health.database.problem) {
      problems.push(health.database.problem);
    }
    if (problems.length) {
      banner.textContent = problems.join(" ");
      banner.hidden = false;
    }
  } catch (error) {
    console.warn("Health check failed", error);
  }
}

async function start() {
  showSetupProblems();
  view.profileId = storedValue(PROFILE_KEY);
  await loadProfiles();
  const remembered = rememberedSession();
  if (remembered) {
    try {
      await loadSession(remembered);
      return;
    } catch (error) {
      console.warn("Starting a new session", error);
    }
  }
  await newSession();
}

composer.addEventListener("submit", function (event) {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || view.busy) {
    return;
  }
  input.value = "";
  sendMessage(text);
});

input.addEventListener("keydown", function (event) {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    composer.requestSubmit();
  }
});

document.getElementById("new-chat").addEventListener("click", function () {
  if (!view.busy) {
    newSession();
  }
});

profileSelect.addEventListener("change", function () {
  if (view.busy) {
    profileSelect.value = view.profileId || "";
    return;
  }
  if (profileSelect.value === NEW_PROFILE) {
    profileSelect.hidden = true;
    profileForm.hidden = false;
    profileName.value = "";
    profileName.focus();
    return;
  }
  useProfile(profileSelect.value);
});

profileForm.addEventListener("submit", function (event) {
  event.preventDefault();
  const name = profileName.value.trim();
  if (name) {
    createProfile(name);
  }
});

document.getElementById("profile-cancel").addEventListener("click", function () {
  profileForm.hidden = true;
  profileSelect.hidden = false;
  profileSelect.value = view.profileId || "";
});

forgetButton.addEventListener("click", function () {
  if (!view.busy) {
    forgetProfile();
  }
});

start();
