import re
import unicodedata

from planner.orchestrator.constraints import is_abbreviation
from planner.orchestrator.formatting import money
from planner.orchestrator.matching import NICKNAMES
from planner.tools.get_travel import BASE_FARE_CENTS

MAX_REPLY_WORDS = 90
OPENING_WORDS = 3
MIN_REPEATED_SENTENCE_WORDS = 6
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
WORD = re.compile(r"[a-z0-9']+")
TITLE_PREFIX_WORDS = 3
TITLE_SNIPPET_CHARS = 60
MINUTES_IN_DAY = 1440
DOLLARS = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)")
CLOCK_WITH_MINUTES = re.compile(r"\b(\d{1,2}):(\d{2})(?:\s*([ap])\.?\s?m\b\.?)?", re.IGNORECASE)
CLOCK_HOUR_ONLY = re.compile(r"(?<![:\d])(\d{1,2})\s*([ap])\.?\s?m\b\.?", re.IGNORECASE)
PRICE_WORD = r"(?:published|listed|posted|known|set)\s+prices?"
NO_PRICE_CLAIM = re.compile(
    r"\b(?:no|without|lacks?|lacking|missing)\s+(?:an?\s+)?" + PRICE_WORD + r"\b"
    r"|\b(?:don't|doesn't|do not|does not)\s+have\s+(?:an?\s+)?" + PRICE_WORD + r"\b"
    r"|\bunpriced\b|\bunknown\s+prices?\b|\bno\s+price\b"
    r"|\bprices?\s+(?:is\s+|are\s+)?(?:not|isn't|aren't)\s+(?:published|listed|posted|known)\b",
    re.IGNORECASE,
)
NO_LIMIT_CLAIM = re.compile(
    r"\bno\s+(?:budget|spending|price)\s+limit\b|\bno\s+limit\b(?!\s+(?:on|to|for)\b)"
    r"|\bwithout\s+an?\s+(?:budget|limit)\b|\bunlimited\s+budget\b|\bbudget\s+is\s+unlimited\b"
    r"|\b(?:didn't|did not|haven't|have not)\s+(?:set|give|given|gave)\s+(?:me\s+)?an?\s+(?:budget|limit)\b"
    r"|\bno\s+budget\b(?!\s+(?:left|room)\b)",
    re.IGNORECASE,
)
STOP_TIME_LEAD = re.compile(
    r"\s*,?\s*(?:which\s+)?(?:(?:starts|starting|begins|beginning|opens|runs)\s+(?:at\s+|from\s+|around\s+)?|(?:at|from|around)\s+)",
    re.IGNORECASE,
)
CLOCK_HERE = re.compile(r"(\d{1,2})(?::(\d{2}))?(?:\s*([ap])\.?\s?m\b)?(?![\w:])", re.IGNORECASE)
RANGE_JOIN = re.compile(r"\s*(?:to|until|-|\u2013)\s*", re.IGNORECASE)
MOVEMENT_BEFORE = re.compile(r"\b(?:head|heading|go|going|leave|leaving|walk|walking|travel|traveling|set off|setting off)\s+(?:over\s+)?(?:to|for|toward|towards)\s+$", re.IGNORECASE)
PARENTHESES = re.compile(r"\(([^)]*)\)")
BOOKING_CLAIM = re.compile(
    r"\b(booked|purchased|bought|reserved for you|i reserved|i've reserved|have reserved|tickets are secured)\b",
    re.IGNORECASE,
)
SWAP_CLAIM = re.compile(r"\b(?:swapped|replaced|instead of|in place of|(?:chose|picked|went with)\b[^.!?]*?\bover)\b", re.IGNORECASE)
CHANGE_FACT = re.compile(r"\b(?:removed|instead|left out|left it out|did not fit|no longer|so I kept)\b", re.IGNORECASE)
NUMBER_WORD = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)"
)
AMOUNT_IN_WORDS = re.compile(r"\b" + NUMBER_WORD + r"(?:[\s-]+(?:and[\s-]+)?" + NUMBER_WORD + r")*[\s-]+dollars?\b", re.IGNORECASE)
MIN_OTHER_TITLE_WORDS = 2
FREE_CLAIM = re.compile(
    r"\bfree\b|\bno\s+(?:charge|cost|admission\s+(?:fee|charge))\b|\bcosts?\s+nothing\b|\$0(?:\.00)?(?![\d.])",
    re.IGNORECASE,
)
FREE_BUT_NOT_A_PRICE = re.compile(
    r"\bfeel\s+free\b|\bfree\s+(?:time|hours?|window|stretch|afternoon|morning|evening|from|until)\b"
    r"|\b(?:you're|you\s+are|you'll\s+be|you\s+will\s+be)\s+free\b"
    r"|\b(?:not|isn't|aren't|never|no\s+longer)\s+(?:\w+\s+){0,2}free\b",
    re.IGNORECASE,
)
SENTENCE_OR_SEMICOLON = re.compile(r"(?<=[.!?;])\s+")
SHORT_NICKNAME_CHARS = 3


def price_amounts(price, amounts):
    if price is None:
        return
    for value in (
        price.list_cents, price.final_cents, price.potential_final_cents, price.potential_discount_cents,
        price.applied_discount_cents, price.total_cents, price.planning_cents, price.max_cents,
    ):
        if value is not None:
            amounts.add(value)


def add_total(amounts, value):
    if value is not None and value > 0:
        amounts.add(value)


def plan_amounts(plan, constraints):
    amounts = {BASE_FARE_CENTS}
    add_total(amounts, constraints.budget_cents)
    if plan is None:
        return amounts
    budget = plan.budget
    for value in (
        budget.limit_cents, budget.admissions_cents, budget.transport_cents, budget.total_cents, budget.remaining_cents,
        budget.potential_savings_cents, budget.meals_cents, budget.reserve_cents, budget.known_cents, budget.estimated_cents,
    ):
        add_total(amounts, value)
    if budget.limit_cents is not None:
        add_total(amounts, budget.total_cents - budget.limit_cents)
    if budget.terms is not None:
        for value in (budget.terms.amount_cents, budget.terms.day_limit_cents, budget.terms.meal_allowance_cents):
            add_total(amounts, value)
    for day in plan.days:
        add_total(amounts, day.subtotal_cents)
        add_total(amounts, day.limit_cents)
        day_fares = 0
        for leg in day.legs:
            add_total(amounts, leg.fare_cents)
            day_fares = day_fares + leg.fare_cents
        add_total(amounts, day_fares)
        for slot in day.slots:
            for option in slot.options:
                price_amounts(option.price, amounts)
    return amounts


def plan_times(plan, constraints):
    times = set()
    for window in constraints.windows.values():
        times.add(window.start_min % MINUTES_IN_DAY)
        times.add(window.end_min % MINUTES_IN_DAY)
    if plan is None:
        return times
    for day in plan.days:
        for leg in day.legs:
            times.add(leg.depart_min % MINUTES_IN_DAY)
            times.add((leg.depart_min + leg.minutes) % MINUTES_IN_DAY)
        for slot in day.slots:
            for option in slot.options:
                if option.start_min is not None:
                    times.add(option.start_min % MINUTES_IN_DAY)
                    times.add(option.end_min % MINUTES_IN_DAY)
    return times


def dollars_to_cents(text):
    return round(float(text.replace(",", "")) * 100)


def clock_candidates(hour, minute, meridiem):
    if hour > 24 or minute > 59:
        return []
    if meridiem is None:
        values = [(hour * 60 + minute) % MINUTES_IN_DAY]
        if hour < 12:
            values.append((hour + 12) * 60 + minute)
        return values
    hour_24 = hour % 12
    if meridiem.lower() == "p":
        hour_24 = hour_24 + 12
    return [hour_24 * 60 + minute]


def mentioned_times(text):
    mentions = []
    for match in CLOCK_WITH_MINUTES.finditer(text):
        mentions.append((match.group(0).strip(), clock_candidates(int(match.group(1)), int(match.group(2)), match.group(3))))
    for match in CLOCK_HOUR_ONLY.finditer(text):
        mentions.append((match.group(0).strip(), clock_candidates(int(match.group(1)), 0, match.group(2))))
    return mentions


def plan_titles(plan):
    titles = []
    if plan is None:
        return titles
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.title not in titles:
                    titles.append(option.title)
    return titles


def title_prefix(title):
    words = title.split()
    return " ".join(words[:TITLE_PREFIX_WORDS]).lower()


def common_prefix_length(first, second):
    length = 0
    while length < len(first) and length < len(second) and first[length] == second[length]:
        length = length + 1
    return length


def names_title(text_from_here, title):
    lowered_title = title.lower()
    length = common_prefix_length(text_from_here.lower(), lowered_title)
    if length >= len(lowered_title):
        return True
    word_goes_on = length < len(text_from_here) and text_from_here[length].isalnum()
    cut_between_words = (lowered_title[length] in " ," and not word_goes_on) or (length > 0 and lowered_title[length - 1] == " ")
    if not cut_between_words:
        return False
    rest = text_from_here[length:].lstrip()
    return rest == "" or not rest[0].isupper()


def starts_with_known_title(text_from_here, titles):
    for title in titles:
        if names_title(text_from_here, title):
            return True
    return False


def altered_title_positions(text, plan):
    titles = plan_titles(plan)
    lowered = text.lower()
    positions = []
    for title in titles:
        prefix = title_prefix(title)
        if len(prefix.split()) < TITLE_PREFIX_WORDS:
            continue
        position = lowered.find(prefix)
        while position != -1:
            if position not in positions and not starts_with_known_title(text[position:], titles):
                positions.append(position)
            position = lowered.find(prefix, position + 1)
    positions.sort()
    return positions


def altered_titles(text, plan):
    snippets = []
    for position in altered_title_positions(text, plan):
        snippets.append(text[position:position + TITLE_SNIPPET_CHARS].strip())
    return snippets


def previous_reply(history):
    for turn in reversed(history):
        if turn["role"] == "agent":
            return turn["text"]
    return None


def opening(text):
    return WORD.findall(text.lower())[:OPENING_WORDS]


def repeats_opening(text, earlier):
    if earlier is None:
        return False
    first_words = opening(text)
    return len(first_words) == OPENING_WORDS and first_words == opening(earlier)


def normalized_sentences(text):
    sentences = []
    for sentence in SENTENCE_BREAK.split(text.strip()):
        words = WORD.findall(sentence.lower())
        if len(words) >= MIN_REPEATED_SENTENCE_WORDS:
            sentences.append((sentence.strip(), " ".join(words)))
    return sentences


def repeated_sentences(text, earlier):
    if earlier is None:
        return []
    earlier_forms = set()
    for sentence, form in normalized_sentences(earlier):
        earlier_forms.add(form)
    repeated = []
    for sentence, form in normalized_sentences(text):
        if form in earlier_forms:
            repeated.append(sentence)
    return repeated


def title_forms(title):
    """The ways a reply can name a stop: its title, the title without a note in parentheses, and a short name in
    parentheses such as "MoMA"."""
    forms = [title.lower()]
    bare = " ".join(PARENTHESES.sub(" ", title).split()).lower()
    if bare and bare not in forms:
        forms.append(bare)
    for inside in PARENTHESES.findall(title):
        if is_abbreviation(inside.strip()):
            forms.append(inside.strip().lower())
    return forms


def stop_times_by_form(plan):
    found = {}
    if plan is None:
        return found
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.start_min is None:
                    continue
                for form in title_forms(option.title):
                    _title, times = found.setdefault(form, (option.title, set()))
                    times.add(option.start_min % MINUTES_IN_DAY)
                    times.add(option.end_min % MINUTES_IN_DAY)
    return found


def whole_word_at(lowered, form, position):
    before = lowered[position - 1] if position > 0 else " "
    end = position + len(form)
    after = lowered[end] if end < len(lowered) else " "
    return not before.isalnum() and not after.isalnum()


def clock_here(text, index):
    match = CLOCK_HERE.match(text, index)
    if match is None:
        return None
    minute = int(match.group(2)) if match.group(2) else 0
    return match.group(0).strip(), clock_candidates(int(match.group(1)), minute, match.group(3)), match.end()


def times_given_for_stop(text, title_end):
    """The times written right after a stop's name, as in "MoMA at 10:30 AM" or "MoMA from 10:30 AM to 1:00 PM"."""
    lead = STOP_TIME_LEAD.match(text, title_end)
    if lead is None:
        return []
    first = clock_here(text, lead.end())
    if first is None:
        return []
    given = [first[:2]]
    join = RANGE_JOIN.match(text, first[2])
    if join is not None:
        second = clock_here(text, join.end())
        if second is not None:
            given.append(second[:2])
    return given


def stop_time_problems(text, plan, times):
    """A time written right after a stop's name must be that stop's start or end, not a leave time from the legs.
    A stop named as where the user is heading, as in "head to MoMA at 10:15 AM", can take a leave time."""
    problems = []
    lowered = text.lower()
    for form, (title, stop_times) in stop_times_by_form(plan).items():
        position = lowered.find(form)
        while position != -1:
            end = position + len(form)
            moving = MOVEMENT_BEFORE.search(text[:position]) is not None
            if whole_word_at(lowered, form, position) and not moving:
                for mention, candidates in times_given_for_stop(text, end):
                    in_plan = set(candidates) & times
                    problem = "the time " + mention + " is not when " + title + " starts or ends"
                    if in_plan and not set(candidates) & stop_times and problem not in problems:
                        problems.append(problem)
            position = lowered.find(form, end)
    return problems


def short_names(title):
    """Nicknames a reply can use for a stop, such as "the Met" for The Metropolitan Museum of Art."""
    lowered = title.lower()
    names = []
    for nickname, full_name in NICKNAMES.items():
        if full_name not in lowered:
            continue
        if " " not in nickname and len(nickname) <= SHORT_NICKNAME_CHARS:
            names.append("the " + nickname)
        else:
            names.append(nickname)
    return names


def price_forms(title):
    forms = []
    for form in title_forms(title) + short_names(title):
        forms.append(form)
        if form.startswith("the "):
            forms.append(form[len("the "):])
    return forms


def prices_by_form(plan):
    """For each way a reply can name a stop, the stop's title and every price it has in the plan, None when it has
    no published price."""
    found = {}
    if plan is None:
        return found
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                for form in price_forms(option.title):
                    _title, prices = found.setdefault(form, (option.title, []))
                    prices.append(option.price.final_cents)
    return found


def blanked(pattern, text):
    """The text with every match of the pattern turned into spaces, so positions stay where they were."""
    return pattern.sub(lambda match: " " * len(match.group(0)), text)


def stop_mentions(lowered, forms):
    mentions = []
    for form, (title, prices) in forms.items():
        for match in re.finditer(r"(?<!\w)" + re.escape(form) + r"(?!\w)", lowered):
            mentions.append((match.start(), match.end(), title, prices))
    return mentions


def stop_called_free(mentions, position):
    """The stop a "free" at this position is about: the nearest one named before it in the sentence, as in "MoMA,
    where admission is free", or else the first one named after it, as in "free entry at MoMA"."""
    before = None
    after = None
    for mention in mentions:
        start, end = mention[0], mention[1]
        if end <= position and (before is None or end > before[1]):
            before = mention
        if start >= position and (after is None or start < after[0]):
            after = mention
    if before is not None:
        return before
    return after


def free_claims(text, plan):
    """Stops a reply calls free although the plan gives them a price, or no published price. Each is (title, its
    prices)."""
    forms = prices_by_form(plan)
    claims = []
    for sentence in SENTENCE_OR_SEMICOLON.split(text):
        lowered = blanked(FREE_BUT_NOT_A_PRICE, sentence).lower()
        mentions = stop_mentions(lowered, forms)
        for match in FREE_CLAIM.finditer(lowered):
            mention = stop_called_free(mentions, match.start())
            if mention is None:
                continue
            title, prices = mention[2], mention[3]
            if 0 not in prices and (title, prices) not in claims:
                claims.append((title, prices))
    return claims


def price_phrase(prices):
    for cents in prices:
        if cents is not None:
            return "it costs " + money(cents) + " in the plan"
    return "it has no published price"


def mentions_amount(text, cents):
    for match in DOLLARS.finditer(text):
        if dollars_to_cents(match.group(1)) == cents:
            return True
    return False


def names_phrase(text, phrase):
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


def titles_outside_plan(text, plan, other_titles, told):
    in_plan = plan_titles(plan)
    remaining = text.lower()
    for title in in_plan:
        remaining = remaining.replace(title.lower(), " ")
    known = told.lower()
    found = []
    for title in other_titles:
        lowered = title.lower()
        if title in in_plan or title in found or len(lowered.split()) < MIN_OTHER_TITLE_WORDS:
            continue
        if names_phrase(remaining, lowered) and not names_phrase(known, lowered):
            found.append(title)
    return found


def claims_a_swap_the_changes_lack(text, changes):
    return SWAP_CLAIM.search(text) is not None and CHANGE_FACT.search(changes) is None


def amounts_in(text):
    amounts = set()
    for match in DOLLARS.finditer(text):
        amounts.add(dollars_to_cents(match.group(1)))
    return amounts


def unknown_characters(text, plan, told):
    """Letters, digits, and symbols outside plain ASCII that neither the plan nor what the call was told contains,
    such as a word from another script. Punctuation and spaces, such as curly quotes, are allowed."""
    known = " ".join(plan_titles(plan)) + " " + (told or "")
    found = []
    for character in text:
        if ord(character) < 128 or character in found or character in known:
            continue
        if unicodedata.category(character)[0] in ("P", "Z"):
            continue
        found.append(character)
    return found


def reply_problems(text, plan, constraints, earlier_reply=None, other_titles=(), told=None, changes=None, facts=""):
    """What is wrong with a reply. `facts` is text code wrote for the reply, such as the notes, so its amounts count as known."""
    problems = []
    amounts = plan_amounts(plan, constraints) | amounts_in(facts)
    for match in DOLLARS.finditer(text):
        if dollars_to_cents(match.group(1)) not in amounts:
            problems.append("the amount $" + match.group(1) + " is not in the plan")
    if AMOUNT_IN_WORDS.search(text):
        problems.append("write amounts with a $ and digits, as the plan does")
    times = plan_times(plan, constraints)
    for mention, candidates in mentioned_times(text):
        if candidates and not set(candidates) & times:
            problems.append("the time " + mention + " is not in the plan")
    problems.extend(stop_time_problems(text, plan, times))
    for snippet in altered_titles(text, plan):
        problems.append("\"" + snippet + "...\" does not match a title in the plan exactly")
    if told is not None:
        for title in titles_outside_plan(text, plan, other_titles, told):
            problems.append("it names " + title + ", which is not in the plan")
    if changes is not None and claims_a_swap_the_changes_lack(text, changes):
        problems.append("it says a stop was swapped or replaced, but nothing in the plan was")
    if plan is not None and plan.budget.unknown_price_items == 0 and NO_PRICE_CLAIM.search(text):
        problems.append("it says a stop has no published price, but every stop in the plan has one")
    if plan is not None and plan.budget.limit_cents is not None and NO_LIMIT_CLAIM.search(text):
        problems.append("it says there is no budget limit, but the plan has a " + money(plan.budget.limit_cents) + " limit")
    if BOOKING_CLAIM.search(text):
        problems.append("it claims something was booked or bought")
    for title, prices in free_claims(text, plan):
        problems.append("it calls " + title + " free, but " + price_phrase(prices))
    strange = unknown_characters(text, plan, told)
    if strange:
        problems.append("it has characters that are not in the plan: " + "".join(strange))
    if repeats_opening(text, earlier_reply):
        problems.append("it opens with the same words as your previous reply")
    for sentence in repeated_sentences(text, earlier_reply):
        problems.append("it repeats this sentence from your previous reply: " + sentence)
    if len(text.split()) > MAX_REPLY_WORDS:
        problems.append("it is longer than " + str(MAX_REPLY_WORDS) + " words")
    if not text.strip():
        problems.append("it is empty")
    return problems
