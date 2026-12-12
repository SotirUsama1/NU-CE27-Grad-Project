"""The benchmark case types: goals, faults and scenarios, and the goal builders."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Goal:
    primitive: str
    node: str = ""
    item: str | None = None
    robot_type: str | None = None
    robot_id: str | None = None


@dataclass(frozen=True)
class Fault:
    kind: str
    node: str = ""
    robot_id: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class Scenario:
    id: str
    text: str
    goals: tuple[Goal, ...] = ()
    dependencies: tuple[tuple[Goal, Goal], ...] = ()
    parallel_robots: int = 1
    expected: str = "COMPLETED"
    fault: Fault | None = None
    # For expected REJECTED: the rejection reason must name one of these (case-insensitive). A rejection for
    # another reason (unparsable text, timeout, unreadable or malformed JSON) is not a correct rejection.
    rejection_terms: tuple[str, ...] = ()
    # Opt-in cases run only when named with --scenarios; the default selection stays the historical twelve.
    opt_in: bool = False


def load(item: str) -> Goal:
    return Goal("WAIT_FOR_LOAD", item, item, "husky")


def unload(item: str, node: str, robot: str | None = None) -> Goal:
    return Goal("WAIT_FOR_UNLOAD", node, item, "husky", robot)


def inspect(node: str) -> Goal:
    return Goal("INSPECT_ZONE", node, robot_id="jackal1")


def deliver(node: str) -> Goal:
    return Goal("NAVIGATE_TO", node, robot_type="husky")
