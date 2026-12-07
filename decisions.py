"""Tenant-sourced policy records and executable structured decisions."""

from concurrent.futures import ThreadPoolExecutor
import re

from pydantic import BaseModel, Field, ValidationError

MAX_RULES = 12


class Policy(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    min_year: int = Field(ge=1, le=8)
    min_gpa: float = Field(ge=0, le=10)
    sports_allowed: bool


class Plan(BaseModel):
    policy: str | None = Field(default=None, max_length=80)
    year: int | None = Field(default=None, ge=1, le=8)
    gpa: float | None = Field(default=None, ge=0, le=10)
    sports: bool | None = None


RULE = re.compile(
    r"^Scholarship rule: (.{3,80}) \| minimum year (\d+) \| minimum GPA "
    r"(\d+(?:\.\d+)?) \| sports scholarship (allowed|disallowed)$",
    re.MULTILINE | re.IGNORECASE,
)


def read_rules(sources):
    rules = {}
    ambiguous = set()
    for source in sources:
        for name, year, gpa, sports in RULE.findall(source["text"]):
            try:
                policy = Policy(name=name, min_year=year, min_gpa=gpa,
                                sports_allowed=sports.lower() == "allowed")
            except ValidationError:
                continue
            key = name.casefold()
            if key in rules and rules[key][0] != policy:
                ambiguous.add(key)
            else:
                rules[key] = (policy, source)
    return {key: value for key, value in rules.items() if key not in ambiguous}


def evaluate(question, plan, rules):
    # A model may only select a named policy explicitly present in the question.
    matched = [key for key in rules if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", question.casefold())]
    if len(matched) != 1 or plan.policy is None or plan.policy.casefold() != matched[0]:
        return None
    policy, source = rules[matched[0]]
    checks = {
        "Minimum year": (plan.year, lambda value: value >= policy.min_year),
        "Minimum GPA": (plan.gpa, lambda value: value >= policy.min_gpa),
        "Sports scholarship compatibility": (
            False if policy.sports_allowed else plan.sports,
            lambda value: policy.sports_allowed or not value,
        ),
    }

    def run(check):
        label, (value, predicate) = check
        return {"condition": label, "passed": None if value is None else predicate(value)}

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, checks.items()))
    passed = [item["passed"] for item in results]
    verdict = "ineligible" if False in passed else "needs information" if None in passed else "eligible"
    return {"choice": policy.name, "result": verdict, "checks": results}, source


def demo_plan(question, rules):
    lowered = question.casefold()
    year = re.search(r"\byear\s+(\d+)\b", lowered)
    gpa = re.search(r"\bgpa\s*(?:of\s+|is\s+|[:=]\s*)?(\d+(?:\.\d+)?)\b", lowered)
    sports = re.search(r"\bsports(?: scholarship)?\s*[:=]\s*(yes|no)\b", lowered)
    return Plan(
        policy=next((key for key in rules if key in lowered), None),
        year=int(year[1]) if year else None,
        gpa=float(gpa[1]) if gpa else None,
        sports=sports[1] == "yes" if sports else None,
    )
