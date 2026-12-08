"""CyberScape LangGraph agent worker package (Phase 6).

Exposes the compiled workflow builder, entry routing functions and the
shared state vocabulary:

* :func:`build_graph` - compile the mission/failure ``StateGraph``
* :func:`build_llm`   - chat model when an OpenAI key is set, else ``None``
* :func:`route_entry` / :func:`route_after_supervisory` - edge routing
* :class:`WorkflowState` / :class:`Decision` - state and triage vocabulary
* :class:`~stores.agents.worker.MissionWorker` - standalone process
"""

from typing import TYPE_CHECKING

from stores.agents.graph import (
    build_graph,
    build_llm,
    route_after_supervisory,
    route_entry,
)
from stores.agents.state import (
    DECISION,
    EXECUTION,
    INTERPRETATION,
    RETRY,
    SUPERVISORY,
    VALIDATOR,
    Decision,
    WorkflowState,
)

if TYPE_CHECKING:
    from .worker import MissionWorker


def __getattr__(name: str):
    if name == "MissionWorker":
        from .worker import MissionWorker

        return MissionWorker
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DECISION",
    "EXECUTION",
    "INTERPRETATION",
    "RETRY",
    "SUPERVISORY",
    "VALIDATOR",
    "Decision",
    "MissionWorker",
    "WorkflowState",
    "build_graph",
    "build_llm",
    "route_after_supervisory",
    "route_entry",
]
