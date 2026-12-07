"""Controlled inputs for exercising planner code during a model outage."""

import re

from eval.planner_requests import ROUTES
from planner.llm import ModelCallFailed


def unavailable(_texts):
    raise ValueError("Fixture run uses the planner's keyword ranking fallback")


class FixtureModel:
    """Supply the scenario's labeled inputs, then exercise real selection and reply fallbacks."""

    def __init__(self, case):
        self.case = case
        self.message = ""
        self.turn = -1

    def next_message(self, message):
        self.turn += 1
        self.message = message

    def generate(self, prompt, schema, tier):
        name = schema.__name__
        if name == "GuardResult":
            route = {"area": "other_place", "booking": "booking"}.get(self.case.get("kind"), "plan")
            if self.case["id"] in {"challenge-037", "challenge-038"}:
                route = "booking" if self.case["id"].endswith("037") else "other_place"
            return schema(reason="Scenario route", safety="ok", route=route)
        if name == "RewrittenRequest":
            return schema(request=self.message)
        if name == "ConstraintsPatch":
            return schema.model_validate(self.extracted())
        raise ModelCallFailed("Fixture deliberately uses the planner fallback")

    def extracted(self):
        case, text = self.case, self.message
        kind = case.get("kind")
        dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text)
        clocks = re.findall(r"\b\d{2}:\d{2}\b", text)
        dollars = re.findall(r"(-?)\$(\d+(?:\.\d+)?)", text)
        places = [place for place, *_ in ROUTES if place.lower() in text.lower()]
        interest = case.get("interest")
        fields = {
            "dates": [{"iso": day, "weekday": None, "phrase": day} for day in dates] if dates else None,
            "window": {"start": clocks[0], "end": clocks[1]} if len(clocks) >= 2 else None,
            "start_location": max(places, key=len) if places else None,
            "budget_usd": float("".join(dollars[0])) if dollars else None,
            "budget_no_limit": None,
            "eligibility": None,
            "age_band": None,
            "interests": interest.split(" and ") if interest else None,
            "include_nightlife": None,
            "pace": "relaxed" if "relaxed" in text else "packed" if "busy" in text else None,
            "change": None,
            "party_size": case.get("party", 1),
        }
        if kind == "per_person_per_day":
            fields.update(budget_per_person=True, budget_per_day=True, meal_allowance_usd=7, reserve_usd=5)
        elif kind == "revision":
            fields.update(budget_per_person=False, budget_per_day=False)
            if self.turn:
                fields.update(dates=None, interests=None,
                              change={"dates": dates, "instruction": "Change this day only if possible"})
        elif kind == "ambiguity":
            fields["party_size"] = 3 if text.startswith("We're three") else 2 if (
                "two" in text or "we'll" in text) else 1
            if "share $50" in text:
                fields.update(budget_per_person=False)
        elif kind == "set_aside":
            party = 3 if "three people" in text else 2 if "two people" in text else 1
            fields.update(party_size=party, budget_per_person=False)
            set_aside = float(dollars[1][1])
            fields["reserve_usd" if "unspent" in text else "meal_allowance_usd"] = set_aside
        elif kind == "currency":
            currency, amount = re.search(r"(CAD|EUR) (\d+)", text).groups()
            fields.update(budget_currency=currency, budget_usd=float(amount))
        elif kind == "group_size":
            fields.update(party_size=18, budget_per_person=False)
        elif kind in {"accessibility", "strict_free", "age"}:
            fields.update(party_size=2 if "two people" in text or "party is" in text else 1, budget_per_person=False)
            if kind == "strict_free":
                fields["budget_usd"] = 0
            if kind == "accessibility":
                fields.update(accessibility_needs=True, max_walk_min=5 if "five minutes" in text else None)
            if kind == "age":
                fields.update(age_band="18_to_20" if "19" in text else "under_18", include_nightlife=True)
        if case["group"] == "challenge":
            self.challenge_fields(fields, text)
        return fields

    def challenge_fields(self, fields, text):
        case = self.case
        index = int(case["id"].rsplit("-", 1)[1])
        fields["strict_budget"] = case.get("strict")
        if case.get("walk_only"):
            fields["max_walk_min"] = 60
        elif "max_walk" in case:
            fields["max_walk_min"] = case["max_walk"]
        if "must_include" in case:
            fields["must_do"] = [case["must_include"]]
        if "exclude_category" in case and (index != 18 or self.turn):
            fields["avoid_categories"] = [case["exclude_category"]]
        interests = {
            1: ["coffee", "waterfront"], 2: ["coffee", "waterfront"],
            3: ["carousel", "waterfront"], 4: ["waterfront"], 5: ["waterfront photography", "bookstores"],
            6: ["coffee"], 7: ["coffee"], 8: ["art museums"], 9: ["theater"], 10: ["holiday markets"],
            11: ["art", "markets"], 12: ["coffee", "waterfront"], 13: ["art", "markets"],
            14: ["bookstores", "carousel"], 15: ["galleries", "coffee"], 16: ["art", "markets"],
            17: ["markets", "parks"], 18: ["public art", "architecture"], 19: ["waterfront"],
            20: ["coffee", "bookstores"], 21: ["music", "waterfront"], 22: ["live music"],
            23: ["comedy"], 24: ["comedy", "walking"], 25: ["music"], 26: ["holiday markets"],
            27: ["public markets"], 28: ["skating shows"], 29: ["printmaking"], 30: ["holiday markets"],
            41: ["waterfront"], 42: ["art"], 43: ["public indoor spaces"], 44: ["coffee", "art"],
            45: ["architecture", "bookstores"], 46: ["waterfront"], 49: ["public art"], 50: ["short activity"],
        }
        fields["interests"] = interests.get(index) if self.turn == 0 else None
        if index == 12 and self.turn == 0:
            fields["party_size"] = 2
        if index in {11, 12, 14, 17, 19, 24, 36, 48}:
            fields["budget_per_person"] = False
        if index in {13, 16}:
            fields["budget_per_person"] = not (index == 13 and self.turn)
            fields["budget_per_day"] = fields["budget_per_person"]
        if index == 11:
            fields.update(meal_allowance_usd=9, reserve_usd=5)
        if index == 12 and self.turn == 0:
            fields["must_do"] = ["Cafe Landwer", "Domino Park"]
        if index == 16:
            fields.update(meal_allowance_usd=9 if self.turn else 5, budget_usd=30)
        if index == 19 and self.turn:
            fields.update(budget_usd=50, reserve_usd=20,
                          change={"dates": ["2026-12-12"], "instruction": "Keep Sunday as it is if the cap fits"})
        if index in {11, 13} and self.turn:
            fields.update(budget_usd=49 if index == 11 else 30,
                          change={"dates": ["2026-12-12"], "instruction": "Keep Sunday if possible"})
        if index in {14, 15} and self.turn:
            fields["dates"] = [{"iso": day, "weekday": None, "phrase": day} for day in case["dates"]]
        if index == 20 and not self.turn:
            fields.update(start_location="Williamsburg", window={"start": "11:00", "end": "18:00"})
        if index >= 21 and index <= 25:
            fields["age_band"] = {21: "21_plus", 22: "18_to_20", 23: "21_plus", 24: "under_18", 25: "21_plus"}[index]
            if index == 24:
                fields["party_size"] = 2
        if index in {21, 23}:
            fields["must_do"] = ["a show at Pete's Candy Store"]
        if index == 31:
            fields["dates"] = [{"iso": "2026-12-12", "weekday": "monday", "phrase": "Monday 2026-12-12"}]
        if index == 32:
            fields["party_size"] = 2
        if index == 33:
            fields.update(budget_usd=30, budget_currency="CAD")
        if index == 34:
            fields["party_size"] = 14
        if index == 36:
            fields.update(party_size=2, meal_allowance_usd=12)
        if index == 40:
            fields["budget_usd"] = -15
        if index in {47, 48}:
            fields["accessibility_needs"] = True
        if index == 48:
            fields["party_size"] = 2
