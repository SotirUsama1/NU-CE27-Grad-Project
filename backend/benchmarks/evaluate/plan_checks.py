"""The plan verdict of one answer: C5's evaluate_plan, plus the C6 checks for an exchange (S6) and for boxes left
out on purpose (S7)."""

from __future__ import annotations

from dataclasses import replace

from benchmarks.evaluate.exchange import evaluate_exchange
from benchmarks.expectations.model import Expectation
from benchmarks.planning import evaluate_plan


def resolve_choice(steps: list[dict], expectation: Expectation) -> Expectation:
    """For a choice (S8): the box the plan moves is the delivered one, the other choices must stay put."""
    if not expectation.choice:
        return expectation
    items = {(step.get("params") or {}).get("item") for step in steps}
    box = next((b for b in expectation.choice if b in items), expectation.choice[0])
    others = tuple(b for b in expectation.choice if b != box)
    deliveries = ((box, expectation.deliveries[0][1]),)
    eligible = {b: robots for b, robots in expectation.eligible.items() if b not in others}
    forbidden = expectation.forbidden + others
    return replace(expectation, deliveries=deliveries, forbidden=forbidden, eligible=eligible)


def plan_verdict(steps: list[dict], expectation: Expectation, rejected: list | None = None) -> dict:
    """For an exchange the chains must be ordered against each other, so the check that they are independent
    gives way to the exchange check: each PLACE after the other box's PICK. ``rejected``: the plan's "rejected"
    list; each box the expectation rejects must be in it."""
    expectation = resolve_choice(steps, expectation)
    verdict = evaluate_plan(steps, expectation)
    if not (expectation.exchange or expectation.rejected):
        return verdict
    checks = dict(verdict["checks"])
    extra: dict = {}
    if expectation.exchange:
        extra["exchange"] = evaluate_exchange(steps, expectation.exchange)
        checks.pop("branches_independent", None)
        checks["exchange"] = extra["exchange"]["ok"]
    named = {item.get("item") for item in rejected or [] if isinstance(item, dict)}
    for box in expectation.rejected:
        checks[f"rejected:{box}"] = box in named
    failed = next((name for name, ok in checks.items() if not ok), None)
    return {**verdict, **extra, "checks": checks, "ok": failed is None, "first_failed": failed}
